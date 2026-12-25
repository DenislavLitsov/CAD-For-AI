"""The execution path (section 4.4) in-process: default layers and exclusive groups (acceptance 8.1), name resolution,
reserved contracts and providers, coercion errors, the cooperative timeout, nested ctx.call, postconditions,
stubs and test overlays, multi-call distribution, requirements. Fake ops live in a temporary registry."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import pytest

from cad_for_ai import call, session
from cad_for_ai.core import execute as execute_mod
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.execute import CallOptions, execute, pipeline_defaults, set_session, split_multicall
from cad_for_ai.core.op import Case, Metric, interface, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import Density, Length, PosLength, ProfileRef, SolidIn
from cad_for_ai.testing import envelope, profile, stub_op, table

MASS = {"mass_g": Metric("g", "mass", priority=0), "density_g_cm3": Metric("g_cm3", "density used")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry
    set_session(None, {})


def _mass_op() -> None:
    @op("measure.fakemass", version="1.0.0", returns=MASS, exclusive=[("material", "density_g_cm3")])
    def fakemass(
        ctx: Ctx, model: SolidIn, material: ProfileRef | None = None, density_g_cm3: Density | None = None
    ) -> Result:
        """Mass of a 1 cm3 solid.

        Args:
            model: the solid.
            material: material profile.
            density_g_cm3: density instead of a material.
        """
        density = density_g_cm3 if density_g_cm3 is not None else ctx.profile(material)["density_g_cm3"]
        return Result(data={"mass_g": density, "density_g_cm3": density})


def test_session_default_is_not_applied_when_the_alternative_is_explicit(reg: Registry) -> None:
    _mass_op()
    with profile("material", "petg", {"density_g_cm3": 1.27}), profile("material", "pla", {"density_g_cm3": 1.24}):
        session(material="material:petg")
        env = call("measure.fakemass", model="fixture:cube")
        assert env.ok, env.error
        assert env.data["density_g_cm3"] == 1.27  # the session default applies
        env = call("measure.fakemass", model="fixture:cube", density_g_cm3=7.85)
        assert env.ok, env.error
        assert env.data["density_g_cm3"] == 7.85  # material is not filled from the session
        assert env.result.data["mass_g"] == 7.85
        env = call("measure.fakemass", model="fixture:cube", density_g_cm3=7.85, material="material:pla")
        assert not env.ok
        assert env.error.code == "E_PARAM_CONFLICT"
        assert set(env.error.allowed) == {"material", "density_g_cm3"}
        assert env.op == "measure.fakemass@1.0.0"


def test_default_layers(reg: Registry) -> None:
    """op defaults < config "defaults" (material:pla) < session < pipeline < explicit params."""
    _mass_op()
    with (
        profile("material", "pla", {"density_g_cm3": 1.24}),
        profile("material", "abs", {"density_g_cm3": 1.04}),
        profile("material", "petg", {"density_g_cm3": 1.27}),
    ):
        assert call("measure.fakemass", model="m").data["density_g_cm3"] == 1.24  # package config default
        session(material="material:petg")
        assert call("measure.fakemass", model="m").data["density_g_cm3"] == 1.27
        with pipeline_defaults({"material": "material:abs"}):
            assert call("measure.fakemass", model="m").data["density_g_cm3"] == 1.04
            env = call("measure.fakemass", model="m", material="material:pla")
            assert env.data["density_g_cm3"] == 1.24


def test_unknown_op_and_version(reg: Registry) -> None:
    _mass_op()
    env = call("measure.fakemas", model="m")
    assert env.error.code == "E_OP_UNKNOWN"
    assert env.error.did_you_mean == ("measure.fakemass",)
    assert env.op == "measure.fakemas"
    env = call("measure.fakemass@2", model="m")
    assert env.error.code == "E_OP_VERSION"
    assert call("measure.fakemass@1", model="m", density_g_cm3=1.0).ok


def _interface() -> None:
    @interface(
        "fe.fakemodal",
        version="1.0.0",
        returns={"freqs_hz": Metric("hz", "natural frequencies", "list")},
        acceptance=[Case(params={"model": "fixture:box"}, expect={"freqs_hz[0]": (417.8, 0.03)}, derivation="beam")],
    )
    def modal(model: SolidIn, n: int = 6) -> None:
        """Natural frequencies.

        Args:
            model: the solid.
            n: number of modes.
        """


def test_reserved_contract_gives_e_not_implemented(reg: Registry) -> None:
    _interface()
    row = reg.find("fe.fakemodal", planned=True)[0]
    assert not row.available and row.provider is None and "provider" in row.reason
    description = reg.describe(row.name)
    assert not description.as_dict()["available"] and description.reason == row.reason
    assert "unavailable" in description.text()
    env = call("fe.fakemodal", model="fixture:box")
    assert env.error.code == "E_NOT_IMPLEMENTED"
    assert env.error.fix.startswith("cadforai plugin new x.<you> --implements fe.fakemodal")


def test_interface_resolves_to_its_provider_or_conflicts(reg: Registry) -> None:
    _interface()

    def provider(name: str) -> None:
        @op(name, version="0.1.0", returns={"freqs_hz": Metric("hz", "f", "list")}, implements="fe.fakemodal")
        def impl(model: SolidIn, n: int = 6) -> dict:
            """Modal provider.

            Args:
                model: the solid.
                n: modes.
            """
            return {"freqs_hz": [float(n)]}

    provider("x.prova.modal")
    first = reg.manifest()["fe.fakemodal"]
    assert first.available and first.provider == "x.prova.modal" and first.reason is None
    assert "(provider: x.prova.modal)" in first.search_line()
    assert reg.describe(first.name).as_dict()["implements"] == first.name
    env = call("fe.fakemodal", model="m", n=2)
    assert env.ok
    assert env.op == "x.prova.modal@0.1.0"
    provider("x.provb.modal")
    conflict = reg.find("fe.fakemodal", planned=True)[0]
    assert not conflict.available and "E_OP_CONFLICT" in conflict.reason and conflict.provider is None
    env = call("fe.fakemodal", model="m")
    assert env.error.code == "E_OP_CONFLICT"
    reg.providers["fe.fakemodal"] = "x.provb.modal"
    chosen = reg.manifest()["fe.fakemodal"]
    assert chosen.available and chosen.provider == "x.provb.modal" and first.provider == "x.prova.modal"
    assert call("fe.fakemodal", model="m").op == "x.provb.modal@0.1.0"
    reg.providers["fe.fakemodal"] = "x.unrelated.fake"
    assert not reg.manifest()["fe.fakemodal"].available
    assert "x.unrelated.fake" in reg.manifest()["fe.fakemodal"].reason


def test_interface_resolves_to_its_single_available_provider(reg: Registry) -> None:
    """4.3: the registry resolves an interface to its single *available* provider; one with a missing requirement
    does not count. With none available, the provider's missing requirement is the error (E_TOOL_MISSING)."""
    _interface()

    def provider(name: str, requires: tuple[str, ...] = ()) -> None:
        @op(
            name,
            version="0.1.0",
            returns={"freqs_hz": Metric("hz", "f", "list")},
            implements="fe.fakemodal",
            requires=requires,
        )
        def impl(model: SolidIn, n: int = 6) -> dict:
            """Modal provider.

            Args:
                model: the solid.
                n: modes.
            """
            return {"freqs_hz": [float(n)]}

    provider("x.brokenfe.modal", requires=("tool:notinstalledfake",))
    broken = reg.manifest()["fe.fakemodal"]
    assert not broken.available and broken.provider == "x.brokenfe.modal"
    assert broken.requires == ("tool:notinstalledfake",)
    assert "notinstalledfake" in broken.reason
    assert reg.describe(broken.name).reason == broken.reason
    env = call("fe.fakemodal", model="m")
    assert env.error.code == "E_TOOL_MISSING"  # the only provider cannot run
    provider("x.okfe.modal")
    assert reg.manifest()["fe.fakemodal"].provider == "x.okfe.modal"
    reg.providers["fe.fakemodal"] = broken.provider
    assert reg.manifest()["fe.fakemodal"] == broken
    reg.providers.clear()
    env = call("fe.fakemodal", model="m", n=2)
    assert env.ok, env.error
    assert env.op == "x.okfe.modal@0.1.0"
    provider("x.otherfe.modal")
    env = call("fe.fakemodal", model="m")
    assert env.error.code == "E_OP_CONFLICT"
    assert "x.brokenfe.modal" not in env.error.msg  # only available providers conflict
    assert '"x.okfe.modal"' in env.error.fix  # and the suggested choice is one that runs


