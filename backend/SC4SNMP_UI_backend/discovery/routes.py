import ipaddress
import os
import re
from datetime import timezone

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError
from flask import Blueprint, jsonify, request

from SC4SNMP_UI_backend import mongo_client
from SC4SNMP_UI_backend.auth.utils import login_required
from SC4SNMP_UI_backend.common.backend_ui_conversions import DiscoveryConversion
from SC4SNMP_UI_backend.common.change_tracking import mark_section_dirty
from SC4SNMP_UI_backend.apply_changes.tasks import job_available

discovery_blueprint = Blueprint("discovery_blueprint", __name__)
mongo_discovery = mongo_client.sc4snmp.discovery_ui
mongo_discovered_devices = mongo_client[os.getenv("MONGO_DB", "sc4snmp")].discovered_devices
mongo_groups = mongo_client.sc4snmp.groups_ui
mongo_config = mongo_client.sc4snmp.config_collection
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


def _validate_entry(payload, updating=False):
    name = str(payload.get("name", "")).strip()
    if not name or name[0].isdigit() or re.search(r"[;\s]", name):
        return "Name is required and cannot start with a digit or contain spaces or semicolons."
    network_address = str(payload.get("networkAddress", "")).strip()
    try:
        if "/" not in network_address:
            raise ValueError("prefix length is required")
        ipaddress.ip_network(network_address, strict=False)
    except ValueError:
        return "Network address must be a valid IPv4 or IPv6 CIDR."
    if payload.get("version", "2c") not in ("1", "2c", "3"):
        return "SNMP version must be 1, 2c, or 3."
    try:
        port = int(payload.get("port", 161))
        frequency = int(payload.get("frequency", 86400))
    except (TypeError, ValueError):
        return "Port and frequency must be integers."
    if not 1 <= port <= 65535:
        return "Port must be between 1 and 65535."
    if frequency < 21600:
        return "Frequency must be at least 21600 seconds."
    if payload.get("version") == "3" and not str(payload.get("secret", "")).strip():
        return "A secret is required for SNMP version 3."
    if payload.get("version", "2c") in ("1", "2c") and not str(payload.get("community", "")).strip():
        return "A community string is required for SNMP version 1 and 2c."
    if payload.get("community") and not re.fullmatch(r"[.a-zA-Z0-9_-]+", str(payload["community"])):
        return "Community contains unsupported characters."
    if payload.get("secret") and not re.fullmatch(r"[.a-zA-Z0-9_-]+", str(payload["secret"])):
        return "Secret contains unsupported characters."
    security_engine = str(payload.get("securityEngine", ""))
    if security_engine and not re.fullmatch(r"(?:[A-F0-9]{10,64}|[a-f0-9]{10,64})", security_engine):
        return "Security engine must be 10 to 64 hexadecimal characters."
    rules = payload.get("deviceRules") or []
    if not isinstance(rules, list):
        return "Device rules must be a list."
    if any(not isinstance(rule, dict) or not all(str(rule.get(field, "")).strip() for field in ("name", "patterns", "group")) for rule in rules):
        return "Each device rule requires a name, pattern, and group."
    duplicate_query = {"name": name}
    if updating:
        duplicate_query["_id"] = {"$ne": updating}
    if mongo_discovery.find_one(duplicate_query):
        return f"Discovery entry '{name}' already exists."
    return None


def _missing_rule_groups(payload):
    known = set()
    for group in mongo_groups.find({}, {"_id": 0}):
        known.update(key for key in group if key != "_id")
    return sorted({rule.get("group", "").strip() for rule in (payload.get("deviceRules") or [])
                   if rule.get("group", "").strip() not in known})


@discovery_blueprint.route("/discovery/count")
@login_required
def get_discovery_count():
    return jsonify(mongo_discovery.count_documents({}))


@discovery_blueprint.route("/discovery/<page_num>/<per_page>")
@login_required
def get_discovery_list(page_num, per_page):
    page_num, per_page = int(page_num), int(per_page)
    rows = mongo_discovery.find().sort("_id", 1).skip((page_num - 1) * per_page).limit(per_page)
    return jsonify([discovery_conversion.backend2ui(row) for row in rows])


