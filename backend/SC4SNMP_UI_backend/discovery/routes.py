import ipaddress
import os
import re
from datetime import timezone
from itertools import islice

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError
from flask import Blueprint, jsonify, request

from SC4SNMP_UI_backend import mongo_client
from SC4SNMP_UI_backend.auth.utils import login_required
from SC4SNMP_UI_backend.common.backend_ui_conversions import DiscoveryConversion, get_group_or_profile_name_from_backend
from SC4SNMP_UI_backend.common.change_tracking import mark_section_dirty
from SC4SNMP_UI_backend.common.discovery_config import DiscoveryConfigBusy, discovery_config_lock
from SC4SNMP_UI_backend.common.inventory_config import inventory_config_write
from SC4SNMP_UI_backend.apply_changes.tasks import job_available
from SC4SNMP_UI_backend.discovery.inventory_import import (
    active_inventory, endpoint_key, import_discovered_devices, matched_group, validate_import_request,
)

discovery_blueprint = Blueprint("discovery_blueprint", __name__)
mongo_discovery = mongo_client.sc4snmp.discovery_ui
mongo_discovered_devices = mongo_client[os.getenv("MONGO_DB", "sc4snmp")].discovered_devices
mongo_groups = mongo_client.sc4snmp.groups_ui
mongo_inventory = mongo_client.sc4snmp.inventory_ui
mongo_profiles = mongo_client.sc4snmp.profiles_ui
discovery_conversion = DiscoveryConversion()
RESULT_FIELDS = ("key", "subnet", "ip", "port", "version", "group", "secret", "community")
RESULT_SORT = [("key", 1), ("ip", 1), ("_id", 1)]
MAX_RESULTS_PER_PAGE = 100


def _mark_discovery_dirty():
    mark_section_dirty("discovery")


def _ensure_unique_name_index():
    """
    Names are part of the redis schedule name, so they must be unique even under concurrent requests. The call is
    idempotent and cheap, and it must not be cached: the connector drops discovery_ui (with its indexes) when the
    UI mode is switched off.
    """
    mongo_discovery.create_index("name", unique=True)


def _object_id(value):
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


def _validate_entry(entry):
    name = entry["name"]
    if not name or name[0].isdigit() or re.search(r"[;\s]", name):
        return "Name is required and cannot start with a digit or contain spaces or semicolons."
    network_address = entry["network_address"]
    try:
        if "/" not in network_address:
            raise ValueError("prefix length is required")
        ipaddress.ip_network(network_address, strict=False)
    except ValueError:
        return "Network address must be a valid IPv4 or IPv6 CIDR."
    version = entry["version"]
    if version not in ("1", "2c", "3"):
        return "SNMP version must be 1, 2c, or 3."
    if not 1 <= entry["port"] <= 65535:
        return "Port must be between 1 and 65535."
    if entry["frequency"] < 21600:
        return "Frequency must be at least 21600 seconds."
    if entry["frequency"] >= 2**63:
        return "Frequency exceeds the supported range."
    if version == "3" and not entry["secret"].strip():
        return "A secret is required for SNMP version 3."
    community = entry["community"]
    community_blank = not community.strip()
    if version in ("1", "2c") and community_blank:
        return "A community string is required for SNMP version 1 and 2c."
    if community and (community_blank or not re.fullmatch(r"[.a-zA-Z0-9_ \t-]+", community)):
        return "Community contains unsupported characters."
    if entry["secret"] and not re.fullmatch(r"[.a-zA-Z0-9_-]+", entry["secret"]):
        return "Secret contains unsupported characters."
    security_engine = entry["security_engine"]
    if security_engine and not re.fullmatch(r"[0-9A-Fa-f]{10,64}", security_engine):
        return "Security engine must be 10 to 64 hexadecimal characters."
    return None


def _duplicate_name_response(name):
    return jsonify({"field": "name", "message": f"Discovery entry '{name}' already exists."}), 400


