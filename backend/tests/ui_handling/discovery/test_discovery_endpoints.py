from datetime import datetime
from unittest import mock
from unittest.mock import call

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

entry_id = "635916b2c8cb7a15f28af40a"

valid_payload = {
    "name": "office-lan",
    "networkAddress": "10.0.0.0/24",
    "version": "2c",
    "port": "161",
    "community": "public",
    "secret": "",
    "securityEngine": "",
    "frequency": "86400",
    "deleteAlreadyDiscovered": False,
    "deviceRules": [
        {"name": "routers", "patterns": "*Cisco IOS*", "group": "routers"},
        {"name": "linux", "patterns": "*Linux*", "group": "linux-hosts"},
    ],
}

stored_document = {
    "_id": ObjectId(entry_id),
    "name": "office-lan",
    "network_address": "10.0.0.0/24",
    "version": "2c",
    "port": 161,
    "community": "public",
    "secret": "",
    "security_engine": "",
    "frequency": 86400,
    "delete_already_discovered": False,
    "device_rules": valid_payload["deviceRules"],
}


@pytest.fixture()
def collections():
    """Mocks the collection methods used by the discovery routes."""
    with mock.patch("pymongo.collection.Collection.find", autospec=True, return_value=[]) as find, \
            mock.patch("pymongo.collection.Collection.find_one", autospec=True, return_value=None) as find_one, \
            mock.patch("pymongo.collection.Collection.insert_one", autospec=True) as insert_one, \
            mock.patch("pymongo.collection.Collection.update_one", autospec=True) as update_one, \
            mock.patch("pymongo.collection.Collection.delete_one", autospec=True) as delete_one, \
            mock.patch("pymongo.collection.Collection.create_index", autospec=True) as create_index, \
            mock.patch("pymongo.collection.Collection.count_documents", autospec=True, return_value=0) as count:
        yield mock.Mock(find=find, find_one=find_one, insert_one=insert_one, update_one=update_one,
                        delete_one=delete_one, create_index=create_index, count_documents=count)


def test_get_count(client, collections):
    collections.count_documents.return_value = 3
    assert client.get("/discovery/count").json == 3


def test_get_list_converts_documents_to_ui_format(client, collections):
    cursor = mock.MagicMock()
    cursor.sort.return_value.skip.return_value.limit.return_value = [stored_document]
    collections.find.return_value = cursor

    response = client.get("/discovery/1/10")

    assert response.json == [{
        "_id": entry_id, "name": "office-lan", "networkAddress": "10.0.0.0/24", "version": "2c", "port": "161",
        "community": "public", "secret": "", "securityEngine": "", "frequency": "86400",
        "deleteAlreadyDiscovered": False, "deviceRules": valid_payload["deviceRules"],
    }]
    cursor.sort.return_value.skip.assert_called_once_with(0)


@pytest.mark.parametrize("page, status", [
    ("0/20", 400), ("1/0", 400), ("1/101", 400), ("9223372036854775809/1", 400),
    ("-1/20", 404), ("not-a-page/20", 404),
])
def test_discovery_entries_reject_invalid_pagination_without_querying(client, collections, page, status):
    assert client.get(f"/discovery/{page}").status_code == status
    collections.find.assert_not_called()


@pytest.mark.parametrize("entry, query", [("", {}), ("retired-lan", {"key": "retired-lan"})])
def test_results_count_accepts_an_entry_filter(client, collections, entry, query):
    collections.count_documents.return_value = 3

    response = client.get("/discovery/results/count", query_string={"entry": entry})

    assert response.json == 3
    collection, count_query = collections.count_documents.call_args.args
    assert collection.name == "discovered_devices"
    assert count_query == query