def test_cooperative_timeout_and_progress(reg: Registry) -> None:
    @op("calc.fakeslow", version="1.0.0", returns={"n": Metric("count", "steps")}, cost="instant")
    def slow(ctx: Ctx, steps: int = 1000) -> dict:
        """Loops with progress calls.

        Args:
            steps: number of steps.
        """
        for i in range(steps):
            time.sleep(0.01)
            ctx.progress(i / steps)
        return {"n": steps}

    t0 = time.perf_counter()
    env = execute("calc.fakeslow", {}, CallOptions(timeout_s=0.2))
    assert env.error.code == "E_TIMEOUT"
    assert time.perf_counter() - t0 < 2.0
    assert env.error.retry == {"timeout_s": 0.8}
    assert call("calc.fakeslow", steps=3).data == {"n": 3}


def test_nested_call_prefixes_errors_and_records_dependencies(reg: Registry) -> None:
    @op("calc.fakeinner", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
    def inner(ctx: Ctx, x_mm: PosLength = 1.0) -> dict:
        """Inner op.

        Args:
            x_mm: a length.
        """
        ctx.warn("W_ESTIMATE", "inner estimate")
        return {"x_mm": x_mm}

    @op("calc.fakeouter", version="1.0.0", returns={"y_mm": Metric("mm", "y")})
    def outer(ctx: Ctx, x_mm: Length = 1.0) -> dict:
        """Outer op.

        Args:
            x_mm: a length handed to the inner op.
        """
        nested = ctx.call("calc.fakeinner", x_mm=x_mm)
        assert "op:calc.fakeinner@1.0.0" in ctx.deps
        return {"y_mm": 2 * nested.data["x_mm"]}

    env = call("calc.fakeouter", x_mm="1 cm")
    assert env.ok
    assert env.data == {"y_mm": 20}
    assert [w["code"] for w in env.warn] == ["W_ESTIMATE"]
    assert env.summary.endswith("(estimate)")
    env = call("calc.fakeouter", x_mm=-1)
    assert env.error.code == "E_PARAM_RANGE"
    assert env.error.msg.startswith("calc.fakeinner: ")


def test_postconditions(reg: Registry) -> None:
    @op("calc.fakebad", version="1.0.0", returns={"a_mm": Metric("mm", "a"), "b": Metric("count", "b")})
    def bad(mode: Literal["undeclared", "nan", "boom", "none", "module"] = "nan") -> dict:
        """Misbehaving op.

        Args:
            mode: what goes wrong.
        """
        if mode == "undeclared":
            return {"a_mm": 1.0, "zzz": 1}
        if mode == "boom":
            raise ZeroDivisionError("division by zero")
        if mode == "none":
            return None  # type: ignore[return-value]
        if mode == "module":
            import cadforai_not_installed_module  # noqa: F401
        return {"a_mm": math.nan, "b": 1}

    env = call("calc.fakebad", mode="undeclared")
    assert env.error.code == "E_INTERNAL"
    assert "zzz" in env.error.msg
    env = call("calc.fakebad", mode="nan")
    assert env.ok
    assert env.data["a_mm"] is None
    assert [w["code"] for w in env.warn] == ["W_NONFINITE"]
    assert '"a_mm":null' in str(env)
    env = call("calc.fakebad", mode="boom")
    assert env.error.code == "E_INTERNAL"
    assert env.error.msg == "calc.fakebad: ZeroDivisionError: division by zero"
    assert "Traceback" not in str(env)
    assert call("calc.fakebad", mode="none").error.code == "E_INTERNAL"

    @op("mesh.fakebadmodel", version="1.0.0", returns={}, produces="mesh")
    def badmodel() -> Result:
        """Returns something that is not a model.

        Args:
        """
        return Result(models={"out": object()})

    env = call("mesh.fakebadmodel")
    assert env.error.code == "E_INTERNAL" and "as model 'out'" in env.error.msg
    env = call("calc.fakebad", mode="module")
    assert env.error.code == "E_DEP_MISSING"
    assert "cadforai_not_installed_module" in env.error.msg


def test_checks_get_status_margin_verdict_and_summary(reg: Registry) -> None:
    @op("asm.fakesweep", version="1.0.0", returns={"min_gap_mm": Metric("mm", "smallest gap", priority=0)})
    def sweep(min_gap_mm: PosLength = 0.35) -> Result:
        """A fake sweep.

        Args:
            min_gap_mm: required gap.
        """
        return Result(
            data={"min_gap_mm": 0.344},
            checks=[Check("asm.min_gap_mm", 0.344, min_gap_mm, ">=", unit="mm")],
            accuracy={"abs_mm": 0.01},
        )

    env = call("asm.fakesweep")
    assert env.verdict == "warn"
    assert env.checks[0].status == "near"
    assert env.checks[0].margin == pytest.approx(-0.006)
    assert env.summary == "WARN asm.min_gap_mm 0.344 mm (near, -0.006 mm)"
    assert '"rows":[["asm.min_gap_mm","near",0.344,0.35,-0.006]]' in str(env)
    env = call("asm.fakesweep", min_gap_mm=0.4)
    assert env.verdict == "fail"
    assert env.summary == "FAIL asm.min_gap_mm 0.344 mm < 0.4 mm"


def test_merged_findings_keep_the_worst_spot(reg: Registry) -> None:
    """Three spots 1 mm apart are one finding at the worst of them (the largest size), with count 3, the box of all
    three and their heights from the lowest to the highest. Volumes add up (2 + 7 + 3 mm3). Ratios do not: the size is
    that of the worst spot. The unit of a finding is that of its value, here a stress, and that of its size only when
    it has no value: such a volume adds up although the code declares a ratio."""
    register_finding("X_MERGETEST_VOLUME", unit="mm3", doc="a test volume")
    register_finding("X_MERGETEST_RATIO", unit="ratio", doc="a test ratio")

    @op("measure.fakespots", version="1.0.0", returns={"n": Metric("count", "spots")})
    def spots(code: str, unit: str | None, valued: bool) -> Result:
        """Three spots in a row, each 0.2 mm high.

        Args:
            code: finding code.
            unit: unit of the findings.
            valued: give each finding a value.
        """
        found = [
            Finding(code, "fail", (x, 0.0, 0.5 * x), size=s, value=x if valued else None, unit=unit, z_mm=(z, z + 0.2))
            for x, s, z in ((0, 2.00004, 0.4), (1, 7.00004, 0.9), (2, 3.00004, 1.4))
        ]
        return Result(data={"n": 3}, findings=found)

    cases = [
        ("X_MERGETEST_VOLUME", None, True, 12.0),
        ("X_MERGETEST_VOLUME", "ratio", True, 12.0),
        ("X_MERGETEST_RATIO", None, True, 7.0),
        ("X_MERGETEST_RATIO", "mpa", True, 7.0),
        ("X_MERGETEST_RATIO", "mm3", False, 12.0),
    ]
    for code, unit, valued, size in cases:
        res = call("measure.fakespots", code=code, unit=unit, valued=valued)
        (f,) = res.findings
        assert f.count == 3 and f.at == (1, 0, 0.5) and f.value == (1 if valued else None)
        assert f.size == pytest.approx(size, abs=1e-3), (code, unit)
        assert f.extent == (0, 0, 0, 2, 0, 1) and f.z_mm == pytest.approx((0.4, 1.6))
        assert envelope("measure.fakespots", code=code, unit=unit, valued=valued)["findings"]["top"][0]["size"] == size


def test_stub_op_answers_nested_calls_and_restores(reg: Registry) -> None:
    @op("std.fakehole", version="1.0.0", returns={"d_mm": Metric("mm", "drill")})
    def real_hole(size: str = "M3") -> dict:
        """Real op.

        Args:
            size: thread size.
        """
        return {"d_mm": 2.5}

    @op("print.fakeuser", version="1.0.0", returns={"d_mm": Metric("mm", "drill")})
    def user(ctx: Ctx) -> dict:
        """Calls another package's op.

        Args:
        """
        return {"d_mm": ctx.call("std.fakehole", size="M4").data["d_mm"]}

    with stub_op("std.fakehole", returns={"d_mm": 3.3}) as calls:
        assert call("print.fakeuser").data == {"d_mm": 3.3}
    assert calls == [{"size": "M4"}]
    assert call("print.fakeuser").data == {"d_mm": 2.5}
    with stub_op("std.nothere", fn=lambda **p: {"echo_mm": p["x_mm"]}) as calls2:
        env = call("std.nothere", x_mm=4)
        assert env.data == {"echo_mm": 4}
    assert calls2 == [{"x_mm": 4}]
    assert call("std.nothere").error.code == "E_OP_UNKNOWN"


def test_profile_and_table_overlays(reg: Registry) -> None:
    @op("std.fakelookup", version="1.0.0", returns={"pitch_mm": Metric("mm", "pitch"), "nozzle_mm": Metric("mm", "n")})
    def lookup(ctx: Ctx, size: str = "M3", printer: ProfileRef = "printer:fake_base") -> dict:
        """Reads a table row and a profile.

        Args:
            size: thread size.
            printer: printer profile.
        """
        row = ctx.table("fake_threads", size)
        return {"pitch_mm": row["pitch_mm"], "nozzle_mm": ctx.profile(printer)["nozzle_mm"]}

    rows = {"cols": ["size", "pitch_mm"], "rows": [["M3", 0.5], ["M4", 0.7]]}
    with table("fake_threads", rows), profile("printer", "fake_base", {"nozzle_mm": 0.4, "fit": {"press_mm": -0.05}}):
        with profile("printer", "fake_06", {"inherits": "fake_base", "nozzle_mm": 0.6}):
            env = call("std.fakelookup", size="M4", printer="printer:fake_06")
            assert env.data == {"pitch_mm": 0.7, "nozzle_mm": 0.6}
        env = call("std.fakelookup", size="M5")
        assert env.error.code == "E_REF_NOT_FOUND"
        assert env.error.did_you_mean == ("M3", "M4") or set(env.error.did_you_mean) <= {"M3", "M4"}


def test_split_multicall(reg: Registry) -> None:
    @op("measure.fakea", version="1.0.0", returns={"a_mm": Metric("mm", "a")})
    def a(model: SolidIn, limit_mm: Length = 1.0) -> dict:
        """A.

        Args:
            model: m.
            limit_mm: l.
        """
        return {"a_mm": limit_mm}

    @op("measure.fakeb", version="1.0.0", returns={"b_mm": Metric("mm", "b")})
    def b(model: SolidIn, top_k: int = 5) -> dict:
        """B.

        Args:
            model: m.
            top_k: k.
        """
        return {"b_mm": float(top_k)}

    parts = split_multicall(
        ["measure.fakea", "measure.fakeb"], {"model": "x.stl", "measure.fakeb.top_k": 3, "limit_mm": 2}
    )
    assert parts == [
        ("measure.fakea", {"model": "x.stl", "limit_mm": 2}),
        ("measure.fakeb", {"model": "x.stl", "top_k": 3}),
    ]
    with pytest.raises(CadError) as info:
        split_multicall(["measure.fakea", "measure.fakeb"], {"modle": "x"})
    assert info.value.code == "E_PARAM_UNKNOWN"
    assert info.value.did_you_mean == ("model",)
    with pytest.raises(CadError):
        split_multicall(["measure.fakea"], {"measure.fakea.top_k": 3})


def test_requirements_and_tools(reg: Registry) -> None:
    ctx = Ctx(op="calc.x")
    with pytest.raises(CadError) as info:
        ctx.require("tool:none")
    assert info.value.code == "E_TOOL_MISSING"
    with pytest.raises(CadError) as info:
        ctx.require("nonsense")
    assert info.value.code == "E_DEP_MISSING"


def test_feature_ids_and_injected_params(reg: Registry) -> None:
    @op("mesh.fakecube", version="1.0.0", returns={"which": Metric("count", "n")}, produces="mesh")
    def cube(ctx: Ctx, size_mm: PosLength = 10.0) -> dict:
        """A feature-producing op.

        Args:
            size_mm: size.
        """
        return {"which": 1 if ctx.feature == "fakecube1" else 2 if ctx.feature == "plate" else 0}

    assert call("mesh.fakecube").data == {"which": 1}
    assert call("mesh.fakecube", feature="plate").data == {"which": 2}
    assert call("mesh.fakecube", feature="Bad Name").error.code == "E_PARAM_TYPE"


def test_error_envelope_budget(reg: Registry) -> None:
    _mass_op()
    env = call("measure.fakemass", model="fixture:cube", densty_g_cm3=7.85)
    assert env.error.code == "E_PARAM_UNKNOWN"
    assert estimate_tokens(str(env)) <= 120


def test_execute_never_raises(reg: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("registry exploded")

    monkeypatch.setattr(reg, "get", broken)
    env = execute("measure.anything", {})
    assert not env.ok
    assert env.error.code == "E_INTERNAL"


def test_unexpected_failures_after_name_resolution_name_op_at_version(
    reg: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-CadError failure in steps 2-6 (here: step 5, ref resolution) is E_INTERNAL with a log, and the error
    envelope names the resolved op as op@version (4.7 "op": "check.fdm@1.0.0"), like every other error envelope."""
    _mass_op()

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("step 5 exploded")

    monkeypatch.setattr(execute_mod, "_resolve_refs", broken)
    env = execute("measure.fakemass", {"model": "fixture:cube", "density_g_cm3": 1.0})
    assert not env.ok and env.error.code == "E_INTERNAL"
    assert env.op == "measure.fakemass@1.0.0"
    assert env.error.log


def test_since_and_byte_identity(reg: Registry) -> None:
    @op("calc.fakeval", version="1.0.0", returns={"v_mm": Metric("mm", "value")})
    def val(v_mm: Length = 1.0) -> dict:
        """Echo.

        Args:
            v_mm: value.
        """
        return {"v_mm": v_mm}

    first = call("calc.fakeval", v_mm=1.0)
    again = call("calc.fakeval", v_mm=1.0)
    assert first.id == again.id
    assert first.to_json() == again.to_json()
    second = call("calc.fakeval", v_mm=2.0, since=first.id)
    assert '"changed":{"data.v_mm":[1,2]}' in str(second)
    same = call("calc.fakeval", v_mm=1.0, since=first.id)
    assert '"changed":{"unchanged":true}' in str(same)
    assert call("calc.fakeval", since="r:00000000").error.code == "E_REF_NOT_FOUND"
    fresh_a = call("calc.fakeval", cache=False)
    fresh_b = call("calc.fakeval", cache=False)
    assert fresh_a.id != fresh_b.id


def test_meta_ms_only_at_full_detail(reg: Registry) -> None:
    @op("calc.fakems", version="1.0.0", returns={"v_mm": Metric("mm", "value")})
    def ms(v_mm: Length = 1.0) -> dict:
        """Echo.

        Args:
            v_mm: value.
        """
        return {"v_mm": v_mm}

    env = call("calc.fakems")
    assert '"ms"' not in env.to_json("normal")
    assert '"ms":' in env.to_json("full")
    assert "_python_version" in dir(execute_mod)
