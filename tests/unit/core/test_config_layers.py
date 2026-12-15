"""Layered configuration (section 4.13): package defaults < user config.json < workspace cadforai.json < CADFORAI_*
environment < session defaults (pipeline defaults and call parameters are applied by the execution path), every
value with the layer it came from (`cadforai config show --effective --why`), and config-1 validation that lists
every problem at once (E_SCHEMA_INVALID)."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai import call, session
from cad_for_ai.core import paths
from cad_for_ai.core.config import Settings, config_schema, effective, load_settings
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.schemas import get_schema, schema_names
from cad_for_ai.core.types import Length
from cad_for_ai.core.workspace import Workspace


def test_default_mappings_have_fresh_read_only_values():
    """Python 3.11 rejects unhashable mappingproxy objects as dataclass defaults at import time."""
    from cad_for_ai.core.op import Example

    left, right = Settings(), Settings()
    for key in ("tools", "defaults", "timeouts_s", "providers", "sources"):
        a, b = getattr(left, key), getattr(right, key)
        assert a == b and a is not b
        with pytest.raises(TypeError):
            a["private"] = "value"
    assert left.tools["orca"] == {"exe": "auto"} and left.tools["orca"] is not right.tools["orca"]
    with pytest.raises(TypeError):
        left.tools["orca"]["exe"] = "unrelated"
    assert Example({}).expect is not Example({}).expect


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_package_defaults(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CADFORAI_WORKERS", raising=False)
    monkeypatch.delenv("CADFORAI_MAX_WORKERS", raising=False)
    s = load_settings(ws.root)
    base = Settings()
    assert (s.workers, s.cpus_per_worker, s.cache_gb, s.detail, s.budget_tokens) == ("auto", 2, 2.0, "normal", 600)
    assert (s.tess_tol_mm, s.tess_angle_deg, s.max_tris, s.unitless_files, s.currency) == (
        0.01,
        2.0,
        5_000_000,
        "mm",
        "USD",
    )
    assert dict(s.timeouts_s) == {"instant": 10.0, "fast": 60.0, "slow": 600.0, "heavy": 3600.0}
    assert dict(s.defaults) == {"printer": "printer:fdm_generic_0.4", "material": "material:pla"} == dict(base.defaults)
    assert s.plugin_dirs == ("cadforai_plugins",) and s.max_workers is None
    assert dict(s.sources) == {}


def test_layers_and_sources(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(
        paths.config_dir() / "config.json",
        {
            "cadforai": 1,
            "settings": {"cache_gb": 5, "detail": "summary", "timeouts_s": {"slow": 900}},
            "defaults": {"material": "material:petg"},
            "tools": {"orca": {"exe": "tools/orca/orca-slicer.exe"}},
        },
    )
    _write(
        ws.root / "cadforai.json",
        {
            "cadforai": 1,
            "settings": {"detail": "full", "seed": 7, "allow_roots": ["../library"]},
            "defaults": {"printer": "printer:fdm_generic_0.6"},
            "plugins": {"dirs": ["plugins", "more_plugins"]},
            "providers": {"fe.modal": "x.myfe.modal"},
        },
    )
    monkeypatch.setenv("CADFORAI_WORKERS", "3")
    monkeypatch.setenv("CADFORAI_MAX_WORKERS", "2")
    monkeypatch.setenv("CADFORAI_DETAIL", "normal")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "0")
    monkeypatch.setenv("CADFORAI_PLUGIN_PATH", os.pathsep.join(["a.py", "", "b.py"]))
    s = load_settings(ws.root, session={"material": "material:abs", "layer_mm": 0.3})
    assert s.cache_gb == 5.0 and s.seed == 7 and s.workers == 3 and s.max_workers == 2
    assert s.plugin_path == ("a.py", "b.py")
    assert s.detail == "normal" and s.allow_scripts is False  # env beats both files
    assert dict(s.timeouts_s)["slow"] == 900.0 and dict(s.timeouts_s)["fast"] == 60.0
    assert dict(s.defaults) == {
        "printer": "printer:fdm_generic_0.6",
        "material": "material:abs",  # session beats user
        "layer_mm": 0.3,
    }
    assert dict(s.tools["orca"]) == {"exe": "tools/orca/orca-slicer.exe"} and dict(s.tools["prusa"]) == {"exe": "auto"}
    assert s.plugin_dirs == ("plugins", "more_plugins") and s.allow_roots == ("../library",)
    assert dict(s.providers) == {"fe.modal": "x.myfe.modal"}
    why = dict(s.sources)
    assert why["settings.cache_gb"] == "user"
    assert why["settings.detail"] == "env"
    assert why["settings.seed"] == "workspace"
    assert why["settings.timeouts_s.slow"] == "user"
    assert why["settings.workers"] == "env" and why["max_workers"] == "env"
    assert why["defaults.material"] == "session" and why["defaults.printer"] == "workspace"
    assert why["tools.orca.exe"] == "user" and why["plugins.dirs"] == "workspace"
    assert why["providers.fe.modal"] == "workspace"
    rows = {key: (value, layer) for key, value, layer in effective(s)}
    assert rows["settings.budget_tokens"] == (600, "package")
    assert rows["settings.cache_gb"] == (5.0, "user")
    assert rows["defaults.material"] == ("material:abs", "session")
    assert rows["settings.timeouts_s.fast"] == (60.0, "package")


def test_every_problem_is_listed(ws: Workspace) -> None:
    _write(
        ws.root / "cadforai.json",
        {
            "settings": {"workers": 0, "detial": "full", "tess_tol_mm": -1, "allow_scripts": "yes"},
            "tools": {"orca": {"exe": 3}},
            "extra": True,
        },
    )
    with pytest.raises(CadError) as info:
        load_settings(ws.root)
    err = info.value
    assert err.code == "E_SCHEMA_INVALID"
    assert err.msg.startswith("workspace cadforai.json: ")
    for part in (
        "settings.workers",
        "settings.detial: unknown key (did you mean detail?)",
        "settings.tess_tol_mm",
        "settings.allow_scripts: expected boolean",
        "tools.orca.exe: expected string",
        "extra: unknown key",
    ):
        assert part in err.msg, part
    (ws.root / "cadforai.json").write_text("{bad json", encoding="utf-8")
    with pytest.raises(CadError) as info:
        load_settings(ws.root)
    assert info.value.code == "E_SCHEMA_INVALID" and "line 1" in info.value.msg


def test_bad_environment_values(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CADFORAI_WORKERS", "many")
    monkeypatch.setenv("CADFORAI_DETAIL", "verbose")
    with pytest.raises(CadError) as info:
        load_settings(ws.root)
    assert info.value.code == "E_SCHEMA_INVALID"
    assert "CADFORAI_WORKERS" in info.value.msg and "CADFORAI_DETAIL" in info.value.msg


def test_a_broken_config_fails_calls_with_its_problems(reg: Registry, ws: Workspace) -> None:
    @op("calc.fakeconf", version="1.0.0", returns={"seed": Metric("count", "seed")})
    def conf(ctx: Ctx) -> dict:
        """Report the effective seed.

        Args:
        """
        return {"seed": ctx.settings.seed}

    assert call("calc.fakeconf").data == {"seed": 0}
    _write(ws.root / "cadforai.json", {"settings": {"seed": 11}})
    assert call("calc.fakeconf").data == {"seed": 11}  # files are re-read when they change
    _write(ws.root / "cadforai.json", {"settings": {"seed": "x"}})
    env = call("calc.fakeconf")
    assert env.error.code == "E_SCHEMA_INVALID" and "settings.seed" in env.error.msg


def test_session_defaults_reach_calls(reg: Registry, ws: Workspace) -> None:
    @op("calc.fakedef", version="1.0.0", returns={"layer_mm": Metric("mm", "layer")})
    def layer(layer_mm: Length | None = None) -> dict:
        """Echo a layer height.

        Args:
            layer_mm: layer height.
        """
        return {"layer_mm": layer_mm}

    _write(ws.root / "cadforai.json", {"defaults": {"layer_mm": 0.25}})
    assert call("calc.fakedef").data == {"layer_mm": 0.25}  # the workspace "defaults" section
    session(layer_mm=0.15)
    assert call("calc.fakedef").data == {"layer_mm": 0.15}
    assert call("calc.fakedef", layer_mm=0.1).data == {"layer_mm": 0.1}


def test_config_schema_is_registered() -> None:
    assert "config-1" in schema_names()
    assert get_schema("config-1") == config_schema()
    assert get_schema("config-1")["properties"]["settings"]["additionalProperties"] is False