def test_results_list_paginates_distinct_sightings_and_serializes_last_seen(client, collections):
    cursor = mock.MagicMock()
    document = {
        "_id": "first-sighting",
        "key": "retired-lan",
        "ip": "2001:db8::1",
        "subnet": "2001:db8::/64",
        "port": "161",
        "version": "3",
        "group": "routers",
        "secret": "snmpv3-secret-name",
        "community": "",
    }
    last_seen = datetime(2026, 11, 26, 12, 30)
    cursor.sort.return_value.skip.return_value.limit.return_value = [
        {**document, "last_seen": last_seen, "scan_id": "internal"},
        {**document, "_id": "second-sighting", "group": "lab", "last_seen": last_seen},
    ]
    collections.find.side_effect = lambda collection, *args: cursor if collection.name == "discovered_devices" else []

    response = client.get("/discovery/results/2/10", query_string={"entry": "retired-lan"})

    assert response.status_code == 200
    assert response.cache_control.no_store
    assert response.json == [
        {**document, "lastSeen": "2026-11-26T12:30:00+00:00", "configured": False, "matchedGroupActive": False},
        {**document, "_id": "second-sighting", "group": "lab", "lastSeen": "2026-11-26T12:30:00+00:00",
         "configured": False, "matchedGroupActive": False},
    ]
    collection, query, projection = collections.find.call_args.args
    assert collection.name == "discovered_devices"
    assert query == {"key": "retired-lan"}
    assert "scan_id" not in projection
    cursor.sort.assert_called_once_with([("key", 1), ("ip", 1), ("_id", 1)])
    cursor.sort.return_value.skip.assert_called_once_with(10)
    cursor.sort.return_value.skip.return_value.limit.assert_called_once_with(10)


@pytest.mark.parametrize("page", ["0/20", "1/0", "1/101"])
def test_results_list_rejects_invalid_pagination(client, collections, page):
    assert client.get(f"/discovery/results/{page}").status_code == 400
    collections.find.assert_not_called()


def test_results_entry_options_include_historical_entry_names(client, collections):
    with mock.patch("pymongo.collection.Collection.distinct", autospec=True, return_value=["retired-lan", "active-lan"]) as distinct:
        response = client.get("/discovery/results/entries")

    assert response.json == ["active-lan", "retired-lan"]
    collection, field = distinct.call_args.args
    assert collection.name == "discovered_devices"
    assert field == "key"
    collections.find.assert_not_called()


def test_add_entry_success_marks_discovery_dirty(client, collections, mark_dirty):
    response = client.post("/discovery/add", json=valid_payload)

    assert response.status_code == 200
    assert response.json == "success" or "do not currently exist" in response.json["message"]
    inserted = collections.insert_one.call_args.args[1]
    assert inserted["name"] == "office-lan"
    assert inserted["port"] == 161 and inserted["frequency"] == 86400
    # rule order is preserved
    assert [rule["name"] for rule in inserted["device_rules"]] == ["routers", "linux"]
    mark_dirty.assert_called_once_with("discovery")
    collections.create_index.assert_called_once()


def test_add_entry_warns_about_missing_groups_but_saves(client, collections):
    response = client.post("/discovery/add", json=valid_payload)

    assert response.status_code == 200
    assert "linux-hosts" in response.json["message"] and "routers" in response.json["message"]
    assert collections.insert_one.called


def test_add_entry_no_warning_when_groups_exist(client, collections):
    collections.find.return_value = [{"_id": ObjectId(entry_id), "routers": [], "linux-hosts": []}]

    response = client.post("/discovery/add", json=valid_payload)

    assert response.json == "success"


@pytest.mark.parametrize("changes, message", [
    ({"name": ""}, "Name is required"),
    ({"name": "1lan"}, "cannot start with a digit"),
    ({"name": "my lan"}, "cannot start with a digit or contain spaces"),
    ({"name": "my;lan"}, "cannot start with a digit or contain spaces or semicolons"),
    ({"networkAddress": "10.0.0.0"}, "valid IPv4 or IPv6 CIDR"),
    ({"networkAddress": "300.0.0.0/24"}, "valid IPv4 or IPv6 CIDR"),
    ({"version": "4"}, "SNMP version"),
    ({"port": "0"}, "between 1 and 65535"),
    ({"port": "65536"}, "between 1 and 65535"),
    ({"port": "abc"}, "must be integers"),
    ({"frequency": "21599"}, "at least 21600"),
    ({"version": "3", "secret": ""}, "secret is required"),
    ({"community": ""}, "community string is required"),
    ({"community": "bad,community"}, "Community contains unsupported"),
    ({"securityEngine": "xyz"}, "10 to 64 hexadecimal"),
    ({"deviceRules": [{"name": "r", "patterns": "", "group": "g"}]}, "requires a name, pattern, and group"),
])
def test_add_entry_validation(client, collections, mark_dirty, changes, message):
    response = client.post("/discovery/add", json={**valid_payload, **changes})

    assert response.status_code == 400
    assert message in response.json["message"]
    assert not collections.insert_one.called
    assert not mark_dirty.called


