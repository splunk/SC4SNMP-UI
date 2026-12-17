from abc import abstractmethod
from ipaddress import ip_address
import re


def camel_case2snake_case(txt):
    return ''.join(['_' + i.lower() if i.isupper()
                    else i for i in txt]).lstrip('_')


def snake_case2camel_case(txt):
    result = []
    to_upper = False
    for i in range(len(txt)):
        if txt[i] != "_":
            result.append(txt[i].upper()) if to_upper else result.append(txt[i])
            to_upper = False
        elif txt[i] == "_" and i < len(txt) - 1:
            to_upper = True

    return ''.join(result)


def get_group_or_profile_name_from_backend(document: dict):
    group_or_profile_name = None
    for key in document.keys():
        if key != "_id":
            group_or_profile_name = key
    return group_or_profile_name


def canonical_inventory_address(address):
    """Canonicalize IP literals while preserving hostnames and group names."""
    try:
        return str(ip_address(address))
    except ValueError:
        return address


class Conversion:

    @abstractmethod
    def backend2ui(self, document: dict, **kwargs):
        pass

    @abstractmethod
    def ui2backend(self, document: dict, **kwargs):
        pass


def string_value_to_numeric(value: str):
    try:
        if value.isnumeric():
            return int(value)
        elif value.replace(".", "").isnumeric():
            return float(value)
        else:
            return value
    except ValueError:
        return value


class ProfileConversion(Conversion):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.__backend2ui_conditional_operations = {
            "lt": "less than",
            "gt": "greater than",
            "equals": "equals",
            "in": "in",
            "regex": "regex"
        }
        self.__ui2backend_conditional_operations = {}
        for key, value in self.__backend2ui_conditional_operations.items():
            self.__ui2backend_conditional_operations[value] = key

        self.__backend2ui_profile_types = {
            "field": "smart",
            "base": "base",
            "walk": "walk"
        }
        self.__ui2backend_profile_types = {}
        for key, value in self.__backend2ui_profile_types.items():
            self.__ui2backend_profile_types[value] = key

    def backend2ui(self, document: dict, **kwargs):
        profile_name = get_group_or_profile_name_from_backend(document)
        if "profile_in_inventory" not in kwargs.keys():
            raise ValueError("No profile_in_inventory provided")
        elif profile_name is None:
            raise ValueError("No profile name detected")
        else:
            profile_in_inventory = kwargs["profile_in_inventory"]
            backend_var_binds = document[profile_name]["varBinds"]
            var_binds = []
            for vb in backend_var_binds:
                new_vb = {
                    "component": vb[0],
                    "object": vb[1] if len(vb) >= 2 else "",
                    "index": '.'.join(map(str, vb[2:])) if len(vb) >= 3 else "",
                }
                var_binds.append(new_vb)

            if "condition" in document[profile_name]:
                backend_condition = document[profile_name]["condition"]
                condition_type = self.__backend2ui_profile_types[backend_condition["type"]]
                field = backend_condition["field"] if backend_condition["type"] == "field" else ""
                patterns = [{"pattern": p} for p in backend_condition["patterns"]] \
                    if backend_condition["type"] == "field" else []
                conditions = {
                    "condition": condition_type,
                    "field": field,
                    "patterns": patterns,
                    "conditions": []
                }
            elif "conditions" in document[profile_name]:
                conditional = []
                for back_condition in document[profile_name]["conditions"]:
                    field = back_condition["field"]
                    operation = self.__backend2ui_conditional_operations[back_condition["operation"]]
                    negate_operation = back_condition.get("negate_operation", False)
                    value = []
                    if operation == "in":
                        for v in back_condition["value"]:
                            value.append(str(v))
                    else:
                        value.append(str(back_condition["value"]))
                    conditional.append(
                        {"field": field, "operation": operation, "value": value, "negateOperation": negate_operation}
                    )
                conditions = {
                    "condition": "conditional",
                    "field": "",
                    "patterns": [],
                    "conditions": conditional
                }
            else:
                conditions = {
                    "condition": "standard",
                    "field": "",
                    "patterns": [],
                    "conditions": []
                }

            result = {
                "_id": str(document["_id"]),
                "profileName": profile_name,
                "frequency": document[profile_name].get("frequency", 1),
                "conditions": conditions,
                "varBinds": var_binds,
                "profileInInventory": profile_in_inventory
            }
            return result

    def ui2backend(self, document: dict, **kwargs):
        conditions = None
        condition = None
        if document['conditions']['condition'] == "smart":
            condition = {
                'type': 'field',
                'field': document['conditions']['field'],
                'patterns': [el['pattern'] for el in document['conditions']['patterns']]
            }
        elif document['conditions']['condition'] == "conditional":
            conditions = []
            for ui_condition in document['conditions']['conditions']:
                field = ui_condition["field"]
                operation = self.__ui2backend_conditional_operations[ui_condition["operation"]]
                if operation == "in":
                    value = []
                    for v in ui_condition["value"]:
                        value.append(string_value_to_numeric(v))
                else:
                    value = string_value_to_numeric(ui_condition["value"][0])
                if ui_condition["negateOperation"]:
                    conditions.append(
                        {"field": field, "operation": operation, "value": value, "negate_operation": True}
                    )
                else:
                    conditions.append(
                        {"field": field, "operation": operation, "value": value}
                    )
        elif document['conditions']['condition'] != "standard":
            condition = {
                'type': document['conditions']['condition']
            }
        var_binds = []
        for var_b in document['varBinds']:
            single_var_bind = [var_b['component']]
            if len(var_b['object']) > 0:
                single_var_bind.append(var_b['object'])
                if len(var_b['index']) > 0:
                    single_var_bind += var_b['index'].split(".")
            var_binds.append(single_var_bind)

        item = {
            document['profileName']: {
                'varBinds': var_binds
            }
        }
        if document['conditions']['condition'] != "walk":
            item[document['profileName']].update({'frequency': int(document['frequency'])})
        if condition is not None:
            item[document['profileName']].update({'condition': condition})
        if conditions is not None:
            item[document['profileName']].update({'conditions': conditions})
        return item


