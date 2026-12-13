"""Missing dependencies (sections 2.2 and 8.1 "Dependencies"): B-rep ops on Python 3.10 (no OCP wheels) return
E_DEP_MISSING with the documented fix, before running; an op importing a missing module inside its body gives
E_DEP_MISSING naming the module, never a crash; ctx.require gives the install command and a retry patch;
ctx.require("tool:none") gives E_TOOL_MISSING.

On the CI lane with Python 3.10 build123d/OCP are really absent; on other lanes the tests block them through
sys.modules (find_spec then reports them missing) and report the interpreter as 3.10.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import pytest

from cad_for_ai import call
from cad_for_ai.core import execute as execute_mod
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.types import PosLength

R = {"volume_mm3": Metric("mm3", "volume")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


@pytest.fixture
def no_brep(monkeypatch: pytest.MonkeyPatch) -> None:
    """build123d and OCP absent, as on Python 3.10: find_spec returns None and imports fail."""
    monkeypatch.setitem(sys.modules, "OCP", None)
    monkeypatch.setitem(sys.modules, "build123d", None)
    monkeypatch.setattr(execute_mod, "_python_version", lambda: (3, 10))


def _brep_ops() -> list[str]:
    ran: list[str] = []

    @op("part.fakeextrude", version="1.0.0", returns=R, requires=("brep",), produces="brep")
    def part_extrude(distance_mm: PosLength = 10.0) -> dict:
        """Extrude a profile (B-rep).

        Args:
            distance_mm: extrusion length.
        """
        ran.append("part")
        return {"volume_mm3": 1.0}

    @op("mesh.fakeextrude", version="1.0.0", returns=R, produces="mesh")
    def mesh_extrude(distance_mm: PosLength = 10.0) -> dict:
        """Extrude a profile (mesh).

        Args:
            distance_mm: extrusion length.
        """
        return {"volume_mm3": 1.0}

    return ran


def test_brep_op_on_python_310_returns_the_documented_fix(reg: Registry, no_brep: None) -> None:
    ran = _brep_ops()
    env = call("part.fakeextrude", distance_mm=5)
    assert not env.ok
    assert env.error.code == "E_DEP_MISSING"
    assert env.error.msg == "B-rep ops need build123d/OCP, which need Python 3.11-3.14 (this is 3.10)"
    assert env.error.fix == (
        "use Python 3.11-3.14: uv venv -p 3.12 && uv pip install cad-for-ai, or use mesh.fakeextrude"
    )
    assert ran == []  # checked before running (static requires)
    assert estimate_tokens(str(env)) <= 120
    assert call("mesh.fakeextrude").ok  # the mesh alternative still runs


def test_brep_missing_on_a_supported_python_names_the_extra(
    reg: Registry, no_brep: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _brep_ops()
    monkeypatch.setattr(execute_mod, "_python_version", lambda: (3, 12))
    env = call("part.fakeextrude")
    assert env.error.code == "E_DEP_MISSING"
    assert env.error.fix.startswith('pip install "cad-for-ai[brep]"')


def test_ctx_require_gives_a_retry_patch_for_a_kernel_choice(reg: Registry, no_brep: None) -> None:
    @op("measure.fakekernel", version="1.0.0", returns=R)
    def kerneled(ctx: Ctx, kernel: Literal["mesh", "brep"] = "brep") -> dict:
        """An op whose kernel choice decides its requirement.

        Args:
            kernel: which kernel measures.
        """
        if kernel == "brep":
            ctx.require("brep")
        return {"volume_mm3": 2.0}

    env = call("measure.fakekernel")
    assert env.error.code == "E_DEP_MISSING"
    assert env.error.retry == {"kernel": "mesh"}
    assert env.error.fix.endswith(", or pass kernel=mesh")
    assert call("measure.fakekernel", **env.error.retry).ok


def test_importing_a_missing_module_inside_the_body_names_it(reg: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pyvista", None)

    @op("view.fakerender", version="1.0.0", returns={"pixels": Metric("count", "pixels")})
    def render() -> dict:
        """Imports an optional module inside its body.

        Args:
        """
        import pyvista  # noqa: F401

        return {"pixels": 1}

    env = call("view.fakerender")
    assert env.error.code == "E_DEP_MISSING"
    assert "pyvista" in env.error.msg
    assert env.error.fix == 'pip install "cad-for-ai[render]"'


def test_requires_of_extras_and_tools(reg: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)

    @op("design.fakeyaml", version="1.0.0", returns={"n": Metric("count", "steps")}, requires=("yaml",))
    def needs_yaml() -> dict:
        """Needs the yaml extra.

        Args:
        """
        return {"n": 1}

    @op("slice.faketool", version="1.0.0", returns={"n": Metric("count", "layers")}, requires=("tool:none",))
    def needs_tool() -> dict:
        """Needs an external program that is not registered.

        Args:
        """
        return {"n": 1}

    env = call("design.fakeyaml")
    assert env.error.code == "E_DEP_MISSING"
    assert env.error.fix == 'pip install "cad-for-ai[yaml]"'
    env = call("slice.faketool")
    assert env.error.code == "E_TOOL_MISSING"
    with pytest.raises(CadError) as info:
        Ctx(op="slice.x").require("tool:none")
    assert info.value.code == "E_TOOL_MISSING"
    assert info.value.fix