@pytest.mark.parametrize("path", ["/discovery/add", f"/discovery/update/{entry_id}"])
@pytest.mark.parametrize("changes, message", [
    ({"port": 161.5}, "must be integers"),
    ({"port": 161.0}, "must be integers"),
    ({"port": True}, "must be integers"),
    ({"port": "+161"}, "must be integers"),
    ({"port": "1e3"}, "must be integers"),
    ({"port": "161.0"}, "must be integers"),
    ({"port": "0xA1"}, "must be integers"),
    ({"port": "1_61"}, "must be integers"),
    ({"port": 0}, "between 1 and 65535"),
    ({"port": 65536}, "between 1 and 65535"),
    ({"frequency": 21600.5}, "must be integers"),
    ({"frequency": 2**63}, "exceeds the supported range"),
    ({"name": None}, "Name is required"),
    ({"version": "3", "secret": None}, "secret is required"),
    ({"version": "3", "secret": "bad secret"}, "Secret contains unsupported"),
    ({"community": None}, "community string is required"),
    ({"version": "1", "community": " \t "}, "community string is required"),
    ({"community": " \t "}, "community string is required"),
    ({"community": "monitoring\ncommunity"}, "Community contains unsupported"),
    ({"version": "3", "secret": "valid-secret", "community": " \t "}, "Community contains unsupported"),
    ({"deviceRules": {}}, "must be a list"),
    ({"deviceRules": [None]}, "requires a name, pattern, and group"),
    ({"deviceRules": [{"name": "r", "patterns": "*", "group": 1}]}, "requires a name, pattern, and group"),
    ({"deleteAlreadyDiscovered": []}, "must be true or false"),
])
def test_mutations_reject_invalid_value_types(client, collections, mark_dirty, path, changes, message):
    response = client.post(path, json={**valid_payload, **changes})

    assert response.status_code == 400
    assert message in response.json["message"]
    collections.insert_one.assert_not_called()
    collections.update_one.assert_not_called()
    mark_dirty.assert_not_called()


@pytest.mark.parametrize("path", ["/discovery/add", f"/discovery/update/{entry_id}"])
def test_mutations_require_a_json_object(client, collections, path):
    response = client.post(path, data="null", content_type="application/json")

    assert response.status_code == 400
    assert response.json["message"] == "Discovery entry must be a JSON object."
    collections.insert_one.assert_not_called()
    collections.update_one.assert_not_called()


def test_add_entry_normalizes_optional_fields_and_integer_input(client, collections):
    response = client.post("/discovery/add", json={
        **valid_payload, "port": 161, "frequency": "21600", "securityEngine": None,
        "deleteAlreadyDiscovered": "no", "deviceRules": None,
    })

    assert response.status_code == 200
    inserted = collections.insert_one.call_args.args[1]
    assert inserted["port"] == 161 and inserted["frequency"] == 21600
    assert inserted["security_engine"] == ""
    assert inserted["delete_already_discovered"] is False
    assert inserted["device_rules"] is None
    collections.find.assert_not_called()


@pytest.mark.parametrize("editing", [False, True], ids=["add", "edit"])
@pytest.mark.parametrize("version", ["1", "2c"])
def test_mutations_preserve_community_whitespace(client, collections, mark_dirty, editing, version):
    community = " \tmonitoring community  "
    payload = {**valid_payload, "version": version, "community": community}
    if editing:
        collections.find_one.side_effect = [None, stored_document]
        collections.update_one.return_value.matched_count = 1
        response = client.post(f"/discovery/update/{entry_id}", json=payload)
        record = collections.update_one.call_args.args[2]["$set"]
    else:
        response = client.post("/discovery/add", json=payload)
        record = collections.insert_one.call_args.args[1]

    assert response.status_code == 200
    assert record["community"] == community
    mark_dirty.assert_called_once_with("discovery")


@pytest.mark.parametrize("editing", [False, True], ids=["add", "edit"])
@pytest.mark.parametrize(("port_field", "expected"), [
    ({}, 161),
    ({"port": None}, 161),
    ({"port": ""}, 161),
    ({"port": "  "}, 161),
    ({"port": " 1 "}, 1),
    ({"port": "65535"}, 65535),
    ({"port": 65535}, 65535),
])
def test_mutations_store_default_or_explicit_port(client, collections, mark_dirty, editing, port_field, expected):
    payload = {key: value for key, value in valid_payload.items() if key != "port"}
    payload.update(port_field)
    if editing:
        collections.find_one.side_effect = [None, stored_document]
        collections.update_one.return_value.matched_count = 1
        response = client.post(f"/discovery/update/{entry_id}", json=payload)
        record = collections.update_one.call_args.args[2]["$set"]
    else:
        response = client.post("/discovery/add", json=payload)
        record = collections.insert_one.call_args.args[1]

    assert response.status_code == 200
    assert record["port"] == expected
    mark_dirty.assert_called_once_with("discovery")


