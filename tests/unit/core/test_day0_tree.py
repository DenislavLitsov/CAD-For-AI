"""Day-0 package tree (WP-core): every WP-core module of ARCHITECTURE.md section 3 imports and exports what its
__all__ names, the op and lib package __init__ files are empty (section 3, rule 1), and importing cad_for_ai, the
plugin surface or a core CLI command in a fresh interpreter loads none of the heavy optional modules (section 2.2).
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

CORE = (
    "types",
    "units",
    "schema",
    "op",
    "registry",
    "search",
    "taxonomy",
    "execute",
    "ctx",
    "result",
    "render",
    "errors",
    "refs",
    "expr",
    "extensions",
    "tools",
    "schemas",
    "workspace",
    "paths",
    "cache",
    "config",
    "profiles",
    "resources",
    "doctor",
    "log",
    "stdio",
)
KERNEL = (
    "model",
    "names",
    "carry",
    "intents",
    "mesh",
    "surface",
    "pointcloud",
    "brep",
    "sheet",
    "sketch",
    "flat",
    "asm",
    "toolpath",
    "convert",
    "select",
    "sections",
    "bed",
    "fitting",
    "segment",
    "layers",
    "voxel",
    "guards",
    "stl",
    "fixtures",
)
RUNNER = ("cpu", "lease", "pool", "worker", "jobs")
CLI = ("main", "args", "format")
COMMANDS = ("call", "ops", "describe", "show", "ws", "config", "profile", "doctor")
OPS_NAMESPACES = (
    "io",
    "model",
    "sketch",
    "draw",
    "part",
    "sheet",
    "mesh",
    "sdf",
    "gen",
    "print",
    "asm",
    "calc",
    "std",
    "fit",
    "measure",
    "check",
    "slice",
    "gcode",
    "fe",
    "design",
    "report",
    "view",
    "meta",
    "ws",
    "planned",
)
LIB_AREAS = (
    "formats",
    "sketch",
    "draw",
    "part",
    "sheet",
    "meshops",
    "sdf",
    "pip",
    "vessel",
    "gen",
    "prep",
    "kin",
    "calc",
    "std",
    "fits",
    "rules2d",
    "measure",
    "printcheck",
    "heightmap",
    "slicers",
    "gcode",
    "fe",
    "intent",
    "view",
)

WP_CORE_MODULES = (
    "cad_for_ai",
    "cad_for_ai.__main__",
    "cad_for_ai.api",
    "cad_for_ai.plugin",
    "cad_for_ai.types",
    "cad_for_ai.core",
    *(f"cad_for_ai.core.{name}" for name in CORE),
    "cad_for_ai.kernel",
    *(f"cad_for_ai.kernel.{name}" for name in KERNEL),
    "cad_for_ai.runner",
    *(f"cad_for_ai.runner.{name}" for name in RUNNER),
    "cad_for_ai.plugins",
    "cad_for_ai.plugins.loader",
    "cad_for_ai.cli",
    *(f"cad_for_ai.cli.{name}" for name in CLI),
    "cad_for_ai.cli.commands",
    *(f"cad_for_ai.cli.commands.{name}" for name in COMMANDS),
    "cad_for_ai.testing",
    "cad_for_ai.testing.helpers",
)
EMPTY_PACKAGES = (
    "cad_for_ai.ops",
    *(f"cad_for_ai.ops.{name}" for name in OPS_NAMESPACES),
    "cad_for_ai.lib",
    *(f"cad_for_ai.lib.{name}" for name in LIB_AREAS),
)
# Imported only inside functions (section 2.2): never by `import cad_for_ai`, an op module or a CLI command module.
HEAVY = ("scipy", "shapely", "skimage", "trimesh", "networkx", "OCP", "build123d", "pyvista", "mcp", "yaml")


@pytest.mark.parametrize("name", WP_CORE_MODULES)
def test_wp_core_module_imports_and_exports(name: str) -> None:
    module = importlib.import_module(name)
    missing = [attr for attr in getattr(module, "__all__", ()) if not hasattr(module, attr)]
    assert missing == []


@pytest.mark.parametrize("name", EMPTY_PACKAGES)
def test_op_and_lib_package_init_files_are_empty(name: str) -> None:
    module = importlib.import_module(name)
    assert module.__file__ is not None
    assert Path(module.__file__).name == "__init__.py"
    assert Path(module.__file__).read_bytes() == b""


def _heavy_modules_after(statement: str) -> list[str]:
    """Run `statement` in a fresh isolated interpreter and return the heavy top-level modules it loaded."""
    code = (
        "import json, sys\n"
        f"{statement}\n"
        f"heavy = set({HEAVY!r})\n"
        "print(json.dumps(sorted({name.split('.')[0] for name in sys.modules} & heavy)))\n"
    )
    proc = subprocess.run([sys.executable, "-I", "-c", code], check=False, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_import_cad_for_ai_loads_no_heavy_module() -> None:
    assert _heavy_modules_after("import cad_for_ai") == []


@pytest.mark.parametrize(
    "name", ("cad_for_ai.plugin", "cad_for_ai.api", *(f"cad_for_ai.cli.commands.{name}" for name in COMMANDS))
)
def test_plugin_surface_and_core_commands_load_no_heavy_module(name: str) -> None:
    assert _heavy_modules_after(f"import {name}") == []


def test_version_and_api_version() -> None:
    import cad_for_ai

    assert isinstance(cad_for_ai.__version__, str)
    assert cad_for_ai.__version__ != ""
    assert cad_for_ai.API_VERSION == "1"


def test_ops_attribute_stays_the_proxy_after_op_package_imports() -> None:
    """cad_for_ai.ops is the OpsProxy of section 4.1 although an op package of the same name exists."""
    import cad_for_ai
    from cad_for_ai.api import OpsProxy

    importlib.import_module("cad_for_ai.ops.measure")
    assert isinstance(cad_for_ai.ops, OpsProxy)
    assert sys.modules["cad_for_ai.ops"].__name__ == "cad_for_ai.ops"
