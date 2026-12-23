"""An MCP client that sends the first tool calls of a session together gets the answers of the same calls sent alone."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]

# `cadforai serve mcp` in a process where the modules whose names start with an argument take a moment to load, as on a
# busy computer: the calls meet inside the imports.
SERVER = textwrap.dedent(
    """
    import sys, time

    class Slow:
        def find_spec(self, name, path=None, target=None):
            if name.startswith(tuple(sys.argv[1:])):
                time.sleep(0.02)

    sys.meta_path.insert(0, Slow())
    from cad_for_ai.cli.main import main

    sys.exit(main(["serve", "mcp"]))
    """
)
CALLS = [
    ("mesh.primitive", {"shape": "box", "size_mm": [10, 10, 10], "save_as": "cube"}, "volume_mm3", 1000),
    ("part.primitive", {"shape": "box", "size_mm": [30, 20, 10], "save_as": "block"}, "volume_mm3", 6000),
    ("sketch.circle", {"r_mm": 5, "save_as": "disc"}, "area_mm2", 78.54),
]


@pytest.fixture(scope="module")
def env() -> dict[str, str]:
    pytest.importorskip("mcp")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    # The list of operations is built once per user and version. That build loads the kernel, so do it beforehand.
    subprocess.run([sys.executable, "-m", "cad_for_ai", "ops", "box"], check=True, capture_output=True, env=env)
    return env


def _session(folder: Path, env: dict[str, str], calls: list[tuple], *slow: str) -> list[dict]:
    """The replies of one new server to `calls` (operation, parameters, ...), written to its stdin in one go."""
    folder.mkdir(exist_ok=True)
    env = {**env, "CADFORAI_WORKSPACE": folder.as_posix()}
    command = [sys.executable, "-c", SERVER, *slow]
    server = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    guard = threading.Timer(120, server.kill)
    guard.start()

    def send(*messages: dict) -> None:
        server.stdin.write(b"".join(json.dumps({"jsonrpc": "2.0", **m}).encode() + b"\n" for m in messages))
        server.stdin.flush()

    def answers(count: int) -> dict[int, dict]:
        found: dict[int, dict] = {}
        while len(found) < count:
            message = json.loads(server.stdout.readline())
            if "id" in message:
                found[message["id"]] = message["result"]
        return found

    try:
        hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        send({"id": 0, "method": "initialize", "params": hello})
        answers(1)
        arguments = [{"op": op, "params": params, "wait_s": 100} for op, params, *_ in calls]
        send(
            {"method": "notifications/initialized", "params": {}},
            *[
                {"id": i, "method": "tools/call", "params": {"name": "cad_call", "arguments": args}}
                for i, args in enumerate(arguments, 1)
            ],
        )
        return [json.loads(reply["content"][0]["text"]) for _, reply in sorted(answers(len(calls)).items())]
    finally:
        guard.cancel()
        server.stdin.close()
        server.wait(timeout=30)
        server.stdout.close()


def test_first_tool_calls_sent_together(tmp_path: Path, env: dict[str, str]) -> None:
    for number in range(3):
        replies = _session(tmp_path / f"session{number}", env, CALLS, "cad_for_ai.kernel.")
        for (op, _, metric, value), reply in zip(CALLS, replies):
            assert reply["ok"], (number, op, reply)
            assert reply["data"][metric] == value, (number, op, reply)


def _rounded_box(a: float, b: float, c: float, r: float) -> float:
    """The volume of a box whose edges are all rounded: the inner box, a slab on each face, the edges and corners."""
    a, b, c = a - 2 * r, b - 2 * r, c - 2 * r
    return a * b * c + 2 * r * (a * b + b * c + c * a) + math.pi * r**2 * (a + b + c) + 4 / 3 * math.pi * r**3


FILLET = ("part.fillet", {"model": "plate", "edges": "all", "radius_mm": 1}, "volume_mm3", _rounded_box(60, 40, 8, 1))
# Calls whose outside packages have parts in common. Of pyvista and build123d that is IPython.
PAIRS = {
    "build123d": [
        FILLET,
        ("std.screw", {"standard": "ISO4762", "size": "M4", "length_mm": 16}, "overall_length_mm", 4 + 16),
    ],
    "pyvista": [("view.render", {"model": "plate", "size_px": 64}, "views", ["iso"]), FILLET],
    "scipy": [
        (
            "sketch.create",
            {
                "entities": [{"type": "circle", "c": [0, 0], "r": 4}],
                "constraints": [{"type": "radius", "refs": ["e0"], "value_mm": 5}],
            },
            "area_mm2",
            math.pi * 5**2,
        ),
        ("check.fdm", {"model": "fixture:t_bar"}, "islands", 1),
    ],
    "shapely": [
        ("draw.section", {"model": "fixture:box", "plane": "xz"}, "area_mm2", 10 * 30),
        (
            "sketch.offset",
            {"sketch": "fixture:sketch_rect", "distance_mm": 2},
            "area_mm2",
            20 * 40 + 2 * (20 + 40) * 2 + math.pi * 2**2,
        ),
    ],
}


@pytest.fixture(scope="module")
def plate(env: dict[str, str], tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project with a plate of 60 x 40 x 8 mm that an earlier session has saved."""
    folder = tmp_path_factory.mktemp("project")
    box = ("part.primitive", {"shape": "box", "size_mm": [60, 40, 8], "save_as": "plate"})
    (reply,) = _session(folder, env, [box])
    assert reply["data"]["volume_mm3"] == 60 * 40 * 8
    return folder


@pytest.mark.parametrize("package", PAIRS)
def test_first_calls_that_need_the_same_packages(
    package: str, env: dict[str, str], tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """The first two calls of a session both load the outside package (or both load one that it needs), whose modules
    import each other. Neither fails, and nothing advises to reinstall a package that is fine."""
    folder = tmp_path / "project"
    if package in ("build123d", "pyvista"):
        if not all(importlib.util.find_spec(name) for name in ("build123d", package)):
            pytest.skip(f"needs {package}")
        shutil.copytree(request.getfixturevalue("plate"), folder, ignore=shutil.ignore_patterns("*.lock"))
    replies = _session(folder, env, PAIRS[package], "build123d.", "IPython", "scipy.linalg", "shapely")
    for (op, _, metric, value), reply in zip(PAIRS[package], replies):
        assert reply["ok"], (op, reply["error"])
        assert reply["data"][metric] == (value if isinstance(value, list) else pytest.approx(value, rel=1e-5)), op
