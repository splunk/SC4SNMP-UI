import os
import shutil
from unittest import mock
from unittest.mock import call

import pytest
from bson import ObjectId

from SC4SNMP_UI_backend.apply_changes import handling_chain
from SC4SNMP_UI_backend.apply_changes.handling_chain import TMP_FILE_PREFIX
from SC4SNMP_UI_backend.common.inventory_config import InventoryConfigBusy

REFERENCE_FILES_DIRECTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "../../yamls_for_tests/reference_files")

# Documents expected to be parsed out of the reference section files (mirrors
# tests/ui_handling/post_endpoints/test_post_apply_changes.py's fixtures, minus "_id"
# since the inverse conversions never produce one).
groups_collection_no_id = [
    {
        "group1": [
            {"address": "52.14.243.157", "port": 1163},
            {"address": "20.14.10.0", "port": 161},
        ],
    },
    {
        "group2": [
            {"address": "0.10.20.30"},
            {"address": "52.14.243.157", "port": 1165, "version": "3", "secret": "mysecret", "security_engine": "aabbccdd1234"},
        ]
    }
]

profiles_collection_no_id = [
    {"single_metric": {"frequency": 60, "varBinds": [['IF-MIB', 'ifMtu', '1']]}},
    {"small_walk": {"condition": {"type": "walk"}, "varBinds": [['IP-MIB'], ['IF-MIB']]}},
    {"gt_profile": {"frequency": 10, "conditions": [{"field": "IF-MIB.ifIndex", "operation": "gt", "value": 1}],
                    "varBinds": [['IF-MIB', 'ifOutDiscards']]}},
    {"lt_profile": {"frequency": 10, "conditions": [{"field": "IF-MIB.ifIndex", "operation": "lt", "value": 2}],
                    "varBinds": [['IF-MIB', 'ifOutDiscards']]}},
    {"in_profile": {"frequency": 10,
                    "conditions": [{"field": "IF-MIB.ifDescr", "operation": "in", "value": ["eth0", "test value"]}],
                    "varBinds": [['IF-MIB', 'ifOutDiscards']]}},
    {"multiple_conditions": {
        "frequency": 10,
        "conditions": [
            {"field": "IF-MIB.ifIndex", "operation": "gt", "value": 1},
            {"field": "IF-MIB.ifDescr", "operation": "in", "value": ["eth0", "test value"]}
        ],
        "varBinds": [['IF-MIB', 'ifOutDiscards'], ['IF-MIB', 'ifOutErrors'], ['IF-MIB', 'ifOutOctets']]
    }},
]

inventory_collection_no_id = [
    {
        "address": "1.1.1.1", "port": 161, "version": "2c", "community": "public", "secret": "",
        "security_engine": "", "walk_interval": 1800, "profiles": "small_walk;in_profile",
        "smart_profiles": True, "max_oid_to_process": None, "delete": False
    },
    {
        "address": "group1", "port": 1161, "version": "2c", "community": "public", "secret": "",
        "security_engine": "", "walk_interval": 1800, "profiles": "single_metric;multiple_conditions",
        "smart_profiles": False, "max_oid_to_process": None, "delete": False
    }
]

