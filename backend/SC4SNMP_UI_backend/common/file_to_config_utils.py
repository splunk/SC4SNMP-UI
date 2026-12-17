import csv
import io
from ipaddress import ip_network

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from SC4SNMP_UI_backend.common.backend_ui_conversions import (
    canonical_inventory_address, normalize_discovery_defaults,
)


TRUTHY_VALUES = {"t", "true", "y", "yes", "1"}
INVENTORY_CSV_REQUIRED_FIELDS = {
    "address", "port", "version", "community", "secret", "security_engine",
    "walk_interval", "profiles", "smart_profiles", "delete",
}


def str_to_bool(value) -> bool:
    """
    Mirrors the truthiness convention used across the codebase for the
    section-file/values.yaml CSV fields ("t"/"true"/"y"/"yes"/"1" are truthy,
    everything else - including "f"/"false"/"" - is falsy).
    """
    return str(value).strip().lower() in TRUTHY_VALUES


def groups_yaml_to_documents(groups_dict: dict) -> list:
    """
    Inverse of GroupsToYamlDictConversion.convert. Converts a parsed
    scheduler.groups section (a dict of {group_name: [hosts...]}, as written
    directly to sc4snmp_ui_scheduler_groups.yaml) into the groups_ui Mongo
    document shape - one document per group, {group_name: [hosts...]}.
    Mongo assigns "_id" on insert, so it's intentionally omitted here.
    """
    if not groups_dict:
        return []
    for name, devices in groups_dict.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(devices, list):
            raise ValueError("Each group must have a string name and a list of devices.")
        if any(not isinstance(device, dict) or not isinstance(device.get("address"), str)
               or not device["address"].strip() for device in devices):
            raise ValueError("Each group device must have an address.")
    return [{group_name: hosts} for group_name, hosts in groups_dict.items()]


def profiles_yaml_to_documents(profiles_dict: dict) -> list:
    """
    Inverse of ProfilesToYamlDictConversion.convert. Converts a parsed
    scheduler.profiles section (a dict of {profile_name: {...}}, as written
    directly to sc4snmp_ui_scheduler_profiles.yaml) into the profiles_ui
    Mongo document shape - one document per profile, {profile_name: {...}}.
    """
    if not profiles_dict:
        return []
    for name, profile in profiles_dict.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(profile, dict):
            raise ValueError("Each profile must have a string name and a configuration mapping.")
        bindings = profile.get("varBinds")
        if not isinstance(bindings, list) or any(not isinstance(binding, list) or not binding for binding in bindings):
            raise ValueError("Each profile must contain a list of variable bindings.")
    return [{profile_name: profile_body} for profile_name, profile_body in profiles_dict.items()]


