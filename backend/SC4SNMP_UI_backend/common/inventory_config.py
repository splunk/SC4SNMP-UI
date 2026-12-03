from functools import wraps

from flask import jsonify

from SC4SNMP_UI_backend.common.discovery_config import configuration_lock


class InventoryConfigBusy(Exception):
    pass


def inventory_config_lock():
    return configuration_lock(
        "sc4snmp:ui:inventory-config",
        InventoryConfigBusy("Inventory configuration is busy. Try again shortly."),
    )


def inventory_config_write(route):
    @wraps(route)
    def wrapped(*args, **kwargs):
        try:
            with inventory_config_lock():
                return route(*args, **kwargs)
        except InventoryConfigBusy as error:
            return jsonify({"message": str(error)}), 409

    return wrapped
