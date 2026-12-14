"""The plugin loader (section 7.1): workspace plugin files (name rule, skipped test files, module
cadforai_ws_plugins.<stem>, sys.path untouched, origins file:<path>#<sha8>), idempotent loading and reloading of
edited files, broken plugins listed with E_PLUGIN and a log, installed distributions (entry points, api check),
CADFORAI_PLUGIN_PATH and --plugin, allow_files=False, and composite op files through registered op loaders."""

from __future__ import annotations

import hashlib
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.extensions import Plugin, forget_extension, register_op_loader
from cad_for_ai.core.op import Metric, build_spec
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.plugins import loader
from cad_for_ai.plugins.loader import forget_file, load_file, load_plugins, loaded_files, records

GOOD = textwrap.dedent(
    """
    from cad_for_ai.plugin import Metric, op

    COUNTER = __file__ + ".count"
    with open(COUNTER, "a", encoding="utf-8") as fh:
        fh.write("x")


    @op("x.goodplug.twice", version="1.0.0", returns={"value": Metric("count", "2 x n")})
    def twice(n: int = 1) -> dict:
        \"\"\"Twice n.

        Args:
            n: a number.
        \"\"\"
        return {"value": FACTOR * n}


    FACTOR = 2
    """
)


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "manifests")
    with use_registry(registry):
        yield registry


@pytest.fixture
def ws_plugins(cli_ws: Path) -> Iterator[Path]:
    d = cli_ws / "cadforai_plugins"
    d.mkdir()
    yield d
    for p in list(d.glob("*.py")):
        forget_file(p)


def _runs(path: Path) -> int:
    counter = Path(str(path) + ".count")
    return len(counter.read_text(encoding="utf-8")) if counter.exists() else 0


def test_workspace_plugins_load_by_the_rules_of_7_1(reg: Registry, cli_ws: Path, ws_plugins: Path) -> None:
    good = ws_plugins / "goodplug.py"
    good.write_text(GOOD, encoding="utf-8")
    (ws_plugins / "test_goodplug.py").write_text("raise RuntimeError('tests are not plugins')\n", encoding="utf-8")
    (ws_plugins / "conftest.py").write_text("raise RuntimeError('not a plugin')\n", encoding="utf-8")
    (ws_plugins / "_helper.py").write_text("raise RuntimeError('private')\n", encoding="utf-8")
    (ws_plugins / "Bad-Name.py").write_text("X = 1\n", encoding="utf-8")
    (ws_plugins / "brokenplug.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    (ws_plugins / "intruder.py").write_text(
        GOOD.replace("x.goodplug.twice", "calc.twice").replace("COUNTER = __file__", "COUNTER = __file__ + '2'"),
        encoding="utf-8",
    )
    path_before = list(sys.path)
    recs = {r.name: r for r in load_plugins(workspace=cli_ws)}
    assert sys.path == path_before
    assert set(recs) == {"goodplug", "Bad-Name", "brokenplug", "intruder"}
    digest = hashlib.sha256(good.read_bytes()).hexdigest()
    assert recs["goodplug"].status == "ok"
    assert recs["goodplug"].origin == f"file:cadforai_plugins/goodplug.py#{digest[:8]}"
    assert recs["goodplug"].ops == ("x.goodplug.twice",)
    assert recs["goodplug"].modules == ("cadforai_ws_plugins.goodplug",)
    assert recs["Bad-Name"].status == "broken" and "[a-z][a-z0-9_]*" in (recs["Bad-Name"].error or "")
    assert recs["brokenplug"].status == "broken" and "boom" in (recs["brokenplug"].error or "")
    assert recs["brokenplug"].error.startswith("E_PLUGIN: ")
    assert recs["intruder"].status == "broken" and "x.<plugin>.<op>" in (recs["intruder"].error or "")
    spec = reg.get("x.goodplug.twice")
    assert spec.origin == recs["goodplug"].origin
    assert spec.code_digest == digest  # a file plugin's digest is the file's sha256
    assert good.resolve() in loaded_files()
    from cad_for_ai.core.execute import execute

    assert execute("x.goodplug.twice", {"n": 21}).data["value"] == 42


def test_loading_is_idempotent_and_an_edited_file_reloads(reg: Registry, cli_ws: Path, ws_plugins: Path) -> None:
    good = ws_plugins / "goodplug.py"
    good.write_text(GOOD, encoding="utf-8")
    first = load_file(good)
    assert _runs(good) == 1
    assert load_file(good) == first and _runs(good) == 1  # unchanged: not executed again
    with use_registry(Registry(packages=(), plugins=False, cache_dir=cli_ws / "m2")) as other:
        load_file(good)
        assert other.get("x.goodplug.twice").name == "x.goodplug.twice"  # registered into the new registry
    good.write_text(GOOD.replace("FACTOR = 2", "FACTOR = 3"), encoding="utf-8")
    second = load_file(good)
    assert _runs(good) == 2 and second.origin != first.origin
    from cad_for_ai.core.execute import execute

    assert execute("x.goodplug.twice", {"n": 2}).data["value"] == 6
    clash = cli_ws / "elsewhere"
    clash.mkdir()
    (clash / "goodplug.py").write_text(GOOD, encoding="utf-8")
    other_rec = load_file(clash / "goodplug.py")
    assert other_rec.status == "broken" and "already loaded" in (other_rec.error or "")