def inventory_csv_to_documents(csv_string: str) -> list:
    """
    Inverse of InventoryToYamlDictConversion.convert. Parses the
    poller.inventory literal-block CSV (header: address,port,version,
    community,secret,security_engine,walk_interval,profiles,smart_profiles,
    max_oid_to_process,delete) into the inventory_ui Mongo document shape -
    one dict per row, matching InventoryConversion.ui2backend's output fields.

    max_oid_to_process is optional - a missing column (older section files)
    or a blank cell both mean "unset" (None), so the connector falls back to
    its global default rather than raising on int("").

    Rows whose address is blank or starts with "#" are skipped, mirroring
    the connector's own convention of allowing commented-out inventory rows.
    """
    if not csv_string or not csv_string.strip():
        return []

    reader = csv.DictReader(io.StringIO(csv_string))
    if not INVENTORY_CSV_REQUIRED_FIELDS.issubset(reader.fieldnames or ()):
        raise ValueError("Inventory CSV is missing required columns.")
    documents = []
    active_endpoints = {}
    for row in reader:
        address = (row.get("address") or "").strip()
        if not address or address.startswith("#"):
            continue
        if None in row or any(row[field] is None for field in INVENTORY_CSV_REQUIRED_FIELDS):
            raise ValueError("Inventory CSV contains an incomplete or extra column in a device row.")
        max_oid_raw = (row.get("max_oid_to_process") or "").strip()
        try:
            port = int(row["port"])
            walk_interval = int(row["walk_interval"])
            max_oid = int(max_oid_raw) if max_oid_raw else None
        except ValueError:
            raise ValueError("Inventory ports, walk intervals, and Max OIDs must be integers.") from None
        document = {
            "address": address,
            "port": port,
            "version": row["version"],
            "community": row["community"],
            "secret": row["secret"],
            "security_engine": row["security_engine"],
            "walk_interval": walk_interval,
            "profiles": row["profiles"],
            "smart_profiles": str_to_bool(row["smart_profiles"]),
            "max_oid_to_process": max_oid,
            "delete": str_to_bool(row["delete"]),
        }
        if not document["delete"]:
            canonical_address = canonical_inventory_address(address)
            endpoint = (canonical_address, port)
            canonical_document = {**document, "address": canonical_address}
            if endpoint in active_endpoints:
                if active_endpoints[endpoint] != canonical_document:
                    raise ValueError(f"Inventory CSV contains conflicting active rows for {canonical_address} on port {port}.")
                continue
            active_endpoints[endpoint] = canonical_document
        documents.append(document)
    return documents


def _normalize_device_rules(rules):
    if rules is None:
        return None
    if not isinstance(rules, list) or any(not isinstance(rule, dict) for rule in rules):
        raise ValueError("Discovery device rules must be a list of mappings.")
    return [
        {field: _discovery_text(rule, field) for field in ("name", "patterns", "group")}
        for rule in rules
    ] or None


def _discovery_text(entry, field):
    value = entry.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Discovery {field} must be a string.")
    return value


def _discovery_section_integer(value, default):
    if value is None or value == "":
        return default
    if type(value) is int:
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            pass
    raise ValueError("Discovery port and frequency must be integers.")


def discovery_yaml_to_documents(discovery_dict: dict) -> list:
    """Convert a discovery.autodiscovery mapping to flat discovery_ui documents."""
    if not isinstance(discovery_dict, dict):
        raise ValueError("Discovery section must be a mapping of entry names to configurations.")
    documents = []
    for name, entry in discovery_dict.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(entry, dict):
            raise ValueError("Each Discovery entry must have a string name and a configuration mapping.")
        network_address = _discovery_text(entry, "network_address").strip()
        try:
            ip_network(network_address, strict=False)
        except ValueError:
            raise ValueError("Each Discovery entry must have a valid network_address.") from None
        port = _discovery_section_integer(entry.get("port"), 161)
        if not 1 <= port <= 65535:
            raise ValueError("Discovery port must be between 1 and 65535.")
        frequency = _discovery_section_integer(entry.get("frequency"), 86400)
        if not -(2**63) <= frequency < 2**63:
            raise ValueError("Discovery frequency exceeds the supported range.")
        version = str(entry.get("version") or "2c")
        if version not in ("1", "2c", "3"):
            raise ValueError("Discovery version must be 1, 2c, or 3.")
        retention = entry.get("delete_already_discovered", False)
        documents.append(normalize_discovery_defaults({
            "name": name,
            "network_address": network_address,
            "version": version,
            "port": port,
            "community": _discovery_text(entry, "community"),
            "secret": _discovery_text(entry, "secret"),
            "security_engine": _discovery_text(entry, "security_engine"),
            "frequency": frequency,
            "delete_already_discovered": retention,
            "device_rules": _normalize_device_rules(entry.get("device_rules")),
        }))
    return documents


def load_discovery_yaml_documents(stream):
    """Read Discovery section files using the YAML dialect used by the exporter."""
    try:
        discovery_section = YAML(typ="safe", pure=True).load(stream)
    except YAMLError:
        raise ValueError("Discovery section contains invalid YAML or duplicate keys.") from None
    return discovery_yaml_to_documents(discovery_section)
