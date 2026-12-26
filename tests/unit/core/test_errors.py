"""Errors (section 4.8): the code registry (core codes, exits, critical markers, plugin rules), errors.wrap as the one
mapping place (ImportError and "DLL load failed" -> E_DEP_MISSING naming the module and its extra, OSError,
subprocess errors, MemoryError, kernel exceptions, unmapped -> E_INTERNAL without a traceback), code lookups through
the extension index, and the Error object shape."""

from __future__ import annotations

import importlib
import subprocess
from importlib import _bootstrap
from pathlib import Path

import pytest

from cad_for_ai.core.errors import (
    CODES,
    CadError,
    ErrorInfo,
    code_info,
    exit_for,
    register_error,
    register_finding,
    wrap,
)
from cad_for_ai.core.extensions import extension_owner, lookup_extension

CORE = {
    2: "E_OP_UNKNOWN E_OP_VERSION E_PARAM_UNKNOWN E_PARAM_MISSING E_PARAM_TYPE E_PARAM_RANGE E_PARAM_CONFLICT "
    "E_UNIT_UNKNOWN E_UNIT_DIMENSION E_REF_SYNTAX E_EXPR_INVALID E_PIPELINE_INVALID E_PIPELINE_CYCLE E_PATH_OUTSIDE "
    "E_PROFILE_NOT_FOUND E_PROFILE_INVALID E_SCHEMA_INVALID",
    3: "E_REF_NOT_FOUND E_REF_AMBIGUOUS E_REF_STALE E_MODEL_LOAD E_MODEL_INVALID E_KERNEL_MISMATCH E_GEOM_EMPTY "
    "E_GEOM_BODIES E_GEOM_OP_FAILED E_CONVERT_TOL E_UNITS_AMBIGUOUS",
    4: "E_DEP_MISSING E_TOOL_MISSING E_PLUGIN E_PLUGIN_INCOMPATIBLE E_OP_CONFLICT E_SCRIPTS_DISABLED",
    5: "E_TOOL_FAILED E_TOOL_NO_OUTPUT E_TOOL_SUSPECT",
    6: "E_TIMEOUT E_CANCELLED E_TOO_LARGE",
    7: "E_NOT_IMPLEMENTED",
    10: "E_INTERNAL",
}
CRITICAL = {
    "W_UNITS_ASSUMED": "units assumed",
    "W_SLIVERS_REMOVED": "slivers removed",
    "W_AUTO_TESSELLATED": "tessellated",
    "W_TAG_LOST": "tag lost",
    "W_INTENT_LOST": "intent lost",
    "W_NO_INTENTS": "no intents",
    "W_CACHED_NONDETERMINISTIC": "cached, nondeterministic",
    "W_ESTIMATE": "estimate",
    "W_NOT_SOLID": "not a closed solid",
    "W_BODIES_FAULTY": "faulty bodies",
    "W_LOW_RESOLUTION": "low resolution",
    "W_CROSSCHECK_MISMATCH": "kernels disagree",
    "W_ATTRIBUTES_LOST": "attributes lost",
    "W_VERSION_RACE": "version moved",
    "W_KERNEL_DOWNGRADE": "kernel downgraded",
}


def test_core_codes_and_exits() -> None:
    for exit_code, codes in CORE.items():
        for code in codes.split():
            assert CODES[code].exit == exit_code, code
            assert exit_for(code) == exit_code
            assert lookup_extension("code", code) is CODES[code]
            assert extension_owner("code", code) == "cad_for_ai.core.errors"
    for code, marker in CRITICAL.items():
        assert CODES[code].critical and CODES[code].marker == marker
    assert exit_for("E_NEVER_REGISTERED_CODE") == 10
    assert code_info("E_NEVER_REGISTERED_CODE") is None


def test_register_rules() -> None:
    register_error("E_X_ERRTEST_BAD_INPUT", exit=2, fix="fix the input", doc="a test code")
    register_error("E_X_ERRTEST_BAD_INPUT", exit=2, fix="fix the input", doc="a test code")  # no-op
    assert code_info("E_X_ERRTEST_BAD_INPUT").exit == 2
    with pytest.raises(ValueError):
        register_error("E_X_ERRTEST_BAD", exit=0, fix="x", doc="errors need exit 2-7 or 10")
    with pytest.raises(ValueError):
        register_error("W_X_ERRTEST_W", exit=0, fix="x", doc="a marker needs critical", marker="m")
    with pytest.raises(ValueError):
        register_error("bad", exit=2, fix="x", doc="pattern")
    register_finding("X_ERRTEST_SPOT", unit="mm2", doc="a test finding")
    assert lookup_extension("code", "X_ERRTEST_SPOT").unit == "mm2"
    with pytest.raises(ValueError):
        register_finding("E_NOT_A_FINDING", unit="count", doc="x")


def test_wrap_import_errors_name_the_module_and_extra() -> None:
    err = wrap(ModuleNotFoundError("No module named 'rtree'", name="rtree"), op="measure.ray")
    assert err.code == "E_DEP_MISSING"
    assert "'rtree'" in err.msg
    assert err.fix.startswith("pip install rtree")
    err = wrap(ModuleNotFoundError("No module named 'OCP'", name="OCP"), op="part.fillet")
    assert err.code == "E_DEP_MISSING" and "3.11-3.14" in err.fix
    err = wrap(ImportError("DLL load failed while importing _manifold: the module could not be found"), op="x")
    assert err.code == "E_DEP_MISSING" and "_manifold" in err.msg
    err = wrap(OSError("[WinError 126] DLL load failed while importing vtkCommonCore"), op="view.render")
    assert err.code == "E_DEP_MISSING" and "vtkCommonCore" in err.msg
    err = wrap(ModuleNotFoundError("No module named 'yaml'", name="yaml"), op="design.run")
    assert err.fix == 'pip install "cad-for-ai[yaml]"'


