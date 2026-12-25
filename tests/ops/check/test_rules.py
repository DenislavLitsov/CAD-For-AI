"""Acceptance tests of check.rules (sections 7.5 and 8.15): a rule pack in the workspace, its ops stubbed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, stub_op

_PACK = {
    "rules": "test.basic",
    "version": "1.0.0",
    "source": "test pack",
    "checks": [
        {"id": "islands", "op": "check.fdm", "assert": "islands == 0", "sev": "fail", "why": "no floating regions"},
        {"id": "overhang", "op": "check.fdm", "assert": "overhang_mm2 <= 10", "sev": "warn"},
        {"id": "mass", "op": "measure.mass", "with": {"material": "material:pla"}, "assert": "mass_g < 1"},
    ],
}


def _write_pack(ws: Any, name: str = "test.basic", pack: dict[str, Any] | None = None) -> None:
    folder = Path(ws.root) / "cadforai_profiles" / "rules"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(pack or _PACK), encoding="utf-8")


def test_pack_rules_pass_and_fail(ws: Any) -> None:
    """islands 0 == 0 passes; overhang 25 > 10 mm2 violates a warn rule (warn); mass 1.24 g >= 1 violates a fail rule:
    one failed rule, verdict fail. Negative control: the repaired values (overhang 5, mass 0.5) pass."""
    _write_pack(ws)
    with (
        stub_op("check.fdm", returns={"islands": 0, "overhang_mm2": 25.0}),
        stub_op("measure.mass", returns={"mass_g": 1.24}),
    ):
        res = call("check.rules", model="fixture:cube", pack="test.basic")
    rows = {r[0]: r for r in res.data["rules"]["rows"]}
    assert rows["islands"][1:] == ["pass", 0, 0]
    assert rows["overhang"][1] == "warn" and rows["overhang"][2] == 25.0
    assert rows["mass"][1] == "fail" and rows["mass"][2] == pytest.approx(1.24)
    assert res.data["failed"] == 1 and res.verdict == "fail"
    assert {c.id for c in res.checks} == {"rules.islands", "rules.overhang", "rules.mass"}
    with (
        stub_op("check.fdm", returns={"islands": 0, "overhang_mm2": 5.0}),
        stub_op("measure.mass", returns={"mass_g": 0.5}),
    ):
        assert call("check.rules", model="fixture:cube", pack="test.basic").verdict == "pass"


def test_rule_ops_run_once_with_profile(ws: Any) -> None:
    """Rules sharing an op and its params run it once; the model goes in as model and a printer profile under the
    profile's kind (printer)."""
    _write_pack(ws)
    with (
        stub_op("check.fdm", returns={"islands": 0, "overhang_mm2": 0.0}) as fdm,
        stub_op("measure.mass", returns={"mass_g": 0.1}) as mass,
    ):
        call("check.rules", model="fixture:cube", pack="test.basic", profile="printer:fdm_generic_0.4")
    assert len(fdm) == 1 and fdm[0]["model"] == "fixture:cube" and fdm[0]["printer"] == "printer:fdm_generic_0.4"
    assert len(mass) == 1 and mass[0]["material"] == "material:pla"


def test_unknown_pack(ws: Any) -> None:
    """An unknown pack is E_REF_NOT_FOUND; a pack that breaks rules-1 is E_SCHEMA_INVALID; a rule whose op fails is
    a failed rule."""
    with pytest.raises(CadError) as info:
        call("check.rules", model="fixture:cube", pack="no.such.pack")
    assert info.value.code == "E_REF_NOT_FOUND"
    _write_pack(ws, "broken", {"rules": "broken", "checks": [{"id": "x", "op": "check.fdm"}]})
    with pytest.raises(CadError) as info:
        call("check.rules", model="fixture:cube", pack="broken")
    assert info.value.code == "E_SCHEMA_INVALID"

    def boom(**params: Any) -> Any:
        raise CadError("E_MODEL_INVALID", "not a closed solid", "repair it")

    _write_pack(ws, "one", {"rules": "one", "checks": [{"id": "fdm", "op": "check.fdm", "assert": "islands == 0"}]})
    with stub_op("check.fdm", fn=boom):
        res = call("check.rules", model="fixture:cube", pack="one")
    assert res.data["rules"]["rows"][0][:3] == ["fdm", "fail", "E_MODEL_INVALID"] and res.verdict == "fail"


def test_a_rule_on_an_op_whose_step_did_not_run(ws: Any) -> None:
    """The op of a rule is made of steps, and one of them finds no model. The op answers all the same, so `ok` and "no
    findings" are true. The rule fails with the code of the step, also when it only warns; the one about the size, which
    another step has measured, is judged."""
    from cad_for_ai.plugins.loader import forget_file, load_file

    steps = {
        "lost": {"op": "measure.volume", "with": {"model": "covr"}},
        "size": {"op": "measure.volume", "with": {"model": "$inputs.model"}},
    }
    returns = {"size_mm3": {"from": "$size.data.volume_mm3"}, "lost_mm3": {"from": "$lost.data.volume_mm3"}}
    header = {"name": "x.rulekit.part", "version": "0.1.0", "summary": "Volume of a part"}
    doc = {"cadforai": 1, "op": header, "inputs": {"model": {"type": "ref"}}, "steps": steps, "returns": returns}
    path = Path(ws.root) / "rulekit.cadforai.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    asserts = {"runs": "ok", "clean": "len(findings) == 0", "small": "size_mm3 <= 2000", "large": "lost_mm3 != 0"}
    rules = [{"id": key, "op": "x.rulekit.part", "assert": src, "sev": "warn"} for key, src in asserts.items()]
    _write_pack(ws, "steps", {"rules": "steps", "checks": rules})
    assert load_file(path).status == "ok"
    try:
        res = call("check.rules", model="fixture:cube", pack="steps")
    finally:
        forget_file(path)
    rows = {row[0]: row[1:] for row in res.data["rules"]["rows"]}
    lost = ["fail", "E_REF_NOT_FOUND", "ok"]
    assert rows == {"runs": lost, "clean": lost, "small": ["pass", 1000, 2000], "large": lost}, rows
    assert res.verdict == "fail" and "covr" in str(next(c.why for c in res.checks if c.id == "rules.runs"))


def test_misspelt_metric_is_a_pack_error(ws: Any) -> None:
    """An assertion naming a metric its op does not return (volume_mm for measure.mass, which returns volume_mm3)
    is E_EXPR_INVALID naming the pack and the rule, with did_you_mean, before anything runs: it used to be a
    "fail" row whose check the runtime re-derived as warn (the rule's sev), with the reason never shown."""
    pack = {
        "rules": "typo",
        "checks": [{"id": "small", "op": "measure.mass", "assert": "volume_mm <= 900", "sev": "warn"}],
    }
    _write_pack(ws, "typo", pack)
    with (
        stub_op("measure.mass", returns={"volume_mm3": 1000.0, "mass_g": 1.24}) as calls,
        pytest.raises(CadError) as info,
    ):
        call("check.rules", model="fixture:cube", pack="typo")
    assert info.value.code == "E_EXPR_INVALID" and info.value.param == "pack"
    assert "rule small" in info.value.msg and "volume_mm3" in info.value.did_you_mean
    assert calls == []
