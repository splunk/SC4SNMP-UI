import re
from collections import Counter, defaultdict
from ipaddress import ip_address

from bson import ObjectId
from pymongo.errors import PyMongoError

from SC4SNMP_UI_backend.common.backend_ui_conversions import (
    GroupDeviceConversion,
    InventoryConversion,
    canonical_inventory_address,
    get_group_or_profile_name_from_backend,
)
from SC4SNMP_UI_backend.common.inventory_utils import HandleNewDevice
from SC4SNMP_UI_backend.common.mongo_utils import run_write


IMPORT_LIMIT = 100
GROUP_NAME = re.compile(r"[A-Za-z_-][A-Za-z0-9_-]*")
COMMUNITY = re.compile(r"[.a-zA-Z0-9_ \t-]+")
SECRET_NAME = re.compile(r"[.a-zA-Z0-9_-]+")


def endpoint_key(address, port):
    if not isinstance(address, str) or isinstance(port, bool) or not isinstance(port, (int, str)):
        return None
    try:
        return canonical_inventory_address(address), int(port)
    except ValueError:
        return None


def active_inventory(inventory, groups):
    records = list(inventory.find({"delete": False}, {"address": 1, "port": 1}))
    names = {
        record["address"] for record in records
        if isinstance(record.get("address"), str) and GROUP_NAME.fullmatch(record["address"])
    }
    group_docs = {}
    if names:
        query = {"$or": [{name: {"$exists": True}} for name in sorted(names)]}
        group_docs = {get_group_or_profile_name_from_backend(doc): doc for doc in groups.find(query)}

    endpoints = set()
    for record in records:
        address = record.get("address")
        if not isinstance(address, str):
            continue
        port = record.get("port") or 161
        if address in group_docs:
            for member in group_docs[address][address]:
                endpoints.add(endpoint_key(member.get("address"), member.get("port") or port))
        else:
            endpoints.add(endpoint_key(address, port))
    endpoints.discard(None)
    return endpoints, group_docs


def matched_group(row, active_groups):
    group = row.get("group")
    if isinstance(group, str) and group != "default_group":
        return active_groups.get(group)
    return None


def validate_import_request(payload):
    if not isinstance(payload, dict):
        raise ValueError("An Inventory import request must be a JSON object.")
    targets = payload.get("targets")
    if not isinstance(targets, list) or not 1 <= len(targets) <= IMPORT_LIMIT:
        raise ValueError(f"Select between 1 and {IMPORT_LIMIT} discovered devices.")
    for row in targets:
        if (not isinstance(row, dict) or not isinstance(row.get("resultId"), str)
                or not 1 <= len(row["resultId"]) <= 128
                or row.get("destination") not in ("host", "matchedGroup")):
            raise ValueError("Each target requires a result ID and an Inventory destination.")

    polling = payload.get("polling")
    if not isinstance(polling, dict):
        raise ValueError("Inventory polling settings are required.")
    interval = polling.get("walkInterval")
    if type(interval) is not int or not 1800 <= interval <= 604800:
        raise ValueError("Walk interval must be an integer from 1800 to 604800 seconds.")
    max_oids = polling.get("maxOidToProcess")
    if max_oids not in ("", None) and (type(max_oids) is not int or not 1 <= max_oids < 2**63):
        raise ValueError("Max OID to process must be a positive integer or blank.")
    profiles = polling.get("profiles")
    if not isinstance(profiles, list) or any(not isinstance(name, str) or not name for name in profiles):
        raise ValueError("Profiles must be a list of profile names.")
    if type(polling.get("smartProfiles")) is not bool:
        raise ValueError("Smart Profiles must be on or off.")
    return targets, polling