def _results_filter():
    entry = request.args.get("entry")
    return {"key": entry} if entry else {}


def _serialize_result(row):
    last_seen = row.get("last_seen")
    if last_seen is not None and last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return {
        "_id": str(row["_id"]),
        **{field: row.get(field) for field in RESULT_FIELDS},
        "lastSeen": last_seen.isoformat() if last_seen is not None else None,
    }


@discovery_blueprint.get("/discovery/results/entries")
@login_required
def get_discovered_device_entries():
    return jsonify(sorted(mongo_discovered_devices.distinct("key")))


@discovery_blueprint.get("/discovery/results/count")
@login_required
def get_discovered_device_count():
    return jsonify(mongo_discovered_devices.count_documents(_results_filter()))


@discovery_blueprint.get("/discovery/results/<int:page_num>/<int:per_page>")
@login_required
def get_discovered_devices(page_num, per_page):
    offset = (page_num - 1) * per_page
    if page_num < 1 or not 1 <= per_page <= MAX_RESULTS_PER_PAGE or offset >= 2**63:
        return jsonify({
            "message": f"Page or page size is out of range. Maximum page size is {MAX_RESULTS_PER_PAGE}."
        }), 400

    projection = {field: 1 for field in (*RESULT_FIELDS, "last_seen")}
    rows = (
        mongo_discovered_devices.find(_results_filter(), projection)
        .sort(RESULT_SORT)
        .skip(offset)
        .limit(per_page)
    )
    response = jsonify([_serialize_result(row) for row in rows])
    response.cache_control.no_store = True
    return response


@discovery_blueprint.route("/discovery/add", methods=["POST"])
@login_required
def add_discovery_entry():
    payload = request.json or {}
    error = _validate_entry(payload)
    if error:
        return jsonify({"message": error}), 400
    _ensure_unique_name_index()
    try:
        mongo_discovery.insert_one(discovery_conversion.ui2backend(payload))
    except DuplicateKeyError:
        return jsonify({"message": f"Discovery entry '{str(payload.get('name', '')).strip()}' already exists."}), 400
    _mark_discovery_dirty()
    missing = _missing_rule_groups(payload)
    if missing:
        return jsonify({"message": f"Entry saved. These rule groups do not currently exist: {', '.join(missing)}."})
    return jsonify("success")


@discovery_blueprint.route("/discovery/update/<entry_id>", methods=["POST"])
@login_required
def update_discovery_entry(entry_id):
    payload = request.json or {}
    object_id = _object_id(entry_id)
    if object_id is None:
        return jsonify({"message": "Discovery entry was not found."}), 404
    error = _validate_entry(payload, updating=object_id)
    if error:
        return jsonify({"message": error}), 400
    existing = mongo_discovery.find_one({"_id": object_id})
    if not existing:
        return jsonify({"message": "Discovery entry was not found."}), 404
    if str(payload.get("name", "")).strip() != existing["name"]:
        return jsonify({"message": "Discovery entry names cannot be changed after creation."}), 400
    result = mongo_discovery.update_one(
        {"_id": object_id}, {"$set": discovery_conversion.ui2backend(payload)}
    )
    if result.matched_count == 0:
        return jsonify({"message": "Discovery entry was not found."}), 404
    _mark_discovery_dirty()
    missing = _missing_rule_groups(payload)
    if missing:
        return jsonify({"message": f"Entry saved. These rule groups do not currently exist: {', '.join(missing)}."})
    return jsonify("success")


@discovery_blueprint.route("/discovery/delete/<entry_id>", methods=["POST"])
@login_required
def delete_discovery_entry(entry_id):
    object_id = _object_id(entry_id)
    if object_id is None:
        return jsonify({"message": "Discovery entry was not found."}), 404
    result = mongo_discovery.delete_one({"_id": object_id})
    if result.deleted_count == 0:
        return jsonify({"message": "Discovery entry was not found."}), 404
    _mark_discovery_dirty()
    return jsonify({"message": "Discovery entry was deleted."})


@discovery_blueprint.route("/discovery/status")
@login_required
def get_discovery_status():
    """Discovery job manifest is rendered by the helm chart only when discovery.enabled is true."""
    return jsonify({"enabled": job_available("discovery")})
