from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest
from ruamel.yaml import YAML

from SC4SNMP_UI_backend.apply_changes import handling_chain
from SC4SNMP_UI_backend.apply_changes.config_to_yaml_utils import DiscoveryTempHandling
from SC4SNMP_UI_backend.common.yaml_files import dump_yaml_atomically


def test_concurrent_section_exports_preserve_both_updates(tmp_path, monkeypatch):
    values_path = tmp_path / "values.yaml"
    values_path.write_text("poller: {inventory: old}\ndiscovery: {autodiscovery: old}\n")
    monkeypatch.setattr(handling_chain, "VALUES_DIRECTORY", str(tmp_path))
    monkeypatch.setattr(handling_chain, "VALUES_FILE", values_path.name)
    monkeypatch.setattr(handling_chain, "KEEP_TEMP_FILES", "true")
    first_inside_save = Event()
    second_started = Event()
    second_inside_save = Event()
    finish_first = Event()

    def inventory_conversion(_):
        first_inside_save.set()
        assert finish_first.wait(3)
        return {"inventory": "new"}

    def discovery_conversion(_):
        second_inside_save.set()
        return {"discovery": "new"}

    def save(section, convert):
        handler = handling_chain.SaveConfigToFileHandler()
        collection = Mock()
        collection.find.return_value = []
        handler.handle({
            "yaml_sections": {
                section: (collection, lambda: Mock(convert=convert), DiscoveryTempHandling),
            },
        })

    def save_discovery():
        second_started.set()
        save("discovery.autodiscovery", discovery_conversion)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(save, "poller.inventory", inventory_conversion)
        assert first_inside_save.wait(3)
        second = pool.submit(save_discovery)
        try:
            assert second_started.wait(3)
            assert not second_inside_save.wait(0.1)
        finally:
            finish_first.set()
        first.result(timeout=3)
        second.result(timeout=3)

    assert YAML(typ="safe").load(values_path.read_text()) == {
        "poller": {"inventory": {"inventory": "new"}},
        "discovery": {"autodiscovery": {"discovery": "new"}},
    }


def test_failed_dump_preserves_existing_yaml(tmp_path):
    values_path = tmp_path / "values.yaml"
    values_path.write_text("existing: true\n")

    def fail_dump(_, stream):
        stream.write("truncated:")
        raise OSError("interrupted export")

    with pytest.raises(OSError, match="interrupted export"):
        dump_yaml_atomically(Mock(dump=fail_dump), values_path, {})

    assert values_path.read_text() == "existing: true\n"
    assert list(tmp_path.iterdir()) == [values_path]


def test_atomic_dump_preserves_symlink_and_existing_mode(tmp_path):
    target = tmp_path / "target.yaml"
    target.write_text("old: true\n")
    target.chmod(0o640)
    link = tmp_path / "values.yaml"
    link.symlink_to(target)

    dump_yaml_atomically(YAML(), link, {"new": True})

    assert link.is_symlink()
    assert target.read_text() == "new: true\n"
    assert target.stat().st_mode & 0o777 == 0o640
