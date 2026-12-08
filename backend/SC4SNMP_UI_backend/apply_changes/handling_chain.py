from abc import abstractmethod, ABC
import ruamel.yaml
from flask import current_app
from SC4SNMP_UI_backend import mongo_client
from SC4SNMP_UI_backend.apply_changes.tasks import run_job, get_job_config
from SC4SNMP_UI_backend.common.change_tracking import get_job_state, set_job_state, mark_applied
from SC4SNMP_UI_backend.common.discovery_config import consume_discovery_snapshot
from SC4SNMP_UI_backend.apply_changes.kubernetes_job import create_job
from kubernetes.client import ApiException
import datetime
import os
from collections.abc import MutableMapping


CHANGES_INTERVAL_SECONDS = 300
TMP_FILE_PREFIX = "sc4snmp_ui_"
TMP_DIR = "/tmp"
VALUES_DIRECTORY = os.getenv("VALUES_DIRECTORY", "")
VALUES_FILE = os.getenv("VALUES_FILE", "")
KEEP_TEMP_FILES = os.getenv("KEEP_TEMP_FILES", "false")
JOB_NAMESPACE = os.getenv("JOB_NAMESPACE", "sc4snmp")
mongo_config_collection = mongo_client.sc4snmp.config_collection
mongo_groups = mongo_client.sc4snmp.groups_ui
mongo_inventory = mongo_client.sc4snmp.inventory_ui
mongo_profiles = mongo_client.sc4snmp.profiles_ui
mongo_discovery = mongo_client.sc4snmp.discovery_ui


class EmptyValuesFileException(Exception):
    def __init__(self, filename):
        self.message = f"{filename} cannot be empty. Check sc4snmp documentation for template."
        super().__init__(self.message)

class YamlParserException(Exception):
    def __init__(self, filename):
        self.message = f"Error occurred while reading {filename}. Check yaml syntax."
        super().__init__(self.message)

class Handler(ABC):
    @abstractmethod
    def set_next(self, handler):
        pass

    @abstractmethod
    def handle(self, request):
        pass


class AbstractHandler(Handler):
    _next_handler: Handler = None

    def set_next(self, handler: Handler) -> Handler:
        self._next_handler = handler
        return handler

    @abstractmethod
    def handle(self, request: dict):
        if self._next_handler:
            return self._next_handler.handle(request)
        return None


class SaveConfigToFileHandler(AbstractHandler):
    def handle(self, request: dict):
        """
        SaveConfigToFileHandler saves current configuration of profiles, groups and inventory from mongo
        to files on the host machine.

        :param request: dictionary with at least one key "yaml_sections". Under this key there should be dictionary
        with the following structure
        {
            "key.to.section": (mongo_collection, MongoToYamlDictConversion, TempFileHandling)
        }
        where:
            - "key.to.section": a key to section of values.yaml file that should be updated (e.g. "scheduler.profiles")
            - mongo_collection: mongo collection with configuration of given section
            - MongoToYamlDictConversion: implementation of this abstract class
            - TempFileHandling: implementation of this abstract class
        """

        yaml = ruamel.yaml.YAML()
        values_file_resolved = True
        values_file_path = os.path.join(VALUES_DIRECTORY, VALUES_FILE)

        if len(VALUES_FILE) == 0 or (VALUES_FILE.split(".")[1] != "yaml" and VALUES_FILE.split(".")[1] != "yml") or \
                not os.path.exists(os.path.join(VALUES_DIRECTORY, VALUES_FILE)):
            # If VALUES_FILE can't be found or wasn't provided, it won't be updated. In this case separate files
            # with configuration of specific section will be saved in the hosts machine.
            values_file_resolved = False
        values = {}
        if values_file_resolved:
            try:
                with open(values_file_path, "r") as file:
                    values = yaml.load(file)
            except ruamel.yaml.parser.ParserError as e:
                current_app.logger.error(f"Error occurred while reading {VALUES_FILE}. Check yaml syntax.")
                raise YamlParserException(VALUES_FILE)
            if values is None:
                current_app.logger.error(f"{VALUES_FILE} cannot be empty. Check sc4snmp documentation for template.")
                raise EmptyValuesFileException(VALUES_FILE)

        if not values_file_resolved or KEEP_TEMP_FILES.lower() in ["t", "true", "y", "yes", "1"]:
            delete_temp_files = False
        else:
            delete_temp_files = True

        for key, value in request["yaml_sections"].items():
            tmp_file_name = TMP_FILE_PREFIX + key.replace(".", "_") + ".yaml"
            directory = VALUES_DIRECTORY if not delete_temp_files else TMP_DIR
            tmp_file_path = os.path.join(directory, tmp_file_name)

            mongo_collection = value[0]
            mongo_to_yaml_conversion = value[1]()
            tmp_file_handling = value[2](tmp_file_path)

            documents = request.get("documents_by_section", {}).get(key)
            if documents is None:
                documents = list(mongo_collection.find())
            converted = mongo_to_yaml_conversion.convert(documents)
            parsed_values = tmp_file_handling.parse_dict_to_yaml(converted, delete_temp_files)

            # update appropriate section values dictionary
            values_keys = key.split(".")
            sub_dict = values
            for value_key in values_keys[:-1]:
                next_dict = sub_dict.get(value_key)
                if not isinstance(next_dict, MutableMapping):
                    # the section is missing or empty (e.g. "discovery:" with no value)
                    next_dict = {}
                    sub_dict[value_key] = next_dict
                sub_dict = next_dict
            sub_dict[values_keys[-1]] = parsed_values

        if values_file_resolved:
            with open(values_file_path, "w") as file:
                yaml.dump(values, file)

        next_chain_request = {}
        if "next" in request:
            next_chain_request = request["next"]
        return super().handle(next_chain_request)