@pytest.fixture(autouse=True)
def restore_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(handling_chain, "VALUES_DIRECTORY", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def restore_does_not_apply(client):
    with mock.patch("SC4SNMP_UI_backend.apply_changes.routes.ApplyChanges") as apply:
        yield
    apply.assert_not_called()


def _write_section_files(directory):
    for file_name in ("scheduler_groups.yaml", "scheduler_profiles.yaml", "poller_inventory.yaml"):
        shutil.copy(
            os.path.join(REFERENCE_FILES_DIRECTORY, file_name),
            directory / f"{TMP_FILE_PREFIX}{file_name}",
        )


@pytest.mark.parametrize("mongo_mode", ["standalone", "replication"])
def test_load_config_restores_polling_drafts_from_section_files(
        client, restore_directory, monkeypatch, mark_dirty, job_state, mongo_mode):
    monkeypatch.setenv("MONGODB_MODE", mongo_mode)
    # A dirty Discovery section must not cause Restore to publish a snapshot.
    job_state.job_available.return_value = True
    job_state.dirty_sections.return_value = ["discovery"]
    _write_section_files(restore_directory)
    values = restore_directory / "values.yaml"
    values.write_text("poller: {}\n")
    monkeypatch.setattr(handling_chain, "VALUES_FILE", values.name)
    original_files = {path.name: path.read_bytes() for path in restore_directory.glob("*.yaml")}

    with mock.patch("pymongo.MongoClient.start_session") as start_session, \
            mock.patch("pymongo.collection.Collection.find", return_value=[]) as find, \
            mock.patch("pymongo.collection.Collection.delete_many") as delete_many, \
            mock.patch("pymongo.collection.Collection.insert_many") as insert_many, \
            mock.patch("pymongo.collection.Collection.update_one") as update_one:
        response = client.post("/load-config")

    session = start_session.return_value.__enter__.return_value if mongo_mode == "replication" else None
    if session is None:
        start_session.assert_not_called()
    else:
        session.start_transaction.assert_called_once_with()
    find.assert_called_once_with({"delete": False}, session=session)
    delete_many.assert_has_calls([call({}, session=session), call({}, session=session)])
    insert_many.assert_has_calls([
        call(groups_collection_no_id, session=session),
        call(profiles_collection_no_id, session=session),
    ])
    update_one.assert_has_calls([
        call({"address": doc["address"], "port": doc["port"]}, {"$set": doc}, upsert=True, session=session)
        for doc in inventory_collection_no_id
    ])
    mark_dirty.assert_called_once_with("inventory")
    job_state.dirty_sections.assert_not_called()
    job_state.publish_discovery_snapshot.assert_not_called()
    assert response.status_code == 200
    assert response.json == {
        "message": "Configuration drafts were restored from section files. "
                   "Select Apply changes on Profiles, Groups, or Inventory "
                   "to activate the restored polling configuration."
    }
    assert {path.name: path.read_bytes() for path in restore_directory.glob("*.yaml")} == original_files


def test_load_config_marks_missing_hosts_for_removal_on_next_apply(client, restore_directory, mark_dirty):
    _write_section_files(restore_directory)
    orphan_id = ObjectId("635916b2c8cb7a15f28af40b")
    orphan_record = {"_id": orphan_id, "address": "orphan_host", "port": 9999, "delete": False}

    with mock.patch("pymongo.collection.Collection.find", return_value=[orphan_record]), \
            mock.patch("pymongo.collection.Collection.delete_many"), \
            mock.patch("pymongo.collection.Collection.insert_many"), \
            mock.patch("pymongo.collection.Collection.update_one") as update_one:
        response = client.post("/load-config")

    assert response.status_code == 200
    update_one.assert_any_call({"_id": orphan_id}, {"$set": {"delete": True}}, session=None)
    mark_dirty.assert_called_once_with("inventory")


def test_restore_normalizes_new_ipv6_hosts_and_keeps_existing_scheduler_keys(client, restore_directory):
    existing_address = "2001:0db8:0:0:0:0:0:42"
    deletion_address = "2001:0db8:0:0:0:0:0:44"
    existing = {"_id": ObjectId(), "address": existing_address, "port": 161, "delete": False}
    (restore_directory / f"{TMP_FILE_PREFIX}poller_inventory.yaml").write_text(
        "inventory: |-\n"
        "  address,port,version,community,secret,security_engine,walk_interval,profiles,smart_profiles,delete\n"
        "  2001:db8::42,161,3,,test-secret,,3600,small_walk,false,false\n"
        "  2001:0db8:0:0:0:0:0:43,161,3,,test-secret,,3600,small_walk,false,false\n"
        "  2001:db8::43,161,3,,test-secret,,3600,small_walk,false,false\n"
        f"  {deletion_address},161,3,,test-secret,,3600,small_walk,false,true\n"
    )

    with mock.patch("pymongo.collection.Collection.find", return_value=[existing]), \
            mock.patch("pymongo.collection.Collection.update_one") as update:
        response = client.post("/load-config")

    assert response.status_code == 200
    assert [item.args[0] for item in update.call_args_list] == [
        {"address": existing_address, "port": 161},
        {"address": "2001:db8::43", "port": 161},
        {"address": deletion_address, "port": 161},
    ]
    assert [item.args[1]["$set"]["delete"] for item in update.call_args_list] == [False, False, True]


def test_restore_rejects_conflicting_ipv6_aliases_before_writing(client, restore_directory):
    (restore_directory / f"{TMP_FILE_PREFIX}poller_inventory.yaml").write_text(
        "inventory: |-\n"
        "  address,port,version,community,secret,security_engine,walk_interval,profiles,smart_profiles,delete\n"
        "  2001:db8::42,161,3,,test-secret,,3600,small_walk,false,false\n"
        "  2001:0db8:0:0:0:0:0:42,161,3,,test-secret,,7200,small_walk,false,false\n"
    )

    with mock.patch("SC4SNMP_UI_backend.apply_changes.routes.run_write") as write:
        response = client.post("/load-config")

    assert response.status_code == 400
    assert "conflicting active rows for 2001:db8::42 on port 161" in response.json["message"]
    write.assert_not_called()


def test_load_config_returns_400_when_no_section_files_present(client):
    response = client.post("/load-config")

    assert response.status_code == 400
    assert response.json == {"message": "No section files found in the values directory to restore from."}


def test_load_config_restores_discovery_draft_only(client, restore_directory, mark_dirty, job_state):
    (restore_directory / f"{TMP_FILE_PREFIX}discovery_autodiscovery.yaml").write_text(
        "office-lan:\n  network_address: 10.0.0.0/24\n  port: null\n  version: '2c'\n  community: public\n"
        "  device_rules:\n  - name: b\n    patterns: '*b*'\n    group: g2\n"
        "  - name: a\n    patterns: '*a*'\n    group: g1\n"
    )
    job_state.dirty_sections.return_value = ["inventory"]
    with mock.patch("pymongo.collection.Collection.delete_many", autospec=True) as delete_many, \
            mock.patch("pymongo.collection.Collection.insert_many") as insert_many:
        response = client.post("/load-config")

    assert response.status_code == 200
    assert delete_many.call_count == 1
    assert delete_many.call_args.args[0].name == "discovery_ui"
    inserted = insert_many.call_args.args[0]
    assert inserted[0]["name"] == "office-lan" and inserted[0]["port"] == 161
    assert [rule["name"] for rule in inserted[0]["device_rules"]] == ["b", "a"]
    mark_dirty.assert_called_once_with("discovery")
    job_state.dirty_sections.assert_not_called()
    job_state.publish_discovery_snapshot.assert_not_called()
    assert response.json == {
        "message": "Configuration drafts were restored from section files. "
                   "Select Apply changes on Discovery to activate the restored Discovery entries."
    }


def test_load_config_restores_both_domains_and_accepts_empty_discovery(client, restore_directory, mark_dirty):
    (restore_directory / f"{TMP_FILE_PREFIX}discovery_autodiscovery.yaml").write_text("{}")
    (restore_directory / f"{TMP_FILE_PREFIX}scheduler_groups.yaml").write_text("{}")

    with mock.patch("pymongo.collection.Collection.delete_many", autospec=True) as delete_many, \
            mock.patch("pymongo.collection.Collection.insert_many") as insert_many:
        response = client.post("/load-config")

    assert response.status_code == 200
    assert {call.args[0].name for call in delete_many.call_args_list} == {"groups_ui", "discovery_ui"}
    insert_many.assert_not_called()
    assert mark_dirty.call_args_list == [call("inventory"), call("discovery")]
    assert "on Profiles, Groups, or Inventory" in response.json["message"]
    assert "on Discovery" in response.json["message"]


def test_restore_reports_busy_inventory_before_writing_drafts(client, restore_directory, mark_dirty):
    (restore_directory / f"{TMP_FILE_PREFIX}scheduler_groups.yaml").write_text("{}")

    with mock.patch(
            "SC4SNMP_UI_backend.apply_changes.routes.inventory_config_lock",
            side_effect=InventoryConfigBusy("Inventory configuration is busy."),
    ), mock.patch("SC4SNMP_UI_backend.apply_changes.routes.run_write") as write:
        response = client.post("/load-config")

    assert response.status_code == 409
    assert response.json == {"message": "Inventory configuration is busy."}
    write.assert_not_called()
    mark_dirty.assert_not_called()


@pytest.mark.parametrize("invalid_yaml", ["- invalid", "broken: {}", "yes: {}\nyes: {}", "null"])
def test_invalid_discovery_backup_does_not_restore_other_sections(
        client, restore_directory, mark_dirty, invalid_yaml):
    (restore_directory / f"{TMP_FILE_PREFIX}discovery_autodiscovery.yaml").write_text(invalid_yaml)
    (restore_directory / f"{TMP_FILE_PREFIX}scheduler_groups.yaml").write_text("{}")

    with mock.patch("SC4SNMP_UI_backend.apply_changes.routes.run_write") as write:
        response = client.post("/load-config")

    assert response.status_code == 400
    assert response.json["message"].startswith("Unable to restore Discovery:")
    write.assert_not_called()
    mark_dirty.assert_not_called()


@pytest.mark.parametrize(("label", "suffix", "content"), [
    ("Groups", "scheduler_groups", "routers: invalid"),
    ("Profiles", "scheduler_profiles", "system: {}"),
    ("Inventory", "poller_inventory", "inventroy: ''"),
    ("Inventory", "poller_inventory", "inventory: 'wrong header'"),
])
def test_invalid_polling_backup_leaves_all_drafts_intact(
        client, restore_directory, mark_dirty, label, suffix, content):
    (restore_directory / f"{TMP_FILE_PREFIX}{suffix}.yaml").write_text(content)
    (restore_directory / f"{TMP_FILE_PREFIX}discovery_autodiscovery.yaml").write_text("{}")

    with mock.patch("SC4SNMP_UI_backend.apply_changes.routes.run_write") as write:
        response = client.post("/load-config")

    assert response.status_code == 400
    assert response.json["message"].startswith(f"Unable to restore {label}:")
    write.assert_not_called()
    mark_dirty.assert_not_called()