def _missing_rule_groups(entry):
    groups = {rule["group"] for rule in (entry["device_rules"] or [])}
    if not groups:
        return []
    known = set()
    for group in mongo_groups.find({}, {"_id": 0}):
        known.update(key for key in group if key != "_id")
    return sorted(groups - known)


@discovery_blueprint.route("/discovery/count")
@login_required
def get_discovery_count():
    return jsonify(mongo_discovery.count_documents({}))


def _page_offset(page_num, per_page):
    offset = (page_num - 1) * per_page
    if page_num < 1 or not 1 <= per_page <= MAX_RESULTS_PER_PAGE or offset >= 2**63:
        raise ValueError(f"Page or page size is out of range. Maximum page size is {MAX_RESULTS_PER_PAGE}.")
    return offset


@discovery_blueprint.route("/discovery/<int:page_num>/<int:per_page>")
@login_required
def get_discovery_list(page_num, per_page):
    try:
        offset = _page_offset(page_num, per_page)
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    rows = mongo_discovery.find().sort("_id", 1).skip(offset).limit(per_page)
    return jsonify([discovery_conversion.backend2ui(row) for row in rows])


def _results_filter():
    entry = request.args.get("entry")
    return {"key": entry} if entry else {}


def _hide_configured():
    return request.args.get("hideConfigured", "").lower() == "true"


def _unconfigured(rows, endpoints):
    return (row for row in rows if endpoint_key(row.get("ip"), row.get("port")) not in endpoints)


def _serialize_result(row, endpoints, groups):
    last_seen = row.get("last_seen")
    if last_seen is not None and last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return {
        "_id": str(row["_id"]),
        **{field: row.get(field) for field in RESULT_FIELDS},
        "lastSeen": last_seen.isoformat() if last_seen is not None else None,
        "configured": endpoint_key(row.get("ip"), row.get("port")) in endpoints,
        "matchedGroupActive": matched_group(row, groups) is not None,
    }


@discovery_blueprint.get("/discovery/results/entries")
@login_required
def get_discovered_device_entries():
    return jsonify(sorted(mongo_discovered_devices.distinct("key")))


@discovery_blueprint.get("/discovery/results/count")
@login_required
def get_discovered_device_count():
    if _hide_configured():
        endpoints, _ = active_inventory(mongo_inventory, mongo_groups)
        if endpoints:
            rows = mongo_discovered_devices.find(_results_filter(), {"ip": 1, "port": 1, "_id": 0})
            return jsonify(sum(1 for _ in _unconfigured(rows, endpoints)))
    return jsonify(mongo_discovered_devices.count_documents(_results_filter()))


@discovery_blueprint.get("/discovery/results/<int:page_num>/<int:per_page>")
@login_required
def get_discovered_devices(page_num, per_page):
    try:
        offset = _page_offset(page_num, per_page)
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    endpoints, groups = active_inventory(mongo_inventory, mongo_groups)
    projection = {field: 1 for field in (*RESULT_FIELDS, "last_seen")}
    rows = mongo_discovered_devices.find(_results_filter(), projection).sort(RESULT_SORT)
    if _hide_configured() and endpoints:
        # Filter before taking the page so the same predicate is used for count and list.
        page = islice(islice(_unconfigured(rows, endpoints), offset, None), per_page)
    else:
        page = rows.skip(offset).limit(per_page)
    response = jsonify([_serialize_result(row, endpoints, groups) for row in page])
    response.cache_control.no_store = True
    return response


@discovery_blueprint.post("/discovery/results/add-to-inventory")
@login_required
@inventory_config_write
def add_discovered_devices_to_inventory():
    try:
        targets, polling = validate_import_request(request.get_json(silent=True))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    if polling["profiles"] and any(target["destination"] == "host" for target in targets):
        profile_names = {get_group_or_profile_name_from_backend(row) for row in mongo_profiles.find()}
        if not set(polling["profiles"]).issubset(profile_names):
            return jsonify({"message": "One or more selected Inventory profiles no longer exist."}), 400
    result = import_discovered_devices(targets, polling, mongo_discovered_devices, mongo_inventory, mongo_groups)
    if result["added"]:
        mark_section_dirty("inventory")
    return jsonify(result)


