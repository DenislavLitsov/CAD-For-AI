"""Local slicing of a viewer-generated STL using the engine's guarded slice.run operation."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cad_for_ai import call
from cad_for_ai.core.config import overlay
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import in_process
from cad_for_ai.core.resources import package_data_dir
from cad_for_ai.core.workspace import PROFILES_DIR
from cad_for_ai.lib.slicers.orca import OrcaAdapter
from cad_for_ai.lib.slicers.prusa import PrusaAdapter
from cad_for_ai.viewer.jobs import SLICER_DIGEST, SLICER_ENV
from cad_for_ai.viewer.print_profiles import native_settings, slice_profiles, validate_profile
from cad_for_ai.viewer.worker import MAX_FILE

if TYPE_CHECKING:
    from cad_for_ai.kernel.asm import AsmModel

__all__ = ["available_slicers", "slice_profiles", "slice_stl", "validate_profile"]

_SLICERS = {"orca": ("OrcaSlicer", OrcaAdapter), "prusa": ("PrusaSlicer", PrusaAdapter)}


def _portable(slicer: str, raw: str) -> Path | None:
    """Only accept a literal executable selected by the person launching the viewer."""
    # The general tool resolver expands variables. Do not let a checked path
    # resolve to a different file there, or interpret a UNC/device path.
    if (
        not raw
        or raw != raw.strip()
        or raw.startswith(("//", "\\"))
        or any(ord(char) < 32 or char in '"%$' for char in raw)
    ):
        return None
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts:
        return None
    if os.name == "nt":
        import ctypes

        # Windows needs the console build of PrusaSlicer.
        expected = "orca-slicer.exe" if slicer == "orca" else "prusa-slicer-console.exe"
        if path.name.lower() != expected or len(path.drive) != 2 or ":" in raw[2:]:
            return None
        # A mapped network share also has a drive letter.
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            return None
    elif path.name not in _SLICERS[slicer][1].executables:
        return None
    try:
        if path.resolve(strict=True) != path or path.is_symlink() or not path.is_file():
            return None
        return path if os.name == "nt" or os.access(path, os.X_OK) else None
    except (OSError, RuntimeError, ValueError):
        return None


def _installed(slicer: str) -> Path | None:
    # A model folder can contain a similarly named program or a cadforai.json
    # specifying a wrapper. Never search the working directory, PATH or project.
    override = os.environ.get(SLICER_ENV[slicer])
    reviewed = os.environ.get(SLICER_DIGEST[slicer])
    if override is not None or reviewed is not None:
        # Never silently run another installation when the chosen one is invalid.
        path = _portable(slicer, override or "")
        if path is not None and reviewed is not None:
            if not re.fullmatch("[a-f0-9]{64}", reviewed):
                return None
            try:
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024**2), b""):
                        digest.update(block)
                if digest.hexdigest() != reviewed:
                    return None
            except OSError:
                return None
        return path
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


def probe_portable(slicer: str) -> dict:
    """Run the existing 10 mm cube probe for one reviewed local executable only."""
    exe = _installed(slicer)
    if exe is None or not os.environ.get(SLICER_ENV[slicer]) or not os.environ.get(SLICER_DIGEST[slicer]):
        raise CadError("E_TOOL_MISSING", "No verified local slicer selected.", "Review the application in Projects.")
    settings = {
        "settings": {"allow_plugins": False, "allow_scripts": False},
        "tools": {slicer: {"exe": str(exe), "args": []}},
    }
    with tempfile.TemporaryDirectory(prefix="cad-slicer-") as directory, in_process(), overlay(settings):
        root = Path(directory)
        for preset in (
            "printer/fdm_generic_0.4.json",
            "material/pla.json",
            f"slicer/{_SLICERS[slicer][1].vendor_profile}.json",
        ):
            target = root / PROFILES_DIR / preset
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package_data_dir() / "profiles" / preset, target)
        reply = call("slice.detect", workspace=root, cache=False, slicer=slicer)
        result = reply.unwrap()
        (row,) = result.data["slicers"]["rows"]
        warnings = [w["code"] for w in reply.warn]
        if (
            row[0] != slicer
            or not row[1]
            or Path(row[1]) != exe
            or not isinstance(row[2], str)
            or not re.fullmatch(r"[0-9][a-zA-Z0-9._+\-]{0,62}", row[2])
            or "W_SLICER_PROBE" in warnings
            or _installed(slicer) != exe
        ):
            raise CadError(
                "E_TOOL_FAILED", "The slicer could not confirm a version.", "Check the selected installation."
            )
        return {"ok": True, "slicer": slicer, "version": row[2], "warnings": warnings}


def _positive(value: Any) -> float | int | None:
    # slice.run reports 0 if a time/filament estimate was unavailable.
    return value if type(value) in (float, int) and math.isfinite(value) and value > 0 else None


def slice_stl(
    source: Path,
    destination: Path,
    slicer: str,
    profile: dict | None = None,
    *,
    plate: AsmModel | None = None,
    machine: dict | None = None,
) -> dict[str, Any]:
    """Create one local G-code preview, with no user presets, printer connection or project writes.

    Both paths come from the viewer worker. The client selects a slicer and bounded preview options.
    A saved print plate uses the original part matrices. A plain mesh is centered in XY.
    The independent fill check always opens the posed STL that will accompany the preview.
    """
    selected = validate_profile(slicer, profile if profile is not None else {}, machine=machine)
    if source.suffix != ".stl" or source.is_symlink() or not source.is_file():
        raise ValueError("Expected a generated STL file.")
    if destination.suffix != ".gcode" or destination.exists() or destination.is_symlink():
        raise ValueError("Expected a new G-code destination.")
    exe = _installed(slicer)
    if exe is None:
        if SLICER_ENV[slicer] in os.environ or SLICER_DIGEST[slicer] in os.environ:
            raise CadError(
                "E_TOOL_MISSING",
                f"The selected local {_SLICERS[slicer][0]} executable is unavailable.",
                f"Review Local slicers in Projects or check {SLICER_ENV[slicer]}, then reopen the viewer.",
            )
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
        # Copy the parent too so the 0.6 mm profile never inherits a user's settings.
        printer, material = selected["printer"], selected["material"]
        for preset in {
            "printer/fdm_generic_0.4.json",
            f"printer/{selected.get('base', printer)}.json",
            f"material/{material}.json",
            f"slicer/{vendor}.json",
        }:
            target = root / PROFILES_DIR / preset
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package_data_dir() / "profiles" / preset, target)
        if machine is not None:
            target = root / PROFILES_DIR / "printer" / (printer + ".json")
            target.write_text(json.dumps(machine, allow_nan=False), encoding="utf-8")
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
                model=plate if plate is not None else opened.models["out"],
                slicer=slicer,
                printer="printer:" + printer,
                material="material:" + material,
                process=None,
                overrides=native_settings(slicer, selected),
                zones="none",
                rotate_deg=0,
                at_mm=None,
                runs=1,
                compare_to="none",
                slicer_timeout_s=360,
                timeout_s=480,
            )
        if reply.error and reply.error.code == "E_SLICE_FILL_GUARD":
            # The engine names a file in the temporary workspace which is removed on return.
            raise CadError(
                reply.error.code,
                "Some layers fell below the predicted fill. The G-code preview was withheld.",
                "Check the selected infill and shell settings in your slicer.",
            )
        result = reply.unwrap()
        if reply.verdict in ("fail", "incomplete"):
            if lost := result.data.get("unprinted_mm3"):
                worst = next((f for f in reply.findings if f.code == "SLICE_NOT_PRINTED" and f.at), None)
                place = ""
                if worst is not None:
                    x, y, z = worst.at
                    place = f" Largest piece: x {x:.1f}, y {y:.1f}, z {z:.1f} mm; {worst.hint}."
                raise CadError(
                    "E_TOOL_SUSPECT",
                    f"The slicer left out {lost:.3g} mm3 of the model, so the G-code was withheld." + place,
                    "Follow the hint at this place, for example make the model thicker there, and slice it again.",
                )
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
        warnings = [warning["code"] for warning in (*opened.warn, *reply.warn)]
        warnings += sorted({f.code for f in reply.findings if f.sev == "warn"})
        if toolpath := reply.models.get("toolpath"):
            try:
                from cad_for_ai.viewer.toolpath_review import build_review

                with overlay(settings):
                    reviewed = build_review(root, opened.models["out"], toolpath, destination.parent / "review")
            except Exception:  # noqa: BLE001 - optional preview must not discard verified G-code
                reviewed = False
            if not reviewed:
                warnings.append("W_VIEW_PREVIEW_UNAVAILABLE")
        return {
            "slicer": slicer,
            **({"plate_parts": len(plate.parts)} if plate is not None else {}),
            "version": result.data.get("slicer_version"),
            "profile": selected,
            "config_hash": result.data.get("config_hash"),
            "layers": _positive(result.data.get("layers")),
            "time_s": _positive(result.data.get("time_s")),
            "filament_g": _positive(result.data.get("filament_g")),
            "warnings": warnings,
        }
