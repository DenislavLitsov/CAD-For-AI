"""Lazy imports (section 2.2) of every WP-agent module: importing the MCP and warm-server modules, the serve and
daemon command modules, the view/meta/ws op modules and lib/view loads none of the heavy libraries (mcp, yaml,
pyvista, scipy, ...); a fresh interpreter checks sys.modules afterwards."""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap

MODULES = (
    "cad_for_ai.serve.session",
    "cad_for_ai.serve.jsonl",
    "cad_for_ai.serve.daemon",
    "cad_for_ai.serve.client",
    "cad_for_ai.serve.keyfile",
    "cad_for_ai.mcp.server",
    "cad_for_ai.mcp.compat",
    "cad_for_ai.mcp.instructions",
    "cad_for_ai.mcp.prompts",
    "cad_for_ai.mcp.resources",
    "cad_for_ai.cli.commands.serve",
    "cad_for_ai.cli.commands.daemon",
    "cad_for_ai.ops.view.ascii",
    "cad_for_ai.ops.view.render",
    "cad_for_ai.ops.view.heatmap",
    "cad_for_ai.ops.meta.doctor",
    "cad_for_ai.ops.meta.units",
    "cad_for_ai.ops.meta.validation",
    "cad_for_ai.ops.ws.info",
    "cad_for_ai.ops.ws.models",
    "cad_for_ai.ops.ws.gc",
    "cad_for_ai.lib.view.ascii",
    "cad_for_ai.lib.view.render",
)
HEAVY = (
    "scipy",
    "shapely",
    "skimage",
    "trimesh",
    "networkx",
    "OCP",
    "build123d",
    "pyvista",
    "vtk",
    "mcp",
    "yaml",
    "ezdxf",
    "psutil",
)

PROBE = textwrap.dedent(
    """
    import importlib, json, sys
    for name in sys.argv[1].split(","):
        importlib.import_module(name)
    heavy = sys.argv[2].split(",")
    print(json.dumps(sorted({m.split(".")[0] for m in sys.modules} & set(heavy))))
    """
)


def test_agent_modules_import_no_heavy_module() -> None:
    """Every module of the package imports with the standard library, numpy, manifold3d and cad_for_ai only."""
    proc = subprocess.run(
        [sys.executable, "-c", PROBE, ",".join(MODULES), ",".join(HEAVY)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == []
