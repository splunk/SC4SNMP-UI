import re
from SC4SNMP_UI_backend import mongo_client
from enum import Enum
from typing import Callable
from bson import ObjectId
from SC4SNMP_UI_backend.common.backend_ui_conversions import (
    InventoryConversion, canonical_inventory_address, get_group_or_profile_name_from_backend,
)
from SC4SNMP_UI_backend.common.mongo_utils import run_write

mongo_groups = mongo_client.sc4snmp.groups_ui
mongo_inventory = mongo_client.sc4snmp.inventory_ui
inventory_conversion = InventoryConversion()

class HostConfiguration(Enum):
    SINGLE = 1
    GROUP = 2

def get_inventory_type(document):
    if list(mongo_groups.find({document["address"]: {"$exists": 1}})):
        result = "Group"
    else:
        result = "Host"
    return result

def get_inventory_types_bulk(records):
    """
    Resolve Host/Group type for a page of inventory records with a single groups_ui
    query instead of one per-record query (see get_inventory_type). Returns a dict
    mapping each record's address to "Group" or "Host".
    """
    addresses = [record["address"] for record in records]
    if not addresses:
        return {}
    matched_groups = mongo_groups.find({"$or": [{address: {"$exists": True}} for address in addresses]})
    matched_names = {get_group_or_profile_name_from_backend(group) for group in matched_groups}
    return {address: ("Group" if address in matched_names else "Host") for address in addresses}

def profile_name_regex(profile_name: str) -> str:
    """
    Inventory stores profiles as one ';'-separated string, so match the name only as a whole entry
    (not as a substring of another profile name) and escape regex metacharacters in it.
    """
    return f"(^|;){re.escape(profile_name)}(;|$)"


def update_profiles_in_inventory(profile_to_search: str, process_record: Callable, **kwargs):
    """
    When profile is edited, then in some cases inventory records using this profile should be updated.

    :param profile_to_search: name of the profile which should be updated in the inventory
    :param process_record: function to process profiles in record. It should accept index of the profile to update,
    the whole record dictionary and kwargs passed by user.
    :param kwargs: additional variables which user can pass to process_record function
    :return:
    """
    inventory_records = list(mongo_inventory.find({"profiles": {"$regex": profile_name_regex(profile_to_search)}, "delete": False}))
    for record in inventory_records:
        record_id = record["_id"]
        record_updated = inventory_conversion.backend2ui(record, inventory_type=None) # inventory_type isn't used
        index_to_update = record_updated["profiles"].index(profile_to_search)
        record_updated = process_record(index_to_update, record_updated, kwargs)
        record_updated = inventory_conversion.ui2backend(record_updated, delete=False)
        record_updated["address"] = record["address"]
        mongo_inventory.update_one({"_id": ObjectId(record_id)}, {"$set": record_updated})
    return inventory_records