def _discovered_device(row):
    address = row.get("ip")
    if not isinstance(address, str) or "%" in address:
        raise ValueError("This result does not have a valid IP address for Inventory.")
    try:
        address = str(ip_address(address))
    except ValueError:
        raise ValueError("This result does not have a valid IP address for Inventory.") from None
    endpoint = endpoint_key(address, row.get("port"))
    if endpoint is None or not 1 <= endpoint[1] <= 65535:
        raise ValueError("This result does not have a valid SNMP port.")
    _, port = endpoint

    version = row.get("version")
    if version not in ("1", "2c", "3"):
        raise ValueError("This result does not have a supported SNMP version.")
    credential_name = "secret" if version == "3" else "community"
    credential = row.get(credential_name)
    pattern = SECRET_NAME if version == "3" else COMMUNITY
    if not isinstance(credential, str) or not credential.strip() or not pattern.fullmatch(credential):
        raise ValueError(f"This result does not have a valid SNMP {credential_name} for Inventory.")
    device = {
        "address": address, "port": str(port), "version": version,
        "community": "", "secret": "", "securityEngine": "",
    }
    device[credential_name] = credential
    return device


def _outcome(result, status, message):
    result.update(status=status, message=message)


def import_discovered_devices(targets, polling, results, inventory, groups):
    ids = {target["resultId"] for target in targets}
    mongo_ids = list(ids) + [ObjectId(value) for value in ids if ObjectId.is_valid(value)]
    sightings = {str(row["_id"]): row for row in results.find({"_id": {"$in": mongo_ids}})}
    configured, active_groups = active_inventory(inventory, groups)

    outcomes = []
    candidates = defaultdict(list)
    for target in targets:
        result_id = target["resultId"]
        row = sightings.get(result_id)
        result = {
            "resultId": result_id, "address": (row or {}).get("ip"), "port": (row or {}).get("port"),
        }
        outcomes.append(result)
        if row is None:
            _outcome(result, "failed", "This sighting is no longer available. Refresh the results and try again.")
            continue
        try:
            device = _discovered_device(row)
        except ValueError as error:
            _outcome(result, "failed", str(error))
            continue

        result.update(address=device["address"], port=int(device["port"]))
        endpoint = endpoint_key(device["address"], device["port"])
        if endpoint in configured:
            _outcome(result, "skipped", "This device is already configured in Inventory.")
            continue

        group = matched_group(row, active_groups) if target["destination"] == "matchedGroup" else None
        if target["destination"] == "matchedGroup" and group is None:
            _outcome(result, "failed", "The matched group is no longer active in Inventory.")
            continue
        group_name = row["group"] if group is not None else None
        candidates[endpoint].append((result, device, group_name))

    host_conversion = InventoryConversion()
    member_conversion = GroupDeviceConversion()
    handler = HandleNewDevice(groups, inventory)
    group_writes = defaultdict(list)
    for matches in candidates.values():
        result, device, group_name = matches[0]
        if any((peer, destination) != (device, group_name) for _, peer, destination in matches[1:]):
            for conflict, _, _ in matches:
                _outcome(conflict, "failed", "Selected sightings disagree for this IP and port. Choose one sighting.")
            continue
        for duplicate, _, _ in matches[1:]:
            _outcome(duplicate, "skipped", "This IP and port were selected more than once.")

        if group_name is not None:
            member = member_conversion.ui2backend(device)
            if device["version"] == "3":
                member["security_engine"] = ""
            group_writes[group_name].append((result, member))
            continue

        host = host_conversion.ui2backend({**polling, **device}, delete=False)
        try:
            added, message = run_write(lambda session: handler.add_single_host(
                device["address"], device["port"], host, session=session, reactivate=True,
            ))
            _outcome(result, "added" if added else "failed", message or "Added as an individual host.")
        except PyMongoError:
            _outcome(result, "failed", "Could not save this host. Refresh Inventory and try again.")

    for group_name, writes in group_writes.items():
        try:
            responses = handler.add_group_hosts_bulk(
                group_name, active_groups[group_name]["_id"],
                [member for _, member in writes], require_active=True,
            )
        except PyMongoError:
            for result, _ in writes:
                _outcome(result, "failed", "Could not save members of the matched group. Refresh and try again.")
            continue
        for (result, _), response in zip(writes, responses):
            _outcome(result, "added" if response["added"] else "failed",
                     response["message"] or f"Added to group {group_name}.")

    totals = Counter(result["status"] for result in outcomes)
    return {"added": totals["added"], "skipped": totals["skipped"], "failed": totals["failed"], "results": outcomes}
