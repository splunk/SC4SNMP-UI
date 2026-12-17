from threading import Lock
from contextlib import nullcontext
from SC4SNMP_UI_backend import mongo_client
from SC4SNMP_UI_backend.apply_changes.handling_chain import CheckJobHandler, ScheduleHandler, SaveConfigToFileHandler
from SC4SNMP_UI_backend.apply_changes.config_to_yaml_utils import ProfilesToYamlDictConversion, ProfilesTempHandling, \
    GroupsToYamlDictConversion, GroupsTempHandling, InventoryToYamlDictConversion, InventoryTempHandling, \
    DiscoveryToYamlDictConversion, DiscoveryTempHandling
from SC4SNMP_UI_backend.common.backend_ui_conversions import normalize_discovery_defaults
from SC4SNMP_UI_backend.common.change_tracking import JOB_TYPES, ensure_config_record, get_revisions, dirty_sections
from SC4SNMP_UI_backend.common.discovery_config import (
    discovery_config_lock, discovery_generation, publish_discovery_snapshot, store_discovery_snapshot,
)
from SC4SNMP_UI_backend.common.inventory_config import inventory_config_lock
from SC4SNMP_UI_backend.apply_changes.tasks import job_available


mongo_groups = mongo_client.sc4snmp.groups_ui
mongo_inventory = mongo_client.sc4snmp.inventory_ui
mongo_profiles = mongo_client.sc4snmp.profiles_ui
mongo_discovery = mongo_client.sc4snmp.discovery_ui

class SingletonMeta(type):
    _instances = {}
    _lock: Lock = Lock()

    def __call__(cls, *args, **kwargs):
        with cls._lock:
            if cls not in cls._instances:
                instance = super().__call__(*args, **kwargs)
                cls._instances[cls] = instance
        return cls._instances[cls]

class ApplyChanges(metaclass=SingletonMeta):
    def __init__(self) -> None:
        """
        ApplyChanges is a singleton responsible for saving the configuration to values.yaml and creating (or
        scheduling) kubernetes jobs. State of the jobs and revisions of the sections are kept in a single mongo
        record, see common.change_tracking.
        """
        self.__save_handler = SaveConfigToFileHandler()
        self.__job_chain = CheckJobHandler()
        self.__job_chain.set_next(ScheduleHandler())
        ensure_config_record()

    def apply_changes(self, section=None):
        """
        Saves and applies the requested section. An explicit section can also be retried with no new edits.
        Callers without a section apply all dirty sections, or retry all available jobs when none
        of the dirty sections can be applied.

        :return: dictionary {job_type: (job_delay, currently_scheduled)} for the jobs that were handled and a list of
                 job types with unapplied changes that were skipped because their job is not available (e.g.
                 discovery disabled in helm values)
        """
        if section is not None:
            if not job_available(section):
                return {}, [section]
            job_types, skipped = [section], []
        else:
            dirty = dirty_sections()
            available = [job_type for job_type in JOB_TYPES if job_available(job_type)]
            job_types = [job_type for job_type in available if job_type in dirty] or available
            skipped = [job_type for job_type in dirty if job_type not in available]

        # Use the same order as Restore when both configuration domains are involved.
        with (
            discovery_config_lock() if "discovery" in job_types else nullcontext(),
            inventory_config_lock() if section != "discovery" else nullcontext(),
        ):
            return self._apply_jobs(section, job_types), skipped

    def _apply_jobs(self, section, job_types):
        revisions = get_revisions()
        yaml_sections = {}
        documents_by_section = {}
        if section != "discovery":
            yaml_sections.update({
                "scheduler.groups": (mongo_groups, GroupsToYamlDictConversion, GroupsTempHandling),
                "scheduler.profiles": (mongo_profiles, ProfilesToYamlDictConversion, ProfilesTempHandling),
                "poller.inventory": (mongo_inventory, InventoryToYamlDictConversion, InventoryTempHandling),
            })
        snapshot_id = None
        if "discovery" in job_types:
            generation = discovery_generation()
            key = "discovery.autodiscovery"
            entries = [
                normalize_discovery_defaults(entry) for entry in mongo_discovery.find({}, {"_id": 0})
            ]
            snapshot_id = store_discovery_snapshot(entries, generation, revisions["discovery"][0])
            documents_by_section[key] = entries
            yaml_sections[key] = (
                mongo_discovery, DiscoveryToYamlDictConversion, DiscoveryTempHandling)
        if yaml_sections:
            self.__save_handler.handle({
                "yaml_sections": yaml_sections, "documents_by_section": documents_by_section,
            })
        if snapshot_id:
            publish_discovery_snapshot(snapshot_id, generation, revisions["discovery"][0])

        results = {}
        for job_type in job_types:
            request = {"job_type": job_type, "revision": revisions[job_type][0]}
            if job_type == "discovery":
                request["snapshot_id"] = snapshot_id
            results[job_type] = self.__job_chain.handle(request)
        return results
