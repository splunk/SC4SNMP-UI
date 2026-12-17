from unittest import mock

import pytest
from bson import ObjectId


GROUP_ID = ObjectId("635916b2c8cb7a15f28af40a")


def sighting(result_id, address, port=161, **settings):
    return {
        "_id": result_id, "ip": address, "port": str(port), "version": "2c",
        "group": "default_group", "community": "public", "secret": "",
        "key": "lab", "subnet": "192.0.2.0/24", **settings,
    }


def target(result_id, destination="host"):
    return {"resultId": result_id, "destination": destination}


def request_body(targets, **polling):
    return {
        "targets": targets,
        "polling": {
            "walkInterval": 1800, "maxOidToProcess": "", "profiles": [], "smartProfiles": False,
            **polling,
        },
    }


@pytest.fixture()
def store():
    """Mock Mongo queries and model writes so a retry sees the same draft state."""
    results = []
    inventory = [{"address": "_routers", "port": 1161, "delete": False}]
    group = {"_id": GROUP_ID, "_routers": [{"address": "2001:0db8:0:0:0:0:0:1"}]}

    def find(collection, query=None, projection=None, **kwargs):
        query = query or {}
        if collection.name == "discovered_devices":
            data = [row.copy() for row in results if row.get("key") == query.get("key", row.get("key"))]
            if "_id" in query:
                return [row for row in data if row["_id"] in query["_id"]["$in"]]
            cursor = mock.MagicMock()
            cursor.__iter__.return_value = iter(data)
            cursor.sort.return_value = cursor
            return cursor
        if collection.name == "inventory_ui":
            address_filter = query.get("address")
            return [
                row.copy() for row in inventory
                if row["delete"] == query.get("delete", row["delete"])
                and row["port"] == query.get("port", row["port"])
                and (
                    address_filter is None or address_filter == row["address"]
                    or isinstance(address_filter, dict) and row["address"] == "_routers"
                )
            ]
        if collection.name == "groups_ui":
            if query.get("_id") == GROUP_ID or "$or" in query or "_routers" in query:
                return [{**({} if projection == {"_id": 0} else {"_id": GROUP_ID}),
                         "_routers": list(group["_routers"])}]
            return []
        raise AssertionError(collection.name)

    def insert_one(collection, row, **kwargs):
        assert collection.name == "inventory_ui"
        inventory.append(row)

    def update_one(collection, query, updates, **kwargs):
        assert collection.name == "groups_ui"
        assert query == {"_id": GROUP_ID}
        group.update(updates["$set"])
        return mock.Mock(matched_count=1)

    with mock.patch("pymongo.collection.Collection.find", autospec=True, side_effect=find) as reads, \
            mock.patch("pymongo.collection.Collection.insert_one", autospec=True, side_effect=insert_one), \
            mock.patch("pymongo.collection.Collection.update_one", autospec=True, side_effect=update_one):
        yield mock.Mock(results=results, inventory=inventory, group=group, reads=reads)


def test_import_stages_hosts_and_active_group_members_and_retry_skips_them(client, store, mark_dirty):
    store.results.extend([
        sighting("host", "fe80:0:0:0:0:0:0:2", 65535, community=" public\tread "),
        sighting("member", "192.0.2.3", 1162, version="3", secret="read-only", group="_routers"),
    ])
    payload = request_body([target("host"), target("member", "matchedGroup")], maxOidToProcess=100)

    response = client.post("/discovery/results/add-to-inventory", json=payload)

    assert response.status_code == 200
    assert response.json["added"] == 2
    assert [row["status"] for row in response.json["results"]] == ["added", "added"]
    assert store.inventory[-1] == {
        "address": "fe80::2", "port": 65535, "version": "2c", "community": " public\tread ",
        "secret": "", "security_engine": "", "walk_interval": 1800, "profiles": "",
        "smart_profiles": False, "max_oid_to_process": 100, "delete": False,
    }
    assert store.group["_routers"][-1] == {
        "address": "192.0.2.3", "port": 1162, "version": "3", "secret": "read-only", "security_engine": "",
    }
    mark_dirty.assert_called_once_with("inventory")

    retry = client.post("/discovery/results/add-to-inventory", json=payload)

    assert retry.json["skipped"] == 2
    assert len(store.inventory) == 2 and len(store.group["_routers"]) == 2
    mark_dirty.assert_called_once_with("inventory")


def test_import_rejects_whitespace_only_community(client, store, mark_dirty):
    store.results.append(sighting("host", "192.0.2.3", community=" \t "))

    response = client.post("/discovery/results/add-to-inventory", json=request_body([target("host")]))

    assert response.status_code == 200
    assert response.json["failed"] == 1
    assert response.json["results"][0]["status"] == "failed"
    mark_dirty.assert_not_called()


def test_import_reports_conflicts_disappeared_results_and_inactive_group(client, store, mark_dirty):
    store.results.extend([
        sighting("configured", "2001:db8::1", 1161),
        sighting("conflict-a", "192.0.2.1"),
        sighting("conflict-b", "192.0.2.1", community="another"),
        sighting("inactive", "192.0.2.2", group="inactive"),
        sighting("host", "192.0.2.4"),
        sighting("duplicate", "192.0.2.4"),
    ])
    targets = [
        target("configured"), target("conflict-a"), target("conflict-b"), target("inactive", "matchedGroup"),
        target("gone"), target("host"), target("duplicate"),
    ]

    response = client.post("/discovery/results/add-to-inventory", json=request_body(targets))

    assert response.status_code == 200
    assert (response.json["added"], response.json["skipped"], response.json["failed"]) == (1, 2, 4)
    results = response.json["results"]
    assert [row["resultId"] for row in results] == [row["resultId"] for row in targets]
    assert "Choose one" in results[1]["message"]
    assert "no longer active" in results[3]["message"]
    assert "no longer available" in results[4]["message"]
    assert store.inventory[-1]["address"] == "192.0.2.4"
    mark_dirty.assert_called_once_with("inventory")


def test_hide_configured_filters_before_pagination_and_flags_active_groups(client, store):
    store.results.extend([
        sighting("configured", "2001:db8::1", 1161),
        sighting("free", "fe80::2", group="_routers"),
        sighting("free-other-port", "2001:db8::1", 161, group="_routers"),
    ])
    query = {"hideConfigured": "true", "entry": "lab"}

    assert client.get("/discovery/results/count", query_string=query).json == 2
    page = client.get("/discovery/results/2/1", query_string=query)

    assert page.status_code == 200
    assert [row["_id"] for row in page.json] == ["free-other-port"]
    assert page.json[0]["configured"] is False
    assert page.json[0]["matchedGroupActive"] is True


@pytest.mark.parametrize("payload", [
    request_body([]),
    request_body([target("id", "group")]),
    request_body([target("id")], walkInterval=True),
])
def test_import_rejects_invalid_requests_before_querying(client, store, mark_dirty, payload):
    response = client.post("/discovery/results/add-to-inventory", json=payload)
    assert response.status_code == 400
    store.reads.assert_not_called()
    mark_dirty.assert_not_called()