@discovery_blueprint.route("/discovery/add", methods=["POST"])
@login_required
def add_discovery_entry():
    try:
        entry = discovery_conversion.ui2backend(request.get_json(silent=True))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    error = _validate_entry(entry)
    if error:
        return jsonify({"message": error}), 400
    if mongo_discovery.find_one({"name": entry["name"]}):
        return _duplicate_name_response(entry["name"])
    missing = _missing_rule_groups(entry)
    with discovery_config_lock():
        _ensure_unique_name_index()
        try:
            mongo_discovery.insert_one(entry)
        except DuplicateKeyError:
            return _duplicate_name_response(entry["name"])
        _mark_discovery_dirty()
    if missing:
        return jsonify({"message": f"Entry saved. These rule groups do not currently exist: {', '.join(missing)}."})
    return jsonify("success")


@discovery_blueprint.route("/discovery/update/<entry_id>", methods=["POST"])
@login_required
def update_discovery_entry(entry_id):
    object_id = _object_id(entry_id)
    if object_id is None:
        return jsonify({"message": "Discovery entry was not found."}), 404
    try:
        entry = discovery_conversion.ui2backend(request.get_json(silent=True))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    error = _validate_entry(entry)
    if error:
        return jsonify({"message": error}), 400
    if mongo_discovery.find_one({"name": entry["name"], "_id": {"$ne": object_id}}):
        return _duplicate_name_response(entry["name"])
    existing = mongo_discovery.find_one({"_id": object_id})
    if not existing:
        return jsonify({"message": "Discovery entry was not found."}), 404
    if entry["name"] != existing["name"]:
        return jsonify({"message": "Discovery entry names cannot be changed after creation."}), 400
    missing = _missing_rule_groups(entry)
    with discovery_config_lock():
        result = mongo_discovery.update_one({"_id": object_id}, {"$set": entry})
        if result.matched_count == 0:
            return jsonify({"message": "Discovery entry was not found."}), 404
        _mark_discovery_dirty()
    if missing:
        return jsonify({"message": f"Entry saved. These rule groups do not currently exist: {', '.join(missing)}."})
    return jsonify("success")


@discovery_blueprint.route("/discovery/delete/<entry_id>", methods=["POST"])
@login_required
def delete_discovery_entry(entry_id):
    object_id = _object_id(entry_id)
    if object_id is None:
        return jsonify({"message": "Discovery entry was not found."}), 404
    with discovery_config_lock():
        result = mongo_discovery.delete_one({"_id": object_id})
        if result.deleted_count == 0:
            return jsonify({"message": "Discovery entry was not found."}), 404
        _mark_discovery_dirty()
    return jsonify({"message": "Discovery entry was deleted."})


@discovery_blueprint.route("/discovery/status")
@login_required
def get_discovery_status():
    """Discovery job manifest is rendered by the helm chart only when discovery.enabled is true."""
    task_timeout = max(1, int(os.getenv("DISCOVERY_TASK_TIMEOUT", "2400")) or 2400)
    concurrency = max(1, int(os.getenv("SUBNET_DISCOVERY_CONCURRENCY", "10")))
    probe_timeout = max(1, int(os.getenv("UDP_CONNECTION_TIMEOUT", "3")))
    retries = max(0, int(os.getenv("UDP_CONNECTION_RETRIES", "5")))
    addresses = int(task_timeout * 0.9 // (probe_timeout * (retries + 1))) * concurrency
    return jsonify({
        "enabled": job_available("discovery"),
        "scanWarningAddressCount": addresses,
    })


@discovery_blueprint.errorhandler(DiscoveryConfigBusy)
def handle_discovery_busy(error):
    return jsonify({"message": str(error)}), 409
