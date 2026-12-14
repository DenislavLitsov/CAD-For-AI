"""Data resources (section 4.13, 7.5): std tables, rule packs, quirks and tool data are found in the order workspace
cadforai_profiles/<area>/ > user config dir profiles/<area>/ > plugin data dirs > package data; every read records
its digest as a cache dependency; testing.table overlays come first for std tables; files of areas with a registered
schema are validated on load; plugin distributions contribute data through Plugin.data."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core import paths, resources
from cad_for_ai.core.cache import file_digest
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import Plugin, forget_extension
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.core.resources import (
    data_digest,
    find_data,
    list_data,
    load_json,
    plugin_data_dirs,
    recording,
    search_dirs,
)
from cad_for_ai.core.schemas import _register
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import table


def _write(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_search_order_workspace_user_package(ws: Workspace) -> None:
    # valid rule packs (rules-1 needs "rules" and "checks"), so the test holds once WP-pipeline registered rules-1
    pack = {"rules": "fdm.shop", "checks": []}
    user = _write(paths.config_dir() / "profiles" / "rules" / "fdm.shop.json", {**pack, "source": "user"})
    assert find_data("rules", "fdm.shop") == user
    assert load_json("rules", "fdm.shop")["source"] == "user"
    local = _write(ws.root / "cadforai_profiles" / "rules" / "fdm.shop.json", {**pack, "source": "ws"})
    assert find_data("rules", "fdm.shop.json") == local
    assert load_json("rules", "fdm.shop")["source"] == "ws"
    assert "fdm.shop" in list_data("rules")  # with the package's own packs (WP-check) besides it
    sources = [s for s, _ in search_dirs("std")]
    assert sources[0] == "workspace" and sources[1] == "user" and sources[-1] == "package"
    assert search_dirs("index")[-1] == ("package", resources.package_data_dir())
    assert ("package", resources.package_data_dir() / "profiles") == search_dirs("profiles")[-1]


def test_reads_record_their_digest(ws: Workspace) -> None:
    path = _write(ws.root / "cadforai_profiles" / "quirks" / "fake-1.0.json", {"exit": {"3": "bad input"}})
    deps: dict[str, str] = {}
    with recording(deps):
        assert load_json("quirks", "fake-1.0") == {"exit": {"3": "bad input"}}
    assert deps == {"quirks:fake-1.0": file_digest(path)} and data_digest("quirks", "fake-1.0") == file_digest(path)
    assert load_json("quirks", "fake-1.0") is not load_json("quirks", "fake-1.0")  # callers get their own copy
    _write(path, {"exit": {"3": "edited"}})
    assert data_digest("quirks", "fake-1.0") != deps["quirks:fake-1.0"]


def test_overlays_come_first_for_std_tables(ws: Workspace) -> None:
    _write(ws.root / "cadforai_profiles" / "std" / "fake_bolts.json", {"M3": {"d_mm": 3}})
    with table("fake_bolts", {"M3": {"d_mm": 3.1}}):
        deps: dict[str, str] = {}
        with recording(deps):
            assert load_json("std", "fake_bolts") == {"M3": {"d_mm": 3.1}}
        assert list(deps) == ["table:fake_bolts"]
        assert deps["table:fake_bolts"] == data_digest("std", "fake_bolts")
        assert "fake_bolts" in list_data("std")
    assert load_json("std", "fake_bolts") == {"M3": {"d_mm": 3}}


def test_not_found_and_bad_names(ws: Workspace) -> None:
    _write(ws.root / "cadforai_profiles" / "tools" / "fakescad.json", {})
    with pytest.raises(CadError) as info:
        find_data("tools", "fakescd")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.did_you_mean == ("fakescad",)
    for bad in ("../secrets", "a/../../b", "/etc/passwd", "C:/x", ""):
        with pytest.raises(CadError) as info:
            find_data("tools", bad)
        assert info.value.code == "E_REF_SYNTAX", bad
    with pytest.raises(CadError) as info:
        find_data("rulez", "x")  # type: ignore[arg-type]
    assert info.value.code == "E_PARAM_RANGE" and info.value.did_you_mean == ("rules",)


def test_files_of_areas_with_a_schema_are_validated(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    def schema() -> dict[str, Any]:
        return {"type": "object", "required": ["source", "rows"], "properties": {"rows": {"type": "array"}}}

    _register("xtest-table-1", schema, __name__)
    monkeypatch.setitem(resources.AREA_SCHEMAS, "std", "xtest-table-1")
    try:
        _write(ws.root / "cadforai_profiles" / "std" / "fake_good.json", {"source": "ISO 0000", "rows": []})
        assert load_json("std", "fake_good")["rows"] == []
        _write(ws.root / "cadforai_profiles" / "std" / "fake_bad.json", {"rows": {}})
        with pytest.raises(CadError) as info:
            load_json("std", "fake_bad")
        assert info.value.code == "E_SCHEMA_INVALID"
        assert "std/fake_bad.json" in info.value.msg and "source: missing" in info.value.msg
        assert "rows: expected array" in info.value.msg
    finally:
        forget_extension("schema", "xtest-table-1")


class _FakeEntryPoint:
    def __init__(self, plugin: Plugin) -> None:
        self.name = plugin.name
        self.value = "cad_for_ai.core:x"
        self.module = "cad_for_ai.core"
        self._plugin = plugin

    def load(self) -> Plugin:
        return self._plugin


@pytest.fixture
def plugin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "fakeplug_data"
    folder.mkdir()
    plugin = Plugin(name="fakeplug", data=(str(folder), "missing_folder"))
    with monkeypatch.context() as patch:
        patch.setattr("cad_for_ai.core.registry._entry_points", lambda: [_FakeEntryPoint(plugin)])
        plugin_data_dirs(refresh=True)
        yield folder
    plugin_data_dirs(refresh=True)


def test_plugin_data_dirs_sit_between_user_and_package(ws: Workspace, plugin_dir: Path) -> None:
    assert plugin_data_dirs() == [("plugin:fakeplug", plugin_dir)]
    _write(plugin_dir / "rules" / "cnc.plugin.json", {"rules": "cnc.plugin"})
    assert find_data("rules", "cnc.plugin") == plugin_dir / "rules" / "cnc.plugin.json"
    _write(plugin_dir / "profiles" / "material" / "fake_alloy.json", {"density_g_cm3": 2.8, "e_mpa": 70000})
    found = load_profile("material:fake_alloy")
    assert found.source == "plugin:fakeplug" and found["density_g_cm3"] == 2.8
    _write(ws.root / "cadforai_profiles" / "material" / "fake_alloy.json", {"density_g_cm3": 2.9})
    assert load_profile("material:fake_alloy").source == "workspace"
