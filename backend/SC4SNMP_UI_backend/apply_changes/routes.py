from contextlib import nullcontext

from flask import Blueprint, jsonify, current_app, request
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from SC4SNMP_UI_backend.auth.utils import login_required
from SC4SNMP_UI_backend.apply_changes.apply_changes import ApplyChanges
from SC4SNMP_UI_backend.apply_changes.apply_changes import mongo_discovery
from SC4SNMP_UI_backend.apply_changes import handling_chain
from SC4SNMP_UI_backend.apply_changes.tasks import JobNotConfiguredException
from SC4SNMP_UI_backend.apply_changes.handling_chain import (
    EmptyValuesFileException,
    YamlParserException,
    mongo_groups,
    mongo_inventory,
    mongo_profiles,
)
from SC4SNMP_UI_backend.common.file_to_config_utils import (
    groups_yaml_to_documents,
    profiles_yaml_to_documents,
    inventory_csv_to_documents,
    load_discovery_yaml_documents,
)
from SC4SNMP_UI_backend.common.backend_ui_conversions import canonical_inventory_address
from SC4SNMP_UI_backend.common.mongo_utils import run_write
from SC4SNMP_UI_backend.common.change_tracking import JOB_TYPES, mark_section_dirty
from SC4SNMP_UI_backend.common.discovery_config import DiscoveryConfigBusy, discovery_config_lock
from SC4SNMP_UI_backend.common.inventory_config import InventoryConfigBusy, inventory_config_lock
from SC4SNMP_UI_backend.common.yaml_files import values_files_lock
import os
import traceback

apply_changes_blueprint = Blueprint('common_blueprint', __name__)
JOB_CREATION_RETRIES = int(os.getenv("JOB_CREATION_RETRIES", 10))

# Maps a section name to its key in values.yaml, used to derive the section
# file name the same way SaveConfigToFileHandler does (TMP_FILE_PREFIX +
# key.replace(".", "_") + ".yaml").
SECTION_FILE_KEYS = {
    "groups": "scheduler.groups",
    "profiles": "scheduler.profiles",
    "inventory": "poller.inventory",
    "discovery": "discovery.autodiscovery",
}


def _section_file_path(section_key):
    file_name = handling_chain.TMP_FILE_PREFIX + SECTION_FILE_KEYS[section_key].replace(".", "_") + ".yaml"
    return os.path.join(handling_chain.VALUES_DIRECTORY, file_name)


def _load_section_documents(section_key):
    """Return None for a missing file or the validated documents for that section."""
    file_path = _section_file_path(section_key)
    if not os.path.exists(file_path):
        return None
    with open(file_path, "r", encoding="utf-8") as file:
        if section_key == "discovery":
            return load_discovery_yaml_documents(file)
        try:
            section = YAML(typ="safe", pure=True).load(file)
        except YAMLError:
            raise ValueError("Section contains invalid YAML or duplicate keys.") from None

    if not isinstance(section, dict):
        raise ValueError("Section must be a YAML mapping.")
    if section_key == "groups":
        return groups_yaml_to_documents(section)
    if section_key == "profiles":
        return profiles_yaml_to_documents(section)
    inventory = section.get("inventory", "" if not section else None)
    if not isinstance(inventory, str):
        raise ValueError("The inventory key must contain a CSV string.")
    return inventory_csv_to_documents(inventory)


def _reconcile_inventory(inventory_documents, session=None):
    """
    Orphan-safe replace of inventory_ui: hosts/groups no longer present in the
    restored section file are marked delete=True (mirroring the soft-delete
    inventory/routes.py itself performs) so the connector loader tears down
    their RedBeat walk schedules on the next Apply Changes, rather than the
    rows just vanishing from Mongo with their schedules left orphaned in
    Redis. Match active rows by normalized endpoint, keeping a matching stored
    spelling so existing scheduler keys can be reused. Deletions keep their
    original spelling so they can remove the corresponding scheduler keys.
    """
    existing_records = list(mongo_inventory.find({"delete": False}, session=session))
    deletion_keys = {(doc["address"], doc["port"]) for doc in inventory_documents if doc["delete"]}
    stored_addresses = {}
    for record in existing_records:
        address, port = record["address"], record["port"]
        if (address, port) in deletion_keys:
            continue
        canonical_address = canonical_inventory_address(address)
        key = (canonical_address, port)
        if key not in stored_addresses or address == canonical_address:
            stored_addresses[key] = address

    reconciled = {}
    for doc in inventory_documents:
        address, port = doc["address"], doc["port"]
        if not doc["delete"]:
            key = (canonical_inventory_address(address), port)
            default_address = address if key in deletion_keys else key[0]
            address = stored_addresses.get(key, default_address)
        reconciled[(address, port)] = {**doc, "address": address}

    for record in existing_records:
        if (record["address"], record["port"]) not in reconciled:
            mongo_inventory.update_one(
                {"_id": record["_id"]}, {"$set": {"delete": True}}, session=session
            )

    for (address, port), doc in reconciled.items():
        mongo_inventory.update_one(
            {"address": address, "port": port},
            {"$set": doc},
            upsert=True,
            session=session,
        )


