from contextlib import nullcontext

from flask import Blueprint, jsonify, current_app, request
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
from SC4SNMP_UI_backend.common.mongo_utils import run_write
from SC4SNMP_UI_backend.common.change_tracking import JOB_TYPES, mark_section_dirty
from SC4SNMP_UI_backend.common.discovery_config import DiscoveryConfigBusy, discovery_config_lock
import os
import traceback
import yaml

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


def _load_yaml_section(section_key):
    """
    Return None for a missing file. Discovery is parsed and validated in full
    before any collection is written.
    """
    file_path = _section_file_path(section_key)
    if not os.path.exists(file_path):
        return None
    with open(file_path, "r") as file:
        if section_key == "discovery":
            return load_discovery_yaml_documents(file)
        return yaml.safe_load(file)


def _reconcile_inventory(inventory_documents, session=None):
    """
    Orphan-safe replace of inventory_ui: hosts/groups no longer present in the
    restored section file are marked delete=True (mirroring the soft-delete
    inventory/routes.py itself performs) so the connector loader tears down
    their RedBeat walk schedules on the next Apply Changes, rather than the
    rows just vanishing from Mongo with their schedules left orphaned in
    Redis. Rows still present in the file are upserted by {address, port},
    clearing any prior delete=True on rows that reappear.
    """
    parsed_keys = {(doc["address"], doc["port"]) for doc in inventory_documents}
    existing_records = list(mongo_inventory.find({"delete": False}, session=session))
    for record in existing_records:
        if (record["address"], record["port"]) not in parsed_keys:
            mongo_inventory.update_one(
                {"_id": record["_id"]}, {"$set": {"delete": True}}, session=session
            )

    for doc in inventory_documents:
        mongo_inventory.update_one(
            {"address": doc["address"], "port": doc["port"]},
            {"$set": doc},
            upsert=True,
            session=session,
        )


def _restore_documents(session, groups_yaml, profiles_yaml, inventory_yaml, discovery_documents):
    """
    Performs all Mongo writes for a restore, forwarding session (possibly
    None) to every write so common.mongo_utils.run_write can commit them
    atomically when the deployment supports transactions.
    """
    if groups_yaml is not None:
        group_documents = groups_yaml_to_documents(groups_yaml)
        mongo_groups.delete_many({}, session=session)
        if group_documents:
            mongo_groups.insert_many(group_documents, session=session)

    if profiles_yaml is not None:
        profile_documents = profiles_yaml_to_documents(profiles_yaml)
        mongo_profiles.delete_many({}, session=session)
        if profile_documents:
            mongo_profiles.insert_many(profile_documents, session=session)

    if inventory_yaml is not None:
        inventory_csv = (inventory_yaml or {}).get("inventory", "")
        inventory_documents = inventory_csv_to_documents(inventory_csv)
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
    """
    Restores profiles, groups, inventory and discovery from the on-disk section files
    (sc4snmp_ui_scheduler_groups.yaml / sc4snmp_ui_scheduler_profiles.yaml /
    sc4snmp_ui_poller_inventory.yaml / sc4snmp_ui_discovery_autodiscovery.yaml) into their *_ui Mongo collections,
    then triggers the same Apply Changes flow as /apply-changes so the connector's Jobs pick the restored
    configuration up (both UI visibility and polling). This is the only inverse (file -> Mongo) path in the
    backend; everywhere else Mongo is the sole source of truth.
    """
    groups_yaml = _load_yaml_section("groups")
    profiles_yaml = _load_yaml_section("profiles")
    inventory_yaml = _load_yaml_section("inventory")
    try:
        discovery_documents = _load_yaml_section("discovery")
    except ValueError as error:
        return jsonify({"message": f"Unable to restore Discovery: {error}"}), 400

    if groups_yaml is None and profiles_yaml is None and inventory_yaml is None and discovery_documents is None:
        result = jsonify({"message": "No section files found in the values directory to restore from."})
        return result, 400

    restoring_discovery = discovery_documents is not None
    with discovery_config_lock() if restoring_discovery else nullcontext():
        run_write(lambda session: _restore_documents(
            session, groups_yaml, profiles_yaml, inventory_yaml, discovery_documents,
        ))
        if groups_yaml is not None or profiles_yaml is not None or inventory_yaml is not None:
            mark_section_dirty("inventory")
        if restoring_discovery:
            mark_section_dirty("discovery")
        changes = ApplyChanges()
        results, skipped = changes.apply_changes(discovery_locked=restoring_discovery)
    message = "Configuration was restored from section files. " + _describe_results(results, skipped)
    result = jsonify({"message": message})
    return result, 200


@apply_changes_blueprint.errorhandler(Exception)
def handle_exception(e):
    if isinstance(e, DiscoveryConfigBusy):
        return jsonify({"message": str(e)}), 409
    current_app.logger.error(traceback.format_exc())
    if isinstance(e, (EmptyValuesFileException, YamlParserException, JobNotConfiguredException)):
        result = jsonify({"message": e.message})
        return result, 400

    result = jsonify({"message": "Undentified error. Check logs."})
    return result, 400