class GroupConversion(Conversion):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def backend2ui(self, document: dict, **kwargs):
        if "group_in_inventory" in kwargs.keys():
            group_name = get_group_or_profile_name_from_backend(document)
            result = {
                "_id": str(document["_id"]),
                "groupName": group_name,
                "groupInInventory": kwargs["group_in_inventory"]
            }
            return result
        else:
            raise ValueError("No group_in_inventory provided")

    def ui2backend(self, document: dict, **kwargs):
        result = {
            document["groupName"]: []
        }
        return result


def _port_is_blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


class GroupDeviceConversion(Conversion):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.optional_fields = ["version", "community", "secret", "security_engine"]

    def backend2ui(self, document: dict, **kwargs):
        if "group_id" in kwargs.keys() and "device_id" in kwargs.keys():
            group_id = kwargs["group_id"]
            device_id = kwargs["device_id"]
            port = document.get("port")
            result = {
                "_id": f"{group_id}-{device_id}",
                "groupId": str(group_id),
                "address": document['address'],
                "port": "" if _port_is_blank(port) else str(port),
            }
            for backend_key in self.optional_fields:
                ui_key = snake_case2camel_case(backend_key)
                if backend_key in document.keys():
                    result.update({f'{ui_key}': str(document[backend_key])})
                else:
                    result.update({f'{ui_key}': ""})
            return result
        else:
            raise ValueError("No group_id or device_id provided")

    def ui2backend(self, document: dict, **kwargs):
        result = {
            "address": canonical_inventory_address(document["address"])
        }
        for backend_key in self.optional_fields:
            ui_key = snake_case2camel_case(backend_key)
            if len(document[ui_key]) > 0:
                result.update({f"{backend_key}": str(document[ui_key])})
        port = document.get("port")
        if not _port_is_blank(port):
            result["port"] = int(str(port))
        return result