class CheckJobHandler(AbstractHandler):
    def handle(self, request: dict = None):
        """
        CheckJobHandler checks whether a new kubernetes job of the given type (inventory or discovery) with updated
        sc4snmp configuration can be run immediately or should it be scheduled for the future. The state of every job
        type is tracked separately, so applying one type never delays or blocks the other.

        :param request: dictionary with "job_type" and "revision" - the revision of the section that was saved to
                        values.yaml by this apply
        :return: pass dictionary with job_delay in seconds to the next handler
        """
        job_type = request["job_type"]
        revision = request.get("revision", 0)
        snapshot_id = request.get("snapshot_id")
        state = get_job_state(job_type, mongo_config_collection)
        schedule_new_job = True
        if job_type == "discovery":
            job, batch_v1 = get_job_config(job_type, snapshot_id=snapshot_id)
        else:
            set_job_state(job_type, mongo_config_collection, pending_revision=revision)
            job, batch_v1 = get_job_config(job_type)
        if job is None or batch_v1 is None:
            raise ValueError("CheckJobHandler: Job configuration is empty")
        try:
            # Try creating a new kubernetes job immediately. If the previous job of this type is still present in
            # the namespace, ApiException will be thrown.
            create_job(batch_v1, job, JOB_NAMESPACE)
            task_id = state["task_id"]
            if task_id is not None:
                # revoke existing Celery task with the previously scheduled job
                current_app.extensions["celery"].control.revoke(task_id,
                   terminate=True, signal='SIGKILL')
            set_job_state(job_type, mongo_config_collection,
                          previous_job_start_time=datetime.datetime.utcnow(),
                          currently_scheduled=False, task_id=None)
            if job_type == "discovery":
                consume_discovery_snapshot(snapshot_id, mongo_client.sc4snmp)
            else:
                mark_applied(job_type, revision, mongo_config_collection)
            job_delay = 1
            time_difference = 0
            schedule_new_job = False
        except ApiException:
            # Check how many seconds have elapsed since the last time that the job was run. If the time difference
            # is greater than CHANGES_INTERVAL_SECONDS then job can be scheduled within 1 second. Otherwise, calculate how
            # many seconds are left until minimum time difference between updates (CHANGES_INTERVAL_SECONDS).
            last_update = state["previous_job_start_time"]
            if last_update is None:
                # If it's the first time that the job is run but the previous job is still in the namespace
                # then job delay should be equal to CHANGES_INTERVAL_SECONDS.
                job_delay = CHANGES_INTERVAL_SECONDS
                set_job_state(job_type, mongo_config_collection,
                              previous_job_start_time=datetime.datetime.utcnow())
                # time from the last update
                time_difference = 0
            else:
                current_time = datetime.datetime.utcnow()
                delta = current_time - last_update
                time_difference = delta.total_seconds()
                if time_difference > CHANGES_INTERVAL_SECONDS:
                    job_delay = 1
                else:
                    job_delay = int(CHANGES_INTERVAL_SECONDS - time_difference)

        result = {
            "job_type": job_type,
            "job_delay": job_delay,
            "time_from_last_update": time_difference,
            "schedule_new_job": schedule_new_job
        }

        current_app.logger.info(f"CheckJobHandler: {result}")
        return super().handle(result)


class ScheduleHandler(AbstractHandler):
    def handle(self, request: dict):
        """
        ScheduleHandler schedules the kubernetes job of the given type with updated sc4snmp configuration
        """
        job_type = request["job_type"]
        state = get_job_state(job_type, mongo_config_collection)
        currently_scheduled = state["currently_scheduled"]
        if currently_scheduled and not self._is_task_still_scheduled(state.get("task_id")):
            current_app.logger.info(
                f"ScheduleHandler: {job_type} currently_scheduled was True but task_id "
                f"{state.get('task_id')} is no longer known to any worker; resetting stale state."
            )
            set_job_state(job_type, mongo_config_collection, currently_scheduled=False, task_id=None)
            currently_scheduled = False

        if not currently_scheduled and request["schedule_new_job"]:
            # If the task isn't currently scheduled, schedule it and update its state in mongo.
            async_result = run_job.apply_async(args=[job_type], countdown=request["job_delay"], queue='apply_changes')
            set_job_state(job_type, mongo_config_collection, currently_scheduled=True, task_id=async_result.id)
            current_app.logger.info(
                f"ScheduleHandler: scheduling new {job_type} task with the delay of {request['job_delay']} seconds.")
            currently_scheduled = True
        else:
            current_app.logger.info(f"ScheduleHandler: new {job_type} job wasn't scheduled.")
        return request["job_delay"], currently_scheduled

    @staticmethod
    def _is_task_still_scheduled(task_id):
        """
        Check whether task_id is still known to any live Celery worker as a scheduled (ETA)
        task. Returns False (treat as stale) if there's no task_id, or if no worker reports
        it - either because it genuinely doesn't exist anymore, or because inspection itself
        failed (e.g. broker unreachable), which is the same "can't confirm it's alive" case.
        """
        if not task_id:
            return False
        try:
            celery_app = current_app.extensions["celery"]
            scheduled = celery_app.control.inspect().scheduled() or {}
        except Exception as e:
            current_app.logger.warning(
                f"ScheduleHandler: failed to inspect scheduled tasks, treating task_id "
                f"{task_id} as stale: {e}")
            return False
        return any(
            entry.get("request", {}).get("id") == task_id
            for worker_tasks in scheduled.values()
            for entry in worker_tasks
        )
