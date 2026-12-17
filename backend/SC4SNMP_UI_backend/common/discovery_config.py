from contextlib import contextmanager
from uuid import uuid4

from celery import current_app as current_celery_app
from redis.exceptions import LockError

from SC4SNMP_UI_backend import mongo_client


class DiscoveryConfigBusy(Exception):
    pass


@contextmanager
def configuration_lock(key, busy_error):
    """Serialize UI configuration writes across backend processes."""
    with current_celery_app.connection_for_write() as connection:
        with connection.channel() as channel:
            try:
                with channel.client.lock(key, timeout=300, blocking_timeout=15):
                    yield
            except LockError as error:
                raise busy_error from error


def discovery_config_lock():
    return configuration_lock(
        "sc4snmp:ui:discovery-config",
        DiscoveryConfigBusy("Discovery configuration is busy. Try again shortly."),
    )


def discovery_generation(database=None):
    database = mongo_client.sc4snmp if database is None else database
    modes = database.used_ui_discovery
    mode = modes.find_one({"used_ui_discovery": True, "reset_pending": {"$ne": True}})
    if not mode:
        raise DiscoveryConfigBusy("Discovery configuration is initializing. Try again shortly.")
    generation = mode.get("generation")
    if generation is None:
        # Existing Mongo-mode installations have the flag but no generation.
        modes.update_one(
            {"_id": mode["_id"], "used_ui_discovery": True, "generation": None},
            {"$set": {"generation": uuid4().hex}},
        )
        mode = modes.find_one({"_id": mode["_id"], "used_ui_discovery": True})
        generation = (mode or {}).get("generation")
    if not generation:
        raise DiscoveryConfigBusy("Discovery configuration is initializing. Try again shortly.")
    return generation


def store_discovery_snapshot(entries, generation, revision, database=None):
    database = mongo_client.sc4snmp if database is None else database
    snapshots = database.discovery_config_snapshots
    snapshot_id = uuid4().hex
    snapshots.create_index([("snapshot_id", 1), ("kind", 1)])
    if entries:
        snapshots.insert_many([
            {"snapshot_id": snapshot_id, "kind": "entry", "entry": entry}
            for entry in entries
        ])
    snapshots.insert_one({
        "_id": snapshot_id, "kind": "manifest", "generation": generation,
        "revision": revision, "entry_count": len(entries),
    })
    return snapshot_id


def publish_discovery_snapshot(snapshot_id, generation, revision, database=None):
    database = mongo_client.sc4snmp if database is None else database
    result = database.used_ui_discovery.update_one(
        {"used_ui_discovery": True, "generation": generation},
        {"$set": {"pending_snapshot_id": snapshot_id, "pending_revision": revision}},
    )
    if result.matched_count != 1:
        raise DiscoveryConfigBusy("Discovery configuration changed during Apply. Try again.")


def pending_discovery_snapshot(database):
    mode = database.used_ui_discovery.find_one(
        {"used_ui_discovery": True, "reset_pending": {"$ne": True}},
        {"pending_snapshot_id": 1},
    )
    return (mode or {}).get("pending_snapshot_id")


def consume_discovery_snapshot(snapshot_id, database):
    database.used_ui_discovery.update_one(
        {"used_ui_discovery": True, "pending_snapshot_id": snapshot_id},
        {"$unset": {"pending_snapshot_id": "", "pending_revision": ""}},
    )