def test_add_entry_rejects_duplicate_name(client, collections):
    collections.find_one.return_value = stored_document

    response = client.post("/discovery/add", json=valid_payload)

    assert response.status_code == 400
    assert response.json["field"] == "name"
    assert "already exists" in response.json["message"]
    collections.insert_one.assert_not_called()


def test_add_entry_duplicate_key_race_returns_400(client, collections, mark_dirty):
    collections.insert_one.side_effect = DuplicateKeyError("duplicate")

    response = client.post("/discovery/add", json=valid_payload)

    assert response.status_code == 400
    assert response.json["field"] == "name"
    assert "already exists" in response.json["message"]
    assert not mark_dirty.called


def test_update_entry_preserves_mixed_case_security_engine(client, collections, mark_dirty):
    security_engine = "80000009030005300A0b0C"
    collections.find_one.side_effect = [None, stored_document]  # duplicate check, existing entry

    response = client.post(f"/discovery/update/{entry_id}", json={
        **valid_payload, "port": "1161", "version": "3", "community": "", "secret": "test-secret",
        "securityEngine": security_engine,
    })

    assert response.status_code == 200
    update_call = collections.update_one.call_args
    assert update_call.args[1] == {"_id": ObjectId(entry_id)}
    assert update_call.args[2]["$set"]["port"] == 1161
    assert update_call.args[2]["$set"]["security_engine"] == security_engine
    mark_dirty.assert_called_once_with("discovery")


def test_update_entry_cannot_rename(client, collections):
    collections.find_one.side_effect = [None, {**stored_document, "name": "other-name"}]

    response = client.post(f"/discovery/update/{entry_id}", json=valid_payload)

    assert response.status_code == 400
    assert "cannot be changed" in response.json["message"]
    assert not collections.update_one.called


def test_update_entry_not_found(client, collections):
    collections.find_one.side_effect = [None, None]

    response = client.post(f"/discovery/update/{entry_id}", json=valid_payload)

    assert response.status_code == 404


def test_update_with_invalid_id_returns_404(client, collections):
    response = client.post("/discovery/update/not-an-object-id", json=valid_payload)

    assert response.status_code == 404


def test_delete_entry(client, collections, mark_dirty):
    collections.delete_one.return_value.deleted_count = 1

    response = client.post(f"/discovery/delete/{entry_id}")

    assert response.status_code == 200
    assert collections.delete_one.call_args.args[1] == {"_id": ObjectId(entry_id)}
    mark_dirty.assert_called_once_with("discovery")


def test_delete_entry_not_found(client, collections, mark_dirty):
    collections.delete_one.return_value.deleted_count = 0

    response = client.post(f"/discovery/delete/{entry_id}")

    assert response.status_code == 404
    assert not mark_dirty.called


def test_delete_with_invalid_id_returns_404(client, collections):
    assert client.post("/discovery/delete/xyz").status_code == 404


def test_group_names_endpoint(client, collections):
    collections.find.return_value = [
        {"_id": ObjectId(entry_id), "routers": [{"address": "1.1.1.1"}]},
        {"_id": ObjectId(entry_id), "linux-hosts": []},
        {"_id": ObjectId(entry_id), "routers": []},
    ]

    assert client.get("/groups/names").json == ["linux-hosts", "routers"]


@pytest.mark.parametrize("available", [True, False])
def test_discovery_status_reflects_job_availability(client, available):
    with mock.patch("SC4SNMP_UI_backend.discovery.routes.job_available", return_value=available) as m_available:
        response = client.get("/discovery/status")

    assert response.json["enabled"] is available
    m_available.assert_called_once_with("discovery")


def test_unique_index_is_ensured_on_every_add(client, collections):
    """The connector drops discovery_ui (and its indexes) when UI mode is turned off, so it must not be cached."""
    client.post("/discovery/add", json=valid_payload)
    client.post("/discovery/add", json={**valid_payload, "name": "second"})

    assert collections.create_index.call_count == 2
    assert collections.create_index.call_args.args[1:] == ("name",)
    assert collections.create_index.call_args.kwargs == {"unique": True}