class InventoryConversion(Conversion):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def ui2backend(self, document: dict, **kwargs):
        if "delete" in kwargs.keys():
            port = document.get("port")
            profiles = ""
            for i in range(len(document['profiles'])):
                profiles += f"{document['profiles'][i]}"
                if i < len(document['profiles'])-1:
                    profiles += ";"
            result = {
                'address': canonical_inventory_address(document['address']),
                'port': 161 if _port_is_blank(port) else int(port),
                'version': document['version'],
                'community': document['community'],
                'secret': document['secret'],
                'security_engine': document['securityEngine'],
                'walk_interval': document['walkInterval'],
                'profiles': profiles,
                'smart_profiles': document['smartProfiles'],
                'max_oid_to_process': int(document['maxOidToProcess'])
                    if str(document.get('maxOidToProcess', "")).strip() else None,
                'delete': kwargs['delete']
            }
            return result
        else:
            raise ValueError("No delete provided")

    def backend2ui(self, document: dict, **kwargs):
        if "inventory_type" not in kwargs.keys():
            raise ValueError("No inventory_type provided")
        profiles_mongo = document['profiles']
        if len(profiles_mongo) > 0:
            profiles = profiles_mongo.split(";")
        else:
            profiles = []
        result = {
            '_id': str(document["_id"]),
            'inventoryType': kwargs['inventory_type'],
            'address': document['address'],
            'port': str(document['port']),
            'version': document['version'],
            'community': document['community'],
            'secret': document['secret'],
            'securityEngine': document['security_engine'],
            'walkInterval': document['walk_interval'],
            'profiles': profiles,
            'smartProfiles': document['smart_profiles'],
            'maxOidToProcess': '' if document.get('max_oid_to_process') is None else document['max_oid_to_process']
        }
        return result


def normalize_discovery_defaults(document):
    """Use the connector's effective settings for legacy drafts and backups."""
    port = document.get("port")
    frequency = document.get("frequency")
    retention = document.get("delete_already_discovered")
    return {
        **document,
        "version": document.get("version") or "2c",
        "port": 161 if port is None else int(port),
        "frequency": 86400 if frequency is None else max(21600, int(frequency)),
        "delete_already_discovered": retention is True or (
            isinstance(retention, str) and retention.strip().lower() in ("true", "t", "yes", "y", "1", "on")
        ),
    }


class DiscoveryConversion(Conversion):
    fields = (
        "network_address", "version", "port", "community", "secret",
        "security_engine", "frequency", "delete_already_discovered", "device_rules",
    )

    @staticmethod
    def _integer(value, pattern=r"[+-]?[0-9]+"):
        if type(value) is int:
            return value
        if isinstance(value, str) and re.fullmatch(pattern, value.strip()):
            try:
                return int(value)
            except ValueError:
                pass
        raise ValueError("Port and frequency must be integers.")

    @staticmethod
    def _text(value, field):
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError(f"{field} must be a string.")
        return value

    @staticmethod
    def _delete_value(value):
        if value is None:
            return False
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            value = value.strip().lower()
            if value in ("true", "t", "yes", "y", "1"):
                return True
            if value in ("false", "f", "no", "n", "0", ""):
                return False
        raise ValueError("Delete already discovered must be true or false.")

    @staticmethod
    def _rules(rules):
        if rules is None:
            return None
        if not isinstance(rules, list):
            raise ValueError("Device rules must be a list.")
        fields = ("name", "patterns", "group")
        normalized = []
        for rule in rules:
            if not isinstance(rule, dict) or any(
                not isinstance(rule.get(field), str) or not rule[field].strip() for field in fields
            ):
                raise ValueError("Each device rule requires a name, pattern, and group.")
            normalized.append({field: rule[field].strip() for field in fields})
        return normalized or None

    def ui2backend(self, document: dict, **kwargs):
        if not isinstance(document, dict):
            raise ValueError("Discovery entry must be a JSON object.")
        port = document.get("port")
        return {
            "name": self._text(document.get("name"), "Name").strip(),
            "network_address": self._text(document.get("networkAddress"), "Network address").strip(),
            "version": self._text(document.get("version", "2c"), "SNMP version"),
            "port": 161 if _port_is_blank(port) else self._integer(port, r"[0-9]+"),
            "community": self._text(document.get("community"), "Community"),
            "secret": self._text(document.get("secret"), "Secret"),
            "security_engine": self._text(document.get("securityEngine"), "Security engine"),
            "frequency": self._integer(document.get("frequency", 86400)),
            "delete_already_discovered": self._delete_value(document.get("deleteAlreadyDiscovered")),
            "device_rules": self._rules(document.get("deviceRules")),
        }

    def backend2ui(self, document: dict, **kwargs):
        document = normalize_discovery_defaults(document)
        return {
            "_id": str(document["_id"]),
            "name": document["name"],
            "networkAddress": document["network_address"],
            "version": document["version"],
            "port": str(document["port"]),
            "community": document.get("community") or "",
            "secret": document.get("secret") or "",
            "securityEngine": document.get("security_engine") or "",
            "frequency": str(document["frequency"]),
            "deleteAlreadyDiscovered": document["delete_already_discovered"],
            "deviceRules": document.get("device_rules") or [],
        }
