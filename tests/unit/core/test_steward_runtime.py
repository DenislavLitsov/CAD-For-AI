"""Core issues fixed by the core steward in the runtime: the code digest computed on first use and remembered across
processes (impl-io/C1, impl-fe/C1), digests that follow the pipeline engine and model.script (impl-pipeline/PIPE-3),
fixture refs keyed by their module (impl-gcode/G1), the public cache probe (impl-pipeline/PIPE-1), conversions an op
makes itself (fix-fe/C1), parameters filled from config defaults (impl-check/C1), metal and MJF printers
(impl-check/C2) and produces="any" (fix-mesh/produces-same-kind)."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai.core import op as op_module
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.execute import CallOptions, _model_key, _Resolved, cache_status
from cad_for_ai.core.op import Metric, code_digest, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, ProfileRef, SolidIn
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.plugins.loader import load_file
from cad_for_ai.testing import call, profile

R = {"n": Metric("count", "a count"), "note": Metric("str", "a text")}
ROOT = Path(op_module.__file__).resolve().parent.parent  # .../cad_for_ai

PLUGIN = textwrap.dedent(
    '''
    """Cached test ops of the core steward's runtime tests."""

    from __future__ import annotations

    from cad_for_ai.plugin import Ctx, Metric, ModelRef, op


    @op("x.stewardrt.loads", version="1.0.0", returns={"force_n": Metric("n", "the force read")})
    def loads(ctx: Ctx, model: ModelRef, loads: list[dict] = []) -> dict:  # noqa: B006
        """Read the force of the first load, with its unit.

        Args:
            model: unused input.
            loads: load objects with force_n.
        """
        return {"force_n": ctx.convert(loads[0]["force_n"], "n", "loads[0].force_n")}
    '''
)


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def test_the_code_digest_is_computed_on_first_use(reg: Registry) -> None:
    """@op records how to compute the digest; reading spec.code_digest computes it once (the same value as
    code_digest(module, origin)), so importing an op module does not pay for it (7.6 import budget)."""

    @op("measure.lazyfake", version="1.0.0", returns=R)
    def lazyfake() -> dict:
        """A fake."""
        return {"n": 1}

    spec = reg.get("measure.lazyfake")
    assert not isinstance(spec.__dict__["code_digest"], str)  # pending until read
    copy = spec.__class__(**spec.__dict__)  # a copy made from __dict__ carries the pending digest along
    value = spec.code_digest
    assert spec.__dict__["code_digest"] == value == code_digest(spec.module, spec.origin, func=lazyfake)
    assert copy.code_digest == value


def test_digests_follow_the_pipeline_engine_and_modules_run_by_name() -> None:
    """check.regress runs cad_for_ai.pipeline.regress; model.script's engine starts cad_for_ai.pipeline.script_worker
    with python -m: both count in the digests (PIPE-3)."""
    regress = op_module._lib_imports(ROOT / "ops" / "check" / "regress.py")
    assert "cad_for_ai.pipeline.regress" in regress
    assert "cad_for_ai.pipeline.script_worker" in op_module._lib_imports(ROOT / "pipeline" / "scripts.py")


def test_import_memo_follows_cache_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A later workspace must not write new dependency records into the cache used during discovery."""
    from cad_for_ai.core import paths

    monkeypatch.setattr(op_module, "_PERSISTED", {})
    monkeypatch.setattr(op_module, "_LIB_IMPORTS", {})
    source = tmp_path / "source.py"
    source.write_text("from cad_for_ai import script\n", encoding="utf-8")
    target = tmp_path / "discovery"
    monkeypatch.setattr(paths, "cache_dir", lambda: target)
    assert op_module._lib_imports(source) == ("cad_for_ai.script",)
    first = target / "lib-imports.json"
    snapshot = first.read_bytes()

    target = tmp_path / "active"
    other = tmp_path / "other.py"
    other.write_text("import cad_for_ai.pipeline.regress\n", encoding="utf-8")
    assert op_module._lib_imports(other) == ("cad_for_ai.pipeline.regress",)
    assert first.read_bytes() == snapshot
    active = json.loads((target / "lib-imports.json").read_text(encoding="utf-8"))
    assert list(active["entries"].values()) == [["cad_for_ai.pipeline.regress"]]

    # Switching back also reads the earlier on-disk memo without parsing the source again.
    target = first.parent
    op_module._LIB_IMPORTS.clear()
    key = op_module._stat_key(source)
    assert key and op_module._persisted_imports(key) == ("cad_for_ai.script",)


def test_import_memo_switch_during_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A write cannot reuse the previous lookup's directory if the active cache changed during the AST scan."""
    from cad_for_ai.core import paths

    monkeypatch.setattr(op_module, "_PERSISTED", {})
    monkeypatch.setattr(op_module, "_LIB_IMPORTS", {})
    target = tmp_path / "lookup"
    monkeypatch.setattr(paths, "cache_dir", lambda: target)
    key = op_module._stat_key(Path(__file__))
    assert key and op_module._persisted_imports(key) is None
    target = tmp_path / "write"
    op_module._persist_imports(key, ())
    assert not (tmp_path / "lookup").exists()
    assert (target / "lib-imports.json").is_file()


def test_fixture_refs_are_keyed_by_their_module(ws: Workspace) -> None:
    """A fixture is an input whose definition is code: its key holds the digest of the module registering it
    (G1), so editing the fixture's code turns a hit into a miss."""
    key = _model_key("fixture:box:x_mm=10", _Resolved(), ws)
    head, _, digest = key.partition("#")
    assert head == "fixture:box:x_mm=10" and len(digest) == 16
    assert digest == code_digest("cad_for_ai.kernel.fixtures", "builtin")[:16]


def test_cache_status_probes_without_running(reg: Registry, ws: Workspace, tmp_path: Path) -> None:
    """execute.cache_status (PIPE-1): unknown for local ops and bad params, a miss before the run, a hit after it
    with the stored envelope; the probe runs nothing."""
    from cad_for_ai import call as cad_call

    path = tmp_path / "stewardrt.py"
    path.write_text(PLUGIN, encoding="utf-8")
    record = load_file(path)
    assert record.status == "ok", record.error
    params = {"model": "fixture:cube", "loads": [{"force_n": "-2 lbf"}]}
    assert cache_status("x.stewardrt.loads", params) == (False, None)
    first = cad_call("x.stewardrt.loads", **params)
    assert first.ok and first.result.data["force_n"] == pytest.approx(-2 * 4.4482216152605, rel=1e-12)
    assert first.meta["converted"] == ["loads[0].force_n: -2 lbf -> -8.896443"]
    hit, full = cache_status("x.stewardrt.loads", params)
    assert hit is True and full is not None and full["id"] == first.id
    again = cad_call("x.stewardrt.loads", **params)
    assert again.meta.get("cached") is True and again.meta["converted"] == first.meta["converted"]
    assert cache_status("x.stewardrt.loads", {"model": "fixture:cube", "lods": []}) == (None, None)
    assert cache_status("x.stewardrt.loads", params, CallOptions(cache=False)) == (None, None)


def test_ctx_knows_which_params_came_from_config_defaults(reg: Registry) -> None:
    """Ctx.defaulted names the parameters the config, session or pipeline defaults filled (4.13), so an op can tell
    a configured default from an explicit value (impl-check/C1)."""

    @op("measure.defaultfake", version="1.0.0", returns=R)
    def defaultfake(ctx: Ctx, model: MeshIn, material: ProfileRef = "material:pla") -> dict:
        """Report the defaulted names.

        Args:
            model: the solid.
            material: a material.
        """
        return {"n": 1, "note": ",".join(sorted(ctx.defaulted))}

    assert call("measure.defaultfake", model="fixture:cube").data["note"] == "material"
    assert call("measure.defaultfake", model="fixture:cube", material="material:pla").data["note"] == ""


def test_metal_and_mjf_printers_validate() -> None:
    """The printer kind's process takes mjf and dmls besides fdm, sla and sls (impl-check/C2), so reserved
    check.dmls and check.mjf providers can ship profiles."""
    with profile("printer", "dmls_steward", {"process": "dmls", "layer_mm": 0.03}) as ref:
        assert ref == "printer:dmls_steward"
    with profile("printer", "mjf_steward", {"process": "mjf", "layer_mm": 0.08}) as ref:
        assert ref == "printer:mjf_steward"


def test_produces_any_gets_feature_and_save_as(reg: Registry, ws: Workspace) -> None:
    """produces="any" (an op returning the kind it gets) is a producing op: save_as names its out model."""

    @op("measure.anyfake", version="1.0.0", produces="any", returns=R)
    def anyfake(ctx: Ctx, model: MeshIn) -> Result:
        """Return the input.

        Args:
            model: the solid.
        """
        return Result(data={"n": 1}, models={"out": ctx.load(model)})

    from cad_for_ai import call as cad_call

    env = cad_call("measure.anyfake", model="fixture:cube", save_as="kept")
    assert env.ok and env.models["out"] == "kept@v1"


@pytest.mark.brep
def test_crosscheck_compares_exact_counts_and_skips_kernel_specific_ones(reg: Registry) -> None:
    """Metric.crosscheck (fix-measure-a/C1): True compares a count with band 0 exactly (a mismatch warns), False
    never compares a metric even with a band, None keeps the rule "compare within a positive band"."""
    from cad_for_ai import call as cad_call

    returns = {
        "same_count": Metric("count", "agrees on both kernels", crosscheck=True),
        "kind_count": Metric("count", "differs by kernel", crosscheck=True),
        "loose_count": Metric("count", "differs by kernel, default rule"),
        "edges_mm": Metric("mm", "differs by kernel, never compared", crosscheck=False),
    }

    @op("measure.crossfake", version="1.0.0", accepts=("brep", "mesh"), returns=returns)
    def crossfake(ctx: Ctx, model: SolidIn) -> Result:
        """Counts that agree and differ between kernels.

        Args:
            model: the solid.
        """
        brep = ctx.load(model).kind == "brep"
        data = {"same_count": 1, "kind_count": 1 if brep else 2, "loose_count": 1 if brep else 5}
        return Result(data={**data, "edges_mm": 0.0 if brep else 100.0}, accuracy={"abs_count": 0, "abs_mm": 1.0})

    env = cad_call("measure.crossfake", model="fixture:cube:kernel=brep", crosscheck=True)
    assert env.ok, env.error
    warned = [w for w in env.warn if w["code"] == "W_CROSSCHECK_MISMATCH"]
    assert len(warned) == 1 and warned[0]["metrics"] == ["kind_count"]
