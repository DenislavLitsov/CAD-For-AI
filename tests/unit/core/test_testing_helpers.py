"""The testing helpers of section 12.2 beyond call and envelope basics: test calls run in-process also for heavy ops
(Result.raw kept, no pool), testing.profile overlays read like loaded profiles (dotted keys) and are validated
against the kind's schema (types and required keys), and case_context is the regression runner's per-case hook
(the core's fake ops for x.coretest.* cases)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import execute
from cad_for_ai.core.op import Metric, loading_origin, op
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.core.registry import Registry, active, use_registry
from cad_for_ai.core.result import Envelope, Result
from cad_for_ai.testing import FAKE_OP_PREFIX, call, case_context, envelope, profile


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


class _StandInPool:
    """Records what execute submits and answers with a fixed envelope (no process is started)."""

    def __init__(self) -> None:
        self.submitted: list[str] = []

    def submit(self, name: str, params: Any, opts: Any, on_progress: Any = None, **kwargs: Any) -> Future[Envelope]:
        self.submitted.append(name)
        fut: Future[Envelope] = Future()
        fut.set_result(Envelope(ok=True, op=name, id="r:0123abcd", data={"pid": 0}))
        return fut

    def cancel(self, fut: Any) -> None:
        pass


def _heavy_plugin_op() -> None:
    with loading_origin("dist:fakeheavy==1.0.0"):  # a worker could import it: heavy calls may go to the pool

        @op("x.fakeheavy.run", version="1.0.0", returns={"pid": Metric("count", "process id")}, cost="heavy")
        def run() -> Result:
            """Report the process that ran the op and keep raw samples.

            Args:
            """
            return Result(data={"pid": os.getpid()}, raw={"samples": [1.0, 2.0, 3.0]})


def test_test_calls_run_heavy_ops_in_process(reg: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    """12.2: testing.call and testing.envelope are in-process; cad.call of the same heavy op uses the pool."""
    pool = _StandInPool()
    monkeypatch.setattr("cad_for_ai.runner.pool.get_pool", lambda: pool)
    _heavy_plugin_op()
    result = call("x.fakeheavy.run")
    assert result.data["pid"] == os.getpid()
    assert result.raw == {"samples": [1.0, 2.0, 3.0]}  # Result.raw survives: nothing crossed a process
    assert envelope("x.fakeheavy.run")["data"] == {"pid": os.getpid()}
    assert pool.submitted == []
    pooled = cad.call("x.fakeheavy.run", cache=False)  # 4.4 step 7: heavy ops of cad.call go to a worker
    assert pooled.ok and pool.submitted == ["x.fakeheavy.run@1"]
    assert pooled.result is not None and pooled.result.raw == {}


def test_profile_overlays_read_dotted_keys_like_loaded_profiles() -> None:
    data = {"process": "fdm", "nozzle_mm": 0.4, "fit": {"pip_radial_mm": 0.35}}
    with profile("printer", "probe", data) as ref:
        found = load_profile(ref)
        assert found["fit.pip_radial_mm"] == 0.35
        assert found["fit"]["pip_radial_mm"] == 0.35
        assert found.get("fit.pip_radial_mm") == 0.35 and "fit.pip_radial_mm" in found
        assert found["nozzle_mm"] == 0.4
        with pytest.raises(CadError) as err:
            found["fit.sliding_mm"]
        assert err.value.code == "E_PROFILE_INVALID" and "fit.sliding_mm" in err.value.msg


@pytest.mark.parametrize(
    ("kind", "data", "fragment"),
    [
        ("material", {"density_g_cm3": "not a number"}, "density_g_cm3"),
        ("material", {"density_g_cm3": 1.24, "e_mpa": "soft"}, "e_mpa"),
        ("material", {"e_mpa": 100}, "density_g_cm3"),  # a required key
        ("printer", {"nozzle_mm": [0.4]}, "nozzle_mm"),
    ],
)
def test_profile_overlays_are_validated_against_the_kind(kind: str, data: dict, fragment: str) -> None:
    with pytest.raises(CadError) as err, profile(kind, "probe", data):
        pass
    assert err.value.code == "E_PROFILE_INVALID"
    assert fragment in err.value.msg


def test_profile_overlay_of_an_unknown_kind_is_refused() -> None:
    with pytest.raises(CadError) as err, profile("nokindlikethis", "probe", {}):
        pass
    assert err.value.code == "E_PROFILE_NOT_FOUND"


def test_partial_printer_profiles_need_no_process_keys() -> None:
    """Profile files of process fdm need every fdm key (PROCESS_KEYS); a test overlay passes only what the op reads."""
    with profile("printer", "partial", {"process": "fdm", "bed_mm": [220, 220, 250]}) as ref:
        assert load_profile(ref)["bed_mm"] == [220, 220, 250]


def test_case_context_activates_the_core_fake_ops_for_their_cases(reg: Registry) -> None:
    case = {"id": "R-core-0005", "op": "x.coretest.echo", "with": {"value_mm": 2.5, "label": "r:91ab03c4"}}
    assert case["op"].startswith(FAKE_OP_PREFIX)
    with case_context(case):
        env = execute(case["op"], case["with"])
    assert env.ok and env.data == {"length_mm": 2.5, "label": "r:91ab03c4"}
    with pytest.raises(CadError) as err:
        active().get("x.coretest.echo")  # gone after the block
    assert err.value.code == "E_OP_UNKNOWN"
    with case_context({"id": "R-io-0001", "op": "io.read"}):
        assert not active()._overrides  # other cases get nothing