class HandleNewDevice:
    def __init__(self, mongo_groups, mongo_inventory):
        self._mongo_groups = mongo_groups
        self._mongo_inventory = mongo_inventory

    def _is_host_in_group(self, address, port, session=None) -> (bool, str, str):
        find_kwargs = {"session": session} if session is not None else {}
        groups_from_inventory = list(self._mongo_inventory.find({"address": {"$regex": "^[a-zA-Z_-].*"}, "delete": False}, **find_kwargs))
        break_occurred = False

        host_in_group = False
        group_id = None
        device_id = None
        group_name = None

        for group_config in groups_from_inventory:
            group_config_name = group_config["address"]
            group_name = group_config_name
            group_port = group_config["port"]
            group = list(self._mongo_groups.find({group_config_name: {"$exists": 1}}, **find_kwargs))
            if len(group) > 0:
                group = group[0]
                for i, device in enumerate(group[group_config_name]):
                    device_port = device.get("port") or group_port or 161
                    if canonical_inventory_address(device["address"]) == address and int(device_port) == int(port):
                        host_in_group = True
                        group_id = str(group["_id"])
                        device_id = i
                        break_occurred = True
                        break
            if break_occurred:
                break

        return host_in_group, group_id, device_id, group_name

    def _is_host_configured(self, address: str, port: str, session=None):
        address = canonical_inventory_address(address)
        find_kwargs = {"session": session} if session is not None else {}
        address_query = {"$regex": ":"} if ":" in address else address
        existing_inventory_record = [
            record for record in self._mongo_inventory.find(
                {"address": address_query, "port": int(port), "delete": False}, **find_kwargs
            )
            if canonical_inventory_address(record["address"]) == address
        ]
        # Only consume tombstones for the same scheduler key. Other IPv6 spellings
        # may still have schedules that the connector needs to remove.
        deleted_inventory_record = list(self._mongo_inventory.find({'address': address, 'port': int(port), "delete": True}, **find_kwargs))

        host_configured = False
        host_configuration = None
        existing_id_string = None
        group_name = None

        if len(existing_inventory_record) > 0:
            host_configured = True
            host_configuration = HostConfiguration.SINGLE
            existing_id_string = str(existing_inventory_record[0]["_id"])
        else:
            host_in_group, group_id, device_id, group_name = self._is_host_in_group(address, port, session=session)
            if host_in_group:
                host_configured = True
                host_configuration = HostConfiguration.GROUP
                existing_id_string = f"{group_id}-{device_id}"

        return host_configured, deleted_inventory_record, host_configuration, existing_id_string, group_name

    def add_single_host(self, address, port, device_object=None, add: bool=True, session=None, *, reactivate=False):
        host_configured, deleted_inventory_record, host_configuration, existing_id_string, group_name = \
            self._is_host_configured(address, port, session=session)
        find_kwargs = {"session": session} if session is not None else {}
        groups = list(self._mongo_groups.find({address: {"$exists": True}}, **find_kwargs))
        if host_configured:
            host_location_message = "in the inventory" if host_configuration == HostConfiguration.SINGLE else \
                f"in group {group_name}"
            message = f"Host {address}:{port} already exists {host_location_message}. Record was not added."
            host_added = False
        elif groups:
            message = f"There is a group with the same name configured. Record {address} can't be added as a single host."
            host_added = False
        else:
            if add and device_object is not None:
                if reactivate and deleted_inventory_record:
                    self._mongo_inventory.replace_one(
                        {"_id": deleted_inventory_record[0]["_id"]}, device_object, **find_kwargs
                    )
                else:
                    self._mongo_inventory.insert_one(device_object, **find_kwargs)
                    if deleted_inventory_record:
                        self._mongo_inventory.delete_one({"_id": deleted_inventory_record[0]["_id"]}, **find_kwargs)
            message = None
            host_added = True
        return host_added, message

    def edit_single_host(self, address: str, port: str, host_id: str, device_object=None, edit: bool=True):
        host_configured, deleted_inventory_record, host_configuration, existing_id_string, group_name =\
            self._is_host_configured(address, port)

        if not host_configured or (host_configured and host_id == existing_id_string):
            message = "success"
            host_edited = True
            if edit and device_object is not None:
                host_id = ObjectId(host_id)
                previous_device_object = list(self._mongo_inventory.find({"_id": host_id}))[0]
                previous_address = previous_device_object["address"]
                previous_endpoint = (canonical_inventory_address(previous_address), int(previous_device_object["port"]))
                if (canonical_inventory_address(address), int(port)) != previous_endpoint:
                    host_added, add_message = self.add_single_host(address, port, device_object, True)
                    if not host_added:
                        host_edited = False
                        message = add_message
                    else:
                        self._mongo_inventory.update_one({"_id": ObjectId(host_id)}, {"$set": {"delete": True}})
                        message = "Address or port was edited which resulted in deleting the old device and creating " \
                                  "the new one at the end of the list."
                else:
                    # Alternate IPv6 spellings are the same edit, so keep the existing scheduler key.
                    updated = {**device_object, "address": previous_address}
                    self._mongo_inventory.update_one({"_id": host_id}, {"$set": updated})
                    if address == previous_address and deleted_inventory_record:
                        self._mongo_inventory.delete_one({"_id": deleted_inventory_record[0]["_id"]})
        else:
            host_location_message = "in the inventory" if host_configuration == HostConfiguration.SINGLE else \
                f"in group {group_name}"
            message = f"Host {address}:{port} already exists {host_location_message}. Record was not edited."
            host_edited = False
        return host_edited, message

    def add_group_host(self, group_name: str, group_id: ObjectId, device_object: dict):
        group_from_inventory = list(self._mongo_inventory.find({"address": group_name, "delete": False}))
        group = list(self._mongo_groups.find({"_id": group_id}, {"_id": 0}))
        group = group[0]
        address = device_object["address"]
        port = str(device_object.get("port", ""))
        if len(group_from_inventory) > 0:
            device_port = port if len(port)>0 else str(group_from_inventory[0]["port"])
            host_added, message = self.add_single_host(address, device_port, add=False)
        else:
            new_device_port = int(port) if len(port) > 0 else -1
            host_added = True
            message = None
            for device in group[group_name]:
                old_device_port = device.get('port', -1)
                if canonical_inventory_address(device["address"]) == address and old_device_port == new_device_port:
                    message = f"Host {address}:{port} already exists in group {group_name}. Record was not added."
                    host_added = False
        if host_added:
            group[group_name].append(device_object)
            new_values = {"$set": group}
            self._mongo_groups.update_one({"_id": group_id}, new_values)
        return host_added, message

    def add_group_hosts_bulk(self, group_name: str, group_id: ObjectId, device_objects: list, *, require_active=False):
        """
        Adds multiple devices to a group in a single atomic write, instead of looping
        add_group_host per device (which would mean N reads + N writes with no
        atomicity). Reuses the same uniqueness rules as add_group_host - global
        uniqueness across the whole inventory when the group is activated in the
        inventory, group-local uniqueness otherwise - plus dedup within the submitted
        batch itself, since the DB-based checks can't see sibling rows in the same
        request.

        The read, the accept/reject decisions and the write all run inside one
        run_write callback against a single snapshot. Deciding against an earlier,
        outer read and only re-reading for the write itself would let a concurrent
        write - landing after the decision but before the write - go undetected by
        the duplicate checks, since they only see what was true when first read.

        :param group_name: name of the group (dynamic dict key in the group document)
        :param group_id: ObjectId of the group document
        :param device_objects: backend-shaped device dicts (already run through
            GroupDeviceConversion.ui2backend), in submission order
        :return: list of dicts, one per device_object in the same order:
            {"address": str, "port": int|None, "added": bool, "message": str|None}
        """
        def _write(session):
            group_from_inventory = list(
                self._mongo_inventory.find({"address": group_name, "delete": False}, session=session)
            )
            groups = list(self._mongo_groups.find({"_id": group_id}, {"_id": 0}, session=session))
            if require_active and (not group_from_inventory or not groups or group_name not in groups[0]):
                return [
                    {"address": device["address"], "port": device.get("port"), "added": False,
                     "message": "The matched group is no longer active in Inventory."}
                    for device in device_objects
                ]
            grp = groups[0]
            in_inventory = len(group_from_inventory) > 0

            seen_in_batch = set()
            accepted = []
            results = []

            for device_object in device_objects:
                address = device_object["address"]
                port = str(device_object.get("port", ""))

                if in_inventory:
                    device_port = port or str(group_from_inventory[0]["port"] or 161)
                    batch_key = f"{address}:{device_port}"
                    if batch_key in seen_in_batch:
                        host_added, message = False, \
                            f"Host {address}:{device_port} already exists in the submitted batch. Record was not added."
                    else:
                        host_added, message = self.add_single_host(address, device_port, add=False, session=session)
                else:
                    new_device_port = int(port) if len(port) > 0 else -1
                    batch_key = f"{address}:{new_device_port}"
                    if batch_key in seen_in_batch:
                        host_added, message = False, \
                            f"Host {address}:{port} already exists in the submitted batch. Record was not added."
                    else:
                        host_added, message = True, None
                        for existing_device in grp[group_name]:
                            old_device_port = existing_device.get('port', -1)
                            if canonical_inventory_address(existing_device["address"]) == address and old_device_port == new_device_port:
                                host_added = False
                                message = f"Host {address}:{port} already exists in group {group_name}. Record was not added."
                                break

                if host_added:
                    seen_in_batch.add(batch_key)
                    accepted.append(device_object)

                results.append({
                    "address": address,
                    "port": device_object.get("port"),
                    "added": host_added,
                    "message": message,
                })

            if accepted:
                grp[group_name].extend(accepted)
                self._mongo_groups.update_one({"_id": group_id}, {"$set": grp}, session=session)

            return results

        return run_write(_write)

    def edit_group_host(self, group_name: str, group_id: ObjectId, device_id: str, device_object: dict):
        group_from_inventory = list(self._mongo_inventory.find({"address": group_name, "delete": False}))
        group = list(self._mongo_groups.find({"_id": group_id}))
        group = group[0]
        address = device_object["address"]
        port = str(device_object.get("port", ""))
        if len(group_from_inventory) > 0:
            device_port = port if len(port) > 0 else str(group_from_inventory[0]["port"])
            host_edited, message = self.edit_single_host(address, device_port, device_id, edit=False)
        else:
            new_device_port = int(port) if len(port) > 0 else -1
            host_edited = True
            message = None
            for i, device in enumerate(group[group_name]):
                old_device_port = device.get('port', -1)
                old_device_id = f"{i}"
                if (canonical_inventory_address(device["address"]) == address
                        and old_device_port == new_device_port and old_device_id != device_id):
                    message = f"Host {address}:{port} already exists in group {group_name}. Record was not edited."
                    host_edited = False
        if host_edited:
            previous = group[group_name][int(device_id)]
            if canonical_inventory_address(previous["address"]) == address:
                device_object["address"] = previous["address"]
            if previous.get("security_engine") == "" and device_object.get("version") == "3":
                # Preserve an explicit runtime lookup override when the editor leaves it blank.
                device_object.setdefault("security_engine", "")
            group[group_name][int(device_id)] = device_object
            new_values = {"$set": group}
            mongo_groups.update_one({"_id": ObjectId(group_id)}, new_values)
        return host_edited, message

    def add_group_to_inventory(self, group_name: str, group_port: str, group_object=None, add: bool = True):
        group_added = True
        message = None
        existing_inventory_record = list(self._mongo_inventory.find({'address': group_name, "delete": False}))
        deleted_inventory_record = list(self._mongo_inventory.find({'address': group_name, "delete": True}))
        group = list(self._mongo_groups.find({group_name: {"$exists": 1}}))
        if len(group) == 0:
            group_added = False
            message = f"Group {group_name} doesn't exist in the configuration. Record was not added."
        elif len(existing_inventory_record) > 0:
            group_added = False
            message = f"Group {group_name} has already been added to the inventory. Record was not added."
        else:
            group = group[0]
            devices_in_group = dict()
            for i, device in enumerate(group[group_name]):
                device_port = str(device.get("port", group_port))
                address = canonical_inventory_address(device["address"])
                device_added, message = self.add_single_host(address, device_port, add=False)
                if not device_added:
                    group_added = False
                    message = f"Can't add group {group_name}. {message}"
                    break
                else:
                    if f"{address}:{device_port}" in devices_in_group:
                        message = f"Can't add group {group_name}. Device {address}:{device_port} was configured multiple times in this group. Record was not added."
                        group_added = False
                        break
                    else:
                        devices_in_group[f"{address}:{device_port}"] = 1

        if group_added and add and group_object is not None:
            if len(deleted_inventory_record) > 0:
                self._mongo_inventory.delete_one({"_id": deleted_inventory_record[0]["_id"]})
            self._mongo_inventory.insert_one(group_object)
        return group_added, message

    def edit_group_in_inventory(self, group_name: str, group_id: str, group_object=None, edit: bool = True):
        group_id = ObjectId(group_id)
        existing_inventory_record = list(self._mongo_inventory.find({'address': group_name, "delete": False}))
        deleted_inventory_record = list(self._mongo_inventory.find({'address': group_name, "delete": True}))
        group = list(self._mongo_groups.find({group_name: {"$exists": 1}}))
        if len(group) == 0:
            group_edited = False
            message = f"Group {group_name} doesn't exist in the configuration. Record was not edited."
        elif len(existing_inventory_record) == 0 or (len(existing_inventory_record) > 0 and existing_inventory_record[0]["_id"] == group_id):
            message = "success"
            group_edited = True
            if edit and group_object is not None:
                previous_group_object = list(self._mongo_inventory.find({"_id": group_id}))[0]
                if group_name != previous_group_object["address"]:
                    group_added, add_message = self.add_group_to_inventory(group_name, str(group_object["port"]), group_object, True)
                    if not group_added:
                        group_edited = False
                        message = add_message
                    else:
                        self._mongo_inventory.update_one({"_id": ObjectId(group_id)}, {"$set": {"delete": True}})
                        message = "Group name was edited which resulted in deleting the old group and creating new " \
                                  "one at the end of the list."
                else:
                    self._mongo_inventory.update_one({"_id": group_id}, {"$set": group_object})
                    if len(deleted_inventory_record) > 0:
                        self._mongo_inventory.delete_one({"_id": deleted_inventory_record[0]["_id"]})
        else:
            message = f"Group with name {group_name} already exists. Record was not edited."
            group_edited = False

        return group_edited, message