def _restore_documents(session, group_documents, profile_documents, inventory_documents, discovery_documents):
    """
    Performs all Mongo writes for a restore, forwarding session (possibly
    None) to every write so common.mongo_utils.run_write can commit them
    atomically when the deployment supports transactions.
    """
    if group_documents is not None:
        mongo_groups.delete_many({}, session=session)
        if group_documents:
            mongo_groups.insert_many(group_documents, session=session)

    if profile_documents is not None:
        mongo_profiles.delete_many({}, session=session)
        if profile_documents:
            mongo_profiles.insert_many(profile_documents, session=session)

    if inventory_documents is not None:
        _reconcile_inventory(inventory_documents, session=session)

    if discovery_documents is not None:
        mongo_discovery.delete_many({}, session=session)
        if discovery_documents:
            mongo_discovery.insert_many(discovery_documents, session=session)


def _describe_results(results, skipped):
    """
    Builds a message about the jobs handled by one apply. One sentence per job type, because the types are
    scheduled independently.
    """
    parts = []
    for job_type, (job_delay, currently_scheduled) in results.items():
        label = job_type.capitalize()
        if job_delay <= 1 and currently_scheduled:
            parts.append(
                f"{label}: there might be previous kubernetes job still present in the namespace. Configuration update "
                f"will be retried {JOB_CREATION_RETRIES} times. If your configuration won't be updated in a few "
                f"minutes, make sure that snmp-splunk-connect-for-snmp-{job_type} job isn't present in your "
                f"kubernetes deployment namespace and click 'Apply changes' button once again.")
        else:
            parts.append(f"{label}: configuration will be updated in approximately {job_delay} seconds.")
    for job_type in skipped:
        parts.append(f"{job_type.capitalize()}: skipped, {job_type} is disabled in the helm values "
                     f"(job configuration is not available).")
    return " ".join(parts)


@apply_changes_blueprint.route("/apply-changes", methods=['POST'])
@login_required
def apply_changes():
    section = request.args.get("section")
    if section is not None and section not in JOB_TYPES:
        return jsonify({"message": "Apply section must be inventory or discovery."}), 400
    changes = ApplyChanges()
    results, skipped = changes.apply_changes(section)
    result = jsonify({"message": _describe_results(results, skipped)})
    return result, 200


@apply_changes_blueprint.route("/load-config", methods=['POST'])
@login_required
def load_config():
    """Restore section files into the editable Mongo collections for a later Apply."""
    directory = handling_chain.VALUES_DIRECTORY
    if not os.path.isdir(directory):
        return jsonify({"message": "No section files found in the values directory to restore from."}), 400
    documents = {}
    with values_files_lock(directory, shared=True):
        for section in SECTION_FILE_KEYS:
            try:
                documents[section] = _load_section_documents(section)
            except ValueError as error:
                return jsonify({"message": f"Unable to restore {section.capitalize()}: {error}"}), 400

    group_documents = documents["groups"]
    profile_documents = documents["profiles"]
    inventory_documents = documents["inventory"]
    discovery_documents = documents["discovery"]
    inventory_sources = (group_documents, profile_documents, inventory_documents)
    restored_inventory = any(source is not None for source in inventory_sources)
    restored_discovery = discovery_documents is not None
    if not restored_inventory and not restored_discovery:
        return jsonify({"message": "No section files found in the values directory to restore from."}), 400

    with (
        discovery_config_lock() if restored_discovery else nullcontext(),
        inventory_config_lock() if restored_inventory else nullcontext(),
    ):
        run_write(lambda session: _restore_documents(
            session, group_documents, profile_documents, inventory_documents, discovery_documents,
        ))
        if restored_inventory:
            mark_section_dirty("inventory")
        if restored_discovery:
            mark_section_dirty("discovery")

    messages = ["Configuration drafts were restored from section files."]
    if restored_inventory:
        messages.append("Select Apply changes on Profiles, Groups, or Inventory to activate the restored polling configuration.")
    if restored_discovery:
        messages.append("Select Apply changes on Discovery to activate the restored Discovery entries.")
    return jsonify({"message": " ".join(messages)}), 200


@apply_changes_blueprint.errorhandler(Exception)
def handle_exception(e):
    if isinstance(e, (DiscoveryConfigBusy, InventoryConfigBusy)):
        return jsonify({"message": str(e)}), 409
    current_app.logger.error(traceback.format_exc())
    if isinstance(e, (EmptyValuesFileException, YamlParserException, JobNotConfiguredException)):
        result = jsonify({"message": e.message})
        return result, 400

    result = jsonify({"message": "Undentified error. Check logs."})
    return result, 400
