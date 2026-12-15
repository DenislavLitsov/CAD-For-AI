"""Local slicing of a viewer-generated STL using the engine's guarded slice.run operation."""

from __future__ import annotations

import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from cad_for_ai import call
from cad_for_ai.core.config import overlay
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import in_process
from cad_for_ai.core.resources import package_data_dir
from cad_for_ai.core.workspace import PROFILES_DIR
from cad_for_ai.lib.slicers.orca import OrcaAdapter
from cad_for_ai.lib.slicers.prusa import PrusaAdapter
from cad_for_ai.viewer.worker import MAX_FILE

_SLICERS = {"orca": ("OrcaSlicer", OrcaAdapter), "prusa": ("PrusaSlicer", PrusaAdapter)}


def _installed(slicer: str) -> Path | None:
    # A model folder can contain a similarly named program or a cadforai.json
    # specifying a wrapper. Never search the working directory, PATH or project.
    for location in _SLICERS[slicer][1].install_paths:
        path = Path(os.path.expandvars(location))
        if path.is_absolute() and path.is_file() and (os.name == "nt" or os.access(path, os.X_OK)):
            return path
    return None


def available_slicers() -> list[dict[str, Any]]:
    """List supported applications without starting the live probe in slice.detect."""
    return [
        {"id": key, "name": label, "available": _installed(key) is not None} for key, (label, _) in _SLICERS.items()
    ]


def _positive(value: Any) -> float | int | None:
    # slice.run reports 0 if a time/filament estimate was unavailable.
    return value if type(value) in (float, int) and math.isfinite(value) and value > 0 else None


def slice_stl(source: Path, destination: Path, slicer: str) -> dict[str, Any]:
    """Create one local G-code preview, with no user presets, printer connection or project writes.

    Both paths come from the viewer worker. Only the slicer ID comes from the client.
    The operation centers the mesh in XY, puts the lowest point on the bed and checks the
    resulting toolpath before this function makes it available for download.
    """
    if not isinstance(slicer, str) or slicer not in _SLICERS:
        raise ValueError("Choose OrcaSlicer or PrusaSlicer.")
    if source.suffix != ".stl" or source.is_symlink() or not source.is_file():
        raise ValueError("Expected a generated STL file.")
    if destination.suffix != ".gcode" or destination.exists() or destination.is_symlink():
        raise ValueError("Expected a new G-code destination.")
    exe = _installed(slicer)
    if exe is None:
        raise CadError(
            "E_TOOL_MISSING",
            f"{_SLICERS[slicer][0]} was not found in its standard installation folder.",
            "Install the slicer there or export the model and open it in your slicer.",
        )
    with tempfile.TemporaryDirectory(dir=source.parent) as temp:
        root = Path(temp)
        shutil.copyfile(source, root / "part.stl")
        # Pin the reviewed package defaults even when the user has profiles with
        # the same IDs. A fresh workspace also excludes any imported sidecars.
        vendor = _SLICERS[slicer][1].vendor_profile
        for preset in ("printer/fdm_generic_0.4.json", "material/pla.json", f"slicer/{vendor}.json"):
            target = root / PROFILES_DIR / preset
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package_data_dir() / "profiles" / preset, target)
        settings = {
            "settings": {"allow_plugins": False, "allow_scripts": False, "unitless_files": "mm"},
            "tools": {slicer: {"exe": str(exe), "args": []}},
        }
        with in_process(), overlay(settings):
            # The worker always exports millimeters. An original unitless upload may still
            # have its own warning, but this intermediate mesh has a known scale.
            opened = call(
                "io.read", path="part.stl", units="mm", format="stl", save_as="placed", workspace=root, cache=False
            )
            opened.unwrap()
            reply = call(
                "slice.run",
                workspace=root,
                cache=False,
                model=opened.models["out"],
                slicer=slicer,
                printer="printer:fdm_generic_0.4",
                material="material:pla",
                process=None,
                overrides={},
                zones="none",
                rotate_deg=0,
                at_mm=None,
                runs=1,
                compare_to="none",
                slicer_timeout_s=360,
                timeout_s=480,
            )
        result = reply.unwrap()
        if reply.verdict in ("fail", "incomplete"):
            raise CadError("E_TOOL_SUSPECT", "The slice failed verification.", "Inspect the model in your slicer.")
        path = root / result.files["gcode"]
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
            raise CadError("E_TOOL_NO_OUTPUT", "No G-code was returned.", "Check the slicer installation.")
        size = path.stat().st_size
        if not size:
            raise CadError("E_TOOL_NO_OUTPUT", "The slicer returned empty G-code.", "Check the model geometry.")
        if size > MAX_FILE:
            raise CadError("E_TOO_LARGE", "The G-code exceeds 512 MiB.", "Slice a smaller part.")
        with path.open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        return {
            "slicer": slicer,
            "version": result.data.get("slicer_version"),
            "layers": _positive(result.data.get("layers")),
            "time_s": _positive(result.data.get("time_s")),
            "filament_g": _positive(result.data.get("filament_g")),
            "warnings": [warning["code"] for warning in (*opened.warn, *reply.warn)],
        }
