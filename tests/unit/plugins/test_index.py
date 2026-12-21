"""The plugin index (section 7.4): the shipped snapshot equals ecosystem/plugins.json and validates as
plugin-index-1; refresh happens only on request; known providers appear in E_NOT_IMPLEMENTED's fix with their kit
status and install command, next to the exact scaffold command."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.plugins import index

ROOT = Path(__file__).resolve().parents[3]
FAKE = {
    "cadforai": 1,
    "updated": "2026-12-11",
    "plugins": [
        {
            "name": "femodal",
            "pypi": "cadforai-femodal",
            "namespace": "x.femodal",
            "ops": ["x.femodal.modal"],
            "implements": ["fe.modal", "cam.face"],
            "kit": "pass",
            "core": "0.1",
            "summary": "modal analysis",
        },
        {
            "name": "facer",
            "pypi": "cadforai-facer",
            "namespace": "x.facer",
            "ops": ["x.facer.face"],
            "implements": ["cam.face"],
            "kit": "unknown",
        },
    ],
}


def _write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_snapshot_is_the_ecosystem_index() -> None:
    """data/plugin_index.json is the snapshot of ecosystem/plugins.json and both validate as plugin-index-1."""
    shipped = json.loads(index.snapshot_path().read_text(encoding="utf-8"))
    source = json.loads((ROOT / "ecosystem" / "plugins.json").read_text(encoding="utf-8"))
    assert shipped == source
    assert index.parse_index(shipped).problems == ()
    assert "source" in shipped


def test_schema_is_registered() -> None:
    """plugin-index-1 is a registered schema (core.schemas) that the snapshot satisfies."""
    from cad_for_ai.core import schemas

    assert "plugin-index-1" in schemas.schema_names()
    schemas.validate(json.loads(index.snapshot_path().read_text(encoding="utf-8")), "plugin-index-1")


def test_providers_and_fix(tmp_path: Path) -> None:
    """Providers are listed kit status pass first; the fix starts with the exact scaffold command."""
    idx = index.load_index(_write(tmp_path / "idx.json", FAKE))
    assert [e.name for e in index.providers("cam.face", idx)] == ["femodal", "facer"]
    fix = index.not_implemented_fix("cam.face", idx)
    assert fix == (
        "cadforai plugin new x.<you> --implements cam.face; known providers: "
        "pip install cadforai-femodal (kit pass, core 0.1); pip install cadforai-facer (kit unknown)"
    )
    assert index.not_implemented_fix("ecad.board_outline", idx) == (
        "cadforai plugin new x.<you> --implements ecad.board_outline"
    )
    assert [e.name for e in index.search("modal", idx)] == ["femodal"]


def test_load_order_and_invalid_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CADFORAI_PLUGIN_INDEX wins over the refreshed copy, which wins over the snapshot; an entry breaking
    plugin-index-1 is left out and reported."""
    bad = dict(FAKE, plugins=[*FAKE["plugins"], {"name": "Bad Name", "pypi": "x", "namespace": "y", "ops": []}])
    monkeypatch.setenv(index.INDEX_ENV, str(_write(tmp_path / "env.json", bad)))
    idx = index.load_index()
    assert idx.origin == "env" and len(idx.plugins) == 2 and idx.problems
    monkeypatch.delenv(index.INDEX_ENV)
    assert index.load_index().origin == "snapshot"
    index.refresh(_write(tmp_path / "src.json", FAKE))
    loaded = index.load_index()
    assert loaded.origin == "refreshed" and [e.name for e in loaded.plugins] == ["femodal", "facer"]


def test_refresh_only_on_request_and_validated(tmp_path: Path) -> None:
    """Loading never fetches; refresh rejects an invalid index (E_SCHEMA_INVALID) and an unreachable source
    (E_MODEL_LOAD) and leaves the snapshot in use."""
    assert not index.refreshed_path().exists()
    index.load_index()
    assert not index.refreshed_path().exists()
    with pytest.raises(CadError) as info:
        index.refresh(_write(tmp_path / "bad.json", {"cadforai": 1, "plugins": [{"name": "x"}]}))
    assert info.value.code == "E_SCHEMA_INVALID"
    with pytest.raises(CadError) as info:
        index.refresh(tmp_path / "missing.json")
    assert info.value.code == "E_MODEL_LOAD"
    assert index.load_index().origin == "snapshot"


def test_refresh_errors_name_paths_with_forward_slashes(tmp_path: Path) -> None:
    """An unreachable relative source is named as given, with forward slashes and without the OS's quoted path
    (paths in output use /)."""
    with pytest.raises(CadError) as info:
        index.refresh("../kit_no_such_dir/nonexistent.json")
    assert "../kit_no_such_dir/nonexistent.json" in info.value.msg and "\\" not in info.value.msg


@pytest.mark.usefixtures("reserved_cam")
def test_planned_op_fix_names_the_provider_through_the_index_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Calling a reserved contract gives E_NOT_IMPLEMENTED (exit 7) whose fix is the scaffold command plus, given
    a fake index entry, the provider's install command. The core reads the index through its _known_providers
    hook; here the hook is pointed at this package's index (core issue impl-plugins/CI-1 asks the core to do so)."""
    from cad_for_ai.core import execute as execute_module
    from cad_for_ai.core.errors import exit_for

    fake = index.load_index(_write(tmp_path / "idx.json", FAKE))
    monkeypatch.setattr(execute_module, "_known_providers", lambda name: index.install_hints(name, fake))
    env = execute_module.execute(
        "cam.face", {"model": "fixture:cube", "tool": "tool:endmill_6", "stepover_mm": 5, "depth_mm": 1}
    )
    assert env.error is not None and env.error.code == "E_NOT_IMPLEMENTED" and exit_for(env.error.code) == 7
    assert env.error.fix.startswith("cadforai plugin new x.<you> --implements cam.face")
    assert "pip install cadforai-femodal (kit pass, core 0.1)" in env.error.fix


@pytest.mark.usefixtures("reserved_cam")
def test_planned_op_fix_reads_the_refreshed_index(tmp_path: Path) -> None:
    """Without any hook: after `plugin index --refresh` the fix of E_NOT_IMPLEMENTED lists the provider. The core
    reads only the shipped snapshot today (core issue impl-plugins/CI-1)."""
    from cad_for_ai.core.execute import execute

    index.refresh(_write(tmp_path / "src.json", FAKE))
    env = execute("cam.face", {"model": "fixture:cube", "tool": "tool:endmill_6", "stepover_mm": 5, "depth_mm": 1})
    assert env.error is not None and "pip install cadforai-femodal" in str(env.error.fix)