def test_plugin_path_extra_paths_and_allow_files(
    reg: Registry, cli_ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir = tmp_path / "envplugins"
    env_dir.mkdir()
    (env_dir / "envplug.py").write_text(GOOD.replace("goodplug", "envplug"), encoding="utf-8")
    extra = tmp_path / "extraplug.py"
    extra.write_text(GOOD.replace("goodplug", "extraplug"), encoding="utf-8")
    monkeypatch.setenv("CADFORAI_PLUGIN_PATH", str(env_dir))
    try:
        assert [r.name for r in load_plugins()] == []  # the registry's cold build: distributions only
        assert [r.name for r in load_plugins(workspace=cli_ws, allow_files=False)] == []
        names = [r.name for r in load_plugins(workspace=cli_ws, extra_paths=[str(extra)])]
        assert names == ["envplug", "extraplug"]
        missing = load_plugins(extra_paths=[str(tmp_path / "nope.py")])
        assert missing[0].status == "broken" and "does not exist" in (missing[0].error or "")
        assert {r.name for r in records()} >= {"envplug", "extraplug"}
    finally:
        forget_file(env_dir / "envplug.py")
        forget_file(extra)


class _EntryPoint:
    def __init__(self, name: str, target: Any, dist: str = "cadforai-fake") -> None:
        self.name = name
        self.value = f"{name}_pkg:plugin"
        self.module = f"{name}_pkg"
        self._target = target
        self.dist = type("Dist", (), {"name": dist, "version": "1.2.3"})()

    def load(self) -> Any:
        if isinstance(self._target, BaseException):
            raise self._target
        return self._target


def test_distribution_plugins_and_the_api_check(reg: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = tmp_path / "site"
    pkg.mkdir()
    (pkg / "fakedist_ops.py").write_text(
        GOOD.replace("goodplug", "fakedist").replace("COUNTER = __file__", "COUNTER = r'" + str(tmp_path / "c") + "'"),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(pkg))
    eps = [
        _EntryPoint("fakedist", Plugin(name="fakedist", modules=("fakedist_ops",), domains=("Analytic calculators",))),
        _EntryPoint("oldapi", Plugin(name="oldapi", api="0", modules=("oldapi_ops",))),
        _EntryPoint("crashes", ImportError("No module named 'crashes_pkg'")),
        _EntryPoint("notaplugin", 42),
    ]
    monkeypatch.setattr(loader, "_entry_points", lambda: eps)
    try:
        recs = {r.name: r for r in load_plugins()}
        assert recs["fakedist"].status == "ok" and recs["fakedist"].origin == "dist:cadforai-fake==1.2.3"
        assert recs["fakedist"].ops == ("x.fakedist.twice",)
        assert reg.get("x.fakedist.twice").origin == "dist:cadforai-fake==1.2.3"
        assert recs["oldapi"].status == "incompatible" and recs["oldapi"].error.startswith("E_PLUGIN_INCOMPATIBLE")
        assert recs["crashes"].status == "broken" and "crashes_pkg" in (recs["crashes"].error or "")
        assert recs["notaplugin"].status == "broken"
    finally:
        sys.modules.pop("fakedist_ops", None)


def test_composite_op_files_go_through_the_registered_op_loader(reg: Registry, cli_ws: Path, ws_plugins: Path) -> None:
    seen: list[Path] = []

    def load(path: Path) -> Any:
        seen.append(path)

        def run(n: int = 1) -> dict:
            """A composite op.

            Args:
                n: a number.
            """
            return {"value": n}

        return build_spec(
            run,
            "x.comp.run",
            version="0.1.0",
            returns={"value": Metric("count", "n")},
            module="cadforai_composite.comp",
        )

    register_op_loader("*.rt.cadforai.json", load)
    try:
        (ws_plugins / "comp.rt.cadforai.json").write_text('{"cadforai": 1, "op": {"name": "x.comp.run"}}', "utf-8")
        (ws_plugins / "pipe.rt.cadforai.json").write_text('{"cadforai": 1, "steps": {}}', encoding="utf-8")
        (ws_plugins / "orphan.cadforai.json").write_text('{"cadforai": 1, "op": {"name": "x.orphan.run"}}', "utf-8")
        recs = {r.name: r for r in load_plugins(workspace=cli_ws)}
        assert [p.name for p in seen] == ["comp.rt.cadforai.json"]  # the pipeline file has no op: header
        assert recs["x.comp.run"].status == "ok" and recs["x.comp.run"].origin.startswith("composite:")
        assert reg.get("x.comp.run").origin.startswith("composite:cadforai_plugins/comp.rt.cadforai.json#")
        assert recs["orphan"].status == "broken"
        if reg.extension("op_loader", "*.cadforai.json") is None:  # no pipeline package loaded in this process
            assert "no op loader" in (recs["orphan"].error or "")
    finally:
        forget_extension("op_loader", "*.rt.cadforai.json")
        for p in ws_plugins.glob("*.cadforai.json"):
            forget_file(p)
