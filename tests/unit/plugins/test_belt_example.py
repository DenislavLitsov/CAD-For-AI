"""The 5-minute path of section 7.7 end to end, through the public commands only: `cadforai plugin new x.belt.length
--kind calc` generates the skeleton, the agent writes the body of section 7.7, `cadforai describe` and `cadforai
plugin test` pass, and the op is callable from the CLI, from a pipeline (`cadforai run`, design.run of WP-pipeline)
and from MCP (`cadforai serve mcp` over stdio, cad_call of WP-agent).

Integration: the pipeline and MCP steps need WP-pipeline and WP-agent; the file runs after the merge.

Expected values (open belt on pulleys d1 = 20, d2 = 40 at centre distance C = 100; phi = asin((d2 - d1) / 2C)):
L = 2 C cos(phi) + pi (d1 + d2) / 2 + phi (d2 - d1) = 295.2486 mm, wrap on the small pulley 180 - 2 phi = 168.5217
deg. Equal pulleys d = 50, C = 100: L = 2 C + pi d = 357.0796 mm. Envelopes round by unit suffix (section 4.2
envelope steps: mm 0.001, deg 0.01), so a printed value is within half a step of the exact one; pipeline assertions
see full precision.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

BODY = '''"""x.belt.length: open-belt length (the body an agent writes into the generated skeleton, section 7.7)."""

from __future__ import annotations

import math

from cad_for_ai.plugin import CadError, Metric, PosLength, op


@op(
    "x.belt.length",
    version="0.1.0",
    cost="instant",
    stability="beta",
    domain="Analytic calculators",
    returns={
        "length_mm": Metric("mm", "pitch length of the open belt"),
        "wrap_small_deg": Metric("deg", "wrap angle on the smaller pulley"),
    },
    examples=[
        {
            "params": {"d_small_mm": 20, "d_large_mm": 40, "center_mm": 100},
            "expect": {"length_mm": (295.2486, 1e-3), "wrap_small_deg": (168.5217, 1e-3)},
        }
    ],
)
def belt_length(d_small_mm: PosLength, d_large_mm: PosLength, center_mm: PosLength) -> dict:
    """Open-belt pitch length from two pulley pitch diameters and their centre distance.

    Args:
        d_small_mm: pitch diameter of the smaller pulley.
        d_large_mm: pitch diameter of the larger pulley.
        center_mm: distance between the pulley axes.
    """
    if center_mm <= abs(d_large_mm - d_small_mm) / 2:
        raise CadError(
            "E_PARAM_RANGE",
            "pulleys overlap",
            "make center_mm > (d_large_mm - d_small_mm) / 2",
            param="center_mm",
            retry={"center_mm": d_large_mm},
        )
    phi = math.asin((d_large_mm - d_small_mm) / (2 * center_mm))
    return {
        "length_mm": 2 * center_mm * math.cos(phi) + math.pi * (d_large_mm + d_small_mm) / 2
        + phi * (d_large_mm - d_small_mm),
        "wrap_small_deg": 180 - 2 * math.degrees(phi),
    }
'''

TESTS = '''"""Tests of x.belt.length (the plugin loader skips this file; pytest collects it)."""

from __future__ import annotations

from cad_for_ai.testing import approx, call


def test_equal_pulleys() -> None:
    """Equal pulleys d = 50 at C = 100: L = 2 C + pi d = 357.0796 mm, wrap 180 deg."""
    res = call("x.belt.length", d_small_mm=50, d_large_mm=50, center_mm=100)
    assert res.data["length_mm"] == approx(357.0796, abs=1e-3)
    assert res.data["wrap_small_deg"] == approx(180.0)
'''

PARAMS = {"d_small_mm": 20, "d_large_mm": 40, "center_mm": 100}
LENGTH_MM = 2 * 100 * math.cos(math.asin(0.1)) + math.pi * 60 / 2 + math.asin(0.1) * 20  # 295.2486
WRAP_DEG = 180 - 2 * math.degrees(math.asin(0.1))  # 168.5217
HALF_STEP = {"length_mm": 0.0005 + 1e-12, "wrap_small_deg": 0.005 + 1e-12}  # envelope steps mm 0.001, deg 0.01


def _assert_belt(data: dict[str, Any]) -> None:
    assert abs(LENGTH_MM - 295.2486) < 1e-4 and abs(WRAP_DEG - 168.5217) < 1e-4
    assert data["length_mm"] == pytest.approx(LENGTH_MM, abs=HALF_STEP["length_mm"])
    assert data["wrap_small_deg"] == pytest.approx(WRAP_DEG, abs=HALF_STEP["wrap_small_deg"])


def _env(root: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update(CADFORAI_WORKSPACE=root.as_posix(), PYTHONIOENCODING="utf-8", CADFORAI_MAX_WORKERS="2")
    return env


def _cli(root: Path, *argv: str, timeout_s: float = 600) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, "-m", "cad_for_ai", *argv],
        cwd=root,
        env=_env(root),
        capture_output=True,
        timeout=timeout_s,
        check=False,
    )
    return done.returncode, done.stdout.decode("utf-8", "replace")


def _last_json(out: str) -> dict[str, Any]:
    return json.loads(out.strip().splitlines()[-1])


@pytest.fixture
def belt_ws(tmp_path: Path) -> Path:
    """A workspace where the scaffold was generated and the agent wrote the body and its test."""
    root = tmp_path / "ws"
    root.mkdir()
    code, out = _cli(root, "plugin", "new", "x.belt.length", "--kind", "calc")
    assert code == 0, out
    assert _last_json(out)["files"] == ["cadforai_plugins/belt.py", "cadforai_plugins/test_belt.py"]
    (root / "cadforai_plugins" / "belt.py").write_text(BODY, encoding="utf-8")
    (root / "cadforai_plugins" / "test_belt.py").write_text(TESTS, encoding="utf-8")
    return root


def test_generated_tested_and_called_from_the_cli(belt_ws: Path) -> None:
    """describe and the signature line come from the type hints; plugin test passes (kit and the plugin's own
    test); the call returns L 295.2486 mm and wrap 168.5217 deg (to the envelope step)."""
    code, out = _cli(belt_ws, "describe", "x.belt.length")
    assert code == 0 and "d_small_mm  float mm >0" in out and "length_mm wrap_small_deg" in out, out
    code, out = _cli(belt_ws, "ops", "belt", "pulley")
    assert code == 0 and "x.belt.length(d_small_mm, d_large_mm, center_mm)" in out, out
    code, out = _cli(belt_ws, "plugin", "test", "cadforai_plugins/belt.py")
    report = _last_json(out)
    assert code == 0 and report["ok"] and report["tests"]["exit"] == 0, out
    code, out = _cli(belt_ws, "x.belt.length", *(f"{k}={v}" for k, v in PARAMS.items()))
    env = _last_json(out)
    assert code == 0 and env["ok"], out
    _assert_belt(env["data"])


def test_called_from_a_pipeline(belt_ws: Path) -> None:
    """A pipeline step runs the plugin op and its assertions hold (design.run through `cadforai run`)."""
    pipeline = {
        "cadforai": 1,
        "name": "belt_check",
        "steps": {
            "belt": {
                "op": "x.belt.length",
                "with": PARAMS,
                "assert": ["within(length_mm, 295.2486, 0.001)", "within(wrap_small_deg, 168.5217, 0.001)"],
            }
        },
    }
    (belt_ws / "belt.cadforai.json").write_text(json.dumps(pipeline), encoding="utf-8")
    code, out = _cli(belt_ws, "run", "belt.cadforai.json")
    env = _last_json(out)
    assert code == 0 and env["ok"] and env.get("verdict") in ("pass", None), out


@pytest.mark.mcp
def test_called_from_mcp(belt_ws: Path) -> None:
    """`cadforai serve mcp` (stdio) loads the workspace plugin; cad_call answers with the same numbers."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "cad_for_ai", "serve", "mcp"], env=_env(belt_ws), cwd=belt_ws.as_posix()
    )
    out: dict[str, Any] = {}

    async def main() -> None:
        async with Client(params, mode="legacy") as client:
            reply = await client.call_tool("cad_call", {"op": "x.belt.length", "params": PARAMS})
            out["env"] = json.loads(reply.content[0].text)

    anyio.run(main)
    env = out["env"]
    assert env["ok"], env
    _assert_belt(env["data"])