@pytest.mark.parametrize(
    "exc",
    [
        ImportError(
            "cannot import name 'Material' from partially initialized module 'cad_for_ai.kernel.mesh'",
            name="cad_for_ai.kernel.mesh",
        ),
        ModuleNotFoundError("No module named 'cad_for_ai.kernel.gone'", name="cad_for_ai.kernel.gone"),
    ],
)
def test_wrap_never_asks_to_install_the_package_itself(exc: ImportError) -> None:
    """A module of the toolkit that does not load is a fault of the toolkit (with a log to report), not a missing
    dependency: an agent must not start to repair a healthy installation."""
    err = wrap(exc, op="mesh.primitive")
    assert err.code == "E_INTERNAL"
    assert err.msg.startswith(f"mesh.primitive: module '{exc.name}' did not load (")
    assert err.fix == "run the call again; if it fails again, report it with the log file named in log"


def _vanished_package(folder: Path, monkeypatch: pytest.MonkeyPatch) -> KeyError:
    """What an import raises when its package goes away meanwhile, as it does when it fails in another thread."""
    (folder / "vanishing.py").write_text("import sys; del sys.modules[__name__]", encoding="utf-8")
    monkeypatch.syspath_prepend(folder)
    with pytest.raises(KeyError) as info:
        importlib.import_module("vanishing")
    return info.value


def test_wrap_packages_that_threads_have_half_loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Threads that import parts of one package at the same time can break each other's import. The installation is
    fine, so the reply never asks to install, upgrade or reinstall anything."""
    circular = "(most likely due to a circular import)"
    again = "run the call again; if it fails again, restart the server or program"
    for exc in (
        ImportError(
            f"cannot import name 'Shape' from partially initialized module 'b3d.topology' {circular}", name="b3d"
        ),
        AttributeError(f"partially initialized module 'pyvista' from 'x.py' has no attribute 'Plotter' {circular}"),
        AttributeError(f"cannot access submodule 'linalg' of module 'scipy' {circular}"),
        _bootstrap._DeadlockError("deadlock detected by _ModuleLock('IPython.utils') at 2447073310160"),
        _vanished_package(tmp_path, monkeypatch),
    ):
        err = wrap(exc, op="part.fillet")
        assert err.code == "E_INTERNAL" and err.fix == again, exc
        assert err.msg.startswith(f"part.fillet: a package was loaded only in part ({type(exc).__name__}: "), exc
    ours = wrap(KeyError("thickness_mm"), op="part.fillet")  # an ordinary mistake of an operation
    assert ours.msg == "part.fillet: KeyError: 'thickness_mm'" and ours.fix != again


def test_wrap_other_mappings() -> None:
    assert wrap(MemoryError(), op="x").code == "E_TOO_LARGE"
    assert wrap(subprocess.TimeoutExpired(["slicer"], 5), op="x").code == "E_TIMEOUT"
    assert wrap(subprocess.CalledProcessError(3, ["slicer"]), op="x").code == "E_TOOL_FAILED"
    assert wrap(TimeoutError("slow"), op="x").code == "E_TIMEOUT"
    err = wrap(FileNotFoundError(2, "No such file or directory", "parts/x.stl"), op="io.read")
    assert err.code == "E_MODEL_LOAD" and "parts/x.stl" in err.msg
    assert wrap(KeyboardInterrupt(), op="x").code == "E_CANCELLED"
    exited = wrap(SystemExit(3), op="x.plug.op")  # an op body calling sys.exit(): never the end of the process
    assert exited.code == "E_INTERNAL" and exited.msg == "x.plug.op: the op called sys.exit(3)"
    assert isinstance(exited.__cause__, SystemExit)
    original = CadError("E_GEOM_EMPTY", "empty", "fix")
    assert wrap(original, op="x") is original


def test_wrap_kernel_exceptions() -> None:
    manifold_error = type("ManifoldError", (Exception,), {"__module__": "manifold3d"})
    assert wrap(manifold_error("bad mesh"), op="mesh.boolean").code == "E_GEOM_OP_FAILED"
    occ_error = type("StdFail_NotDone", (Exception,), {"__module__": "OCP.StdFail"})
    assert wrap(occ_error("BRep_API: command not done"), op="part.fillet").code == "E_GEOM_OP_FAILED"


def test_wrap_unmapped_is_internal_without_traceback() -> None:
    try:
        {}["missing"]
    except KeyError as exc:
        err = wrap(exc, op="calc.thing")
    assert err.code == "E_INTERNAL"
    assert err.msg == "calc.thing: KeyError: 'missing'"
    assert "Traceback" not in err.msg
    assert isinstance(err.__cause__, KeyError)


def test_error_info_round_trip() -> None:
    err = CadError(
        "E_REF_AMBIGUOUS",
        "face(type=cyl) matches 2 faces",
        "add near=",
        candidates=[{"ref": "a.b", "type": "cyl"}, {"ref": "c.d", "type": "cyl"}],
        did_you_mean=["a.b"],
    )
    d = err.to_dict()
    assert list(d) == ["code", "msg", "fix", "did_you_mean", "candidates"]
    assert d["candidates"] == {"cols": ["ref", "type"], "rows": [["a.b", "cyl"], ["c.d", "cyl"]]}
    info = ErrorInfo.from_dict(d)
    again = info.to_error()
    assert again.code == err.code and again.candidates == err.candidates
