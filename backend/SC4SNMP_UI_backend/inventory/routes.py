from bson import ObjectId
from flask import request, Blueprint, jsonify
from SC4SNMP_UI_backend import mongo_client
from SC4SNMP_UI_backend.auth.utils import login_required
from SC4SNMP_UI_backend.common.backend_ui_conversions import InventoryConversion
from SC4SNMP_UI_backend.common.inventory_utils import HandleNewDevice, get_inventory_type, get_inventory_types_bulk
from SC4SNMP_UI_backend.common.change_tracking import mark_section_dirty
from SC4SNMP_UI_backend.common.inventory_config import inventory_config_write

inventory_blueprint = Blueprint('inventory_blueprint', __name__)

inventory_conversion = InventoryConversion()
mongo_groups = mongo_client.sc4snmp.groups_ui
mongo_inventory = mongo_client.sc4snmp.inventory_ui

@inventory_blueprint.route('/inventory/<page_num>/<dev_per_page>')
@login_required
def get_inventory_list(page_num, dev_per_page):
    page_num = int(page_num)
    dev_per_page = int(dev_per_page)
    skips = dev_per_page * (page_num - 1)

    inventory = list(mongo_inventory.find({"delete": False}).skip(skips).limit(dev_per_page))
    # One batched groups_ui lookup for the whole page instead of one query per row.
    inventory_types = get_inventory_types_bulk(inventory)
    inventory_list = []
    for inv in inventory:
        inventory_type = inventory_types[inv["address"]]
        inventory_list.append(inventory_conversion.backend2ui(inv, inventory_type=inventory_type))
    return jsonify(inventory_list)


@inventory_blueprint.route('/inventory/count')
@login_required
def get_inventory_count():
    total_count = mongo_inventory.count_documents({"delete": False})
    return jsonify(total_count)


@inventory_blueprint.route('/inventory/add', methods=['POST'])
@login_required
@inventory_config_write
def add_inventory_record():
    inventory_obj = request.json
    inventory_type = inventory_obj["inventoryType"]
    inventory_obj = inventory_conversion.ui2backend(inventory_obj, delete=False)
    handler = HandleNewDevice(mongo_groups, mongo_inventory)
    if inventory_type == "Host":
        record_added, message = handler.add_single_host(inventory_obj["address"], str(inventory_obj["port"]),
                                                        inventory_obj, True)
    else:
        record_added, message = handler.add_group_to_inventory(inventory_obj["address"], str(inventory_obj["port"]),
                                                        inventory_obj, True)
    if record_added and message is not None:
        mark_section_dirty("inventory")
        result = jsonify({"message": message}), 200
    elif record_added:
        mark_section_dirty("inventory")
        result = jsonify("success"), 200
    else:
        result = jsonify({"message": message}), 400
    return result


@inventory_blueprint.route('/inventory/delete/<inventory_id>', methods=['POST'])
@login_required
@inventory_config_write
def delete_inventory_record(inventory_id):
    mongo_inventory.update_one({"_id": ObjectId(inventory_id)}, {"$set": {"delete": True}})
    mark_section_dirty("inventory")
    inventory_item = list(mongo_inventory.find({"_id": ObjectId(inventory_id)}))[0]
    address = inventory_item['address']
    port = f":{inventory_item['port']}" if address[0].isnumeric() else ""
    return jsonify({"message": f"{address}{port} was deleted."}), 200


@inventory_blueprint.route('/inventory/update/<inventory_id>', methods=['POST'])
@login_required
@inventory_config_write
def update_inventory_record(inventory_id):
    inventory_obj = request.json
    inventory_type = inventory_obj["inventoryType"]
    inventory_obj = inventory_conversion.ui2backend(inventory_obj, delete=False)
    current_inventory = list(mongo_inventory.find({"_id": ObjectId(inventory_id)}))[0]
    current_inventory_type = get_inventory_type(current_inventory)
    handler = HandleNewDevice(mongo_groups, mongo_inventory)

    if inventory_type != current_inventory_type:
        result = jsonify({"message": "Can't edit single host to the group or group to the single host"}), 400
    else:
        if inventory_type == "Host":
            record_edited, message = handler.edit_single_host(inventory_obj["address"], str(inventory_obj["port"]),
                                                              str(inventory_id), inventory_obj, True)
        else:
            record_edited, message = handler.edit_group_in_inventory(inventory_obj["address"], str(inventory_id), inventory_obj, True)
        if record_edited:
            mark_section_dirty("inventory")
            if message == "success" or message is None:
                result = jsonify("success"), 200
            else:
                result = jsonify({"message": message}), 200
        else:
            result = jsonify({"message": message}), 400
    return result
