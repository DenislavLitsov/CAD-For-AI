"""Isolated geometry jobs for the local viewer. Only the engine controls input and output paths."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

FORMATS = {
    ".stl",
    ".step",
    ".stp",
    ".brep",
    ".iges",
    ".igs",
    ".3mf",
    ".ply",
    ".off",
    ".dxf",
    ".xyz",
    ".pts",
    ".obj",
    ".glb",
    ".gltf",
}
MAX_FILE = 512 * 1024 * 1024


class _PreviewSource:
    """Reuse one parsed source for its refinement, then release it even if the tab closes."""

    def __init__(self):
        self.lock = threading.Lock()
        self.timer: threading.Timer | None = None
        self.entry: tuple[str, Any, list] | None = None

    def put(self, key: str, model, warnings: list) -> None:
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self.entry = (key, model, warnings)
            self.timer = threading.Timer(30, self._expire)
            self.timer.daemon = True
            self.timer.start()

    def _expire(self):
        with self.lock:
            if threading.current_thread() is self.timer:
                self.entry = self.timer = None

    def take(self, key: str | None):
        with self.lock:
            previous = self.entry
            if self.timer:
                self.timer.cancel()
            self.entry = self.timer = None
        return previous[1:] if previous and previous[0] == key else None


_preview = _PreviewSource()


def _large_display(model) -> bool:
    if model.kind == "asm":
        return len(model.parts) >= 24
    if model.kind == "brep":
        return len(model.faces()) >= 128
    if model.kind == "mesh":
        return model.tris() > 750_000
    return model.kind == "surface" and len(model.tris) > 750_000


def _kinematics(model, job: str, args: dict) -> dict:
    from cad_for_ai.core.errors import CadError

    pose = args.get("pose", {})
    if model.kind != "asm":
        raise CadError("E_KERNEL_MISMATCH", "This model has no joints.", "Select a saved assembly.")
    if not isinstance(pose, dict):
        raise CadError("E_PARAM_TYPE", "Expected a pose object.", "Pass free joint names and values.")
    values = model.joint_values(pose)
    parts = sorted(model.parts)

    def matrices(placement):
        return [placement[part].ravel(order="F").tolist() for part in parts]

    if job == "pose":
        placed = model.pose(pose)
        return {
            "placements": {part: m.tolist() for part, m in placed.items()},
            "values": values,
            "parts": parts,
            "matrices": matrices(placed),
        }
    count = args.get("n")
    if type(count) is not int or not 2 <= count <= 721:
        raise CadError("E_PARAM_RANGE", "Invalid frame count.", "Choose 2 to 721 frames.")
    if len(parts) * count > 100_000:
        raise CadError("E_TOO_LARGE", "Motion contains too many placements.", "Use fewer frames.")
    joint = args.get("joint")
    if not isinstance(joint, str) or joint not in values:
        raise CadError("E_PARAM_UNKNOWN", "Unknown joint.", "Choose an assembly joint.", allowed=sorted(values))
    start = model.joint_values({**pose, joint: args["from"]})[joint]
    end = model.joint_values({**pose, joint: args["to"]})[joint]
    steps = [start + (end - start) * i / (count - 1) for i in range(count)]
    steps[-1] = end
    return {
        "parts": parts,
        "joint": joint,
        "unit": next(j.unit for j in model.coordinate_joints() if j.name == joint),
        "values": steps,
        "frames": [matrices(model.pose({**pose, joint: value})) for value in steps],
    }


def _standalone_copy(path: Path, target: Path) -> bool:
    """Keep uploaded geometry self-contained. No sibling files or network resource requests."""
    if target.suffix == ".obj":
        # A local material library is a separate file the user did not select.
        skipped = False
        with path.open("rb") as src, target.open("xb") as dest:
            for line in src:
                if line.lstrip().lower().startswith(b"mtllib"):
                    skipped = True
                    continue
                dest.write(line)
        return skipped
    shutil.copyfile(path, target)
    if target.suffix in (".gltf", ".glb"):
        from cad_for_ai.lib.formats.meshfmt import _gltf_json

        doc = _gltf_json(target)
        if not isinstance(doc, dict):
            raise ValueError("Invalid glTF document.")
        pending = [doc]
        while pending:
            node = pending.pop()
            if isinstance(node, dict):
                if "uri" in node and (not isinstance(node["uri"], str) or not node["uri"].startswith("data:")):
                    raise ValueError("Choose a self-contained glTF or GLB with embedded buffers and images.")
                pending.extend(node.values())
            elif isinstance(node, list):
                pending.extend(node)
    return False


def _import(path: Path, scratch: Path):
    from cad_for_ai import call

    if path.suffix.lower() not in FORMATS or not path.is_file() or path.stat().st_size > MAX_FILE:
        raise ValueError("Choose a supported local model smaller than 512 MiB.")
    # Import just this file under a generated name. The source folder may contain user scripts or presets.
    target = scratch / ("part" + path.suffix.lower())
    skipped_materials = _standalone_copy(path, target)
    env = call("io.read", path=str(target), workspace=scratch, cache=False)
    env.unwrap()
    warnings = [w["code"] for w in env.warn]
    if skipped_materials:
        warnings.append("W_VIEW_MATERIALS_SKIPPED")
    return env.model(), warnings


@lru_cache(maxsize=1)
def _note_history():
    from cad_for_ai.lib.viewer.store import DeletedNotes

    return DeletedNotes()


def dispatch(request: dict[str, Any]) -> dict[str, Any]:
    from cad_for_ai.core.workspace import Workspace, atomic_write

    job = request["job"]
    source_key = request.get("source_key") if job == "export" else None
    cached = _preview.take(source_key)
    ws = Workspace(request["root"])
    args = request.get("args", {})
    if job in {"plate/open", "plate/check", "plate/save"}:
        from cad_for_ai.viewer.plates import edit

        return edit(ws, job, args)
    if job == "views":
        from cad_for_ai.lib.viewer import views

        rev = args.pop("base_rev")
        return views.change(ws, args.pop("action"), args, base_rev=rev)
    if job in {"trash", "untrash", "remove-part"}:
        from cad_for_ai.viewer.removal import change

        return change(ws, job, args)
    if job in {"selection", "notes"}:
        from cad_for_ai.lib.viewer import store

        rev = args.pop("base_rev")
        if job == "notes":
            return store.update_notes(ws, args.pop("action"), args, base_rev=rev, undo=_note_history())
        return store.write_selection(ws, args, base_rev=rev)
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
        warnings = []
        if job == "sample":
            from cad_for_ai.core.registry import Registry, use_registry
            from cad_for_ai.viewer.samples import create_sample

            # A first launch has no catalog cache. The sample uses the same typed operations
            # as MCP, but does not need to discover unrelated CAD providers before it opens.
            modules = tuple(
                "cad_for_ai.ops." + name for name in ("mesh.primitive", "std.gear", "calc.gear_pair", "asm.create")
            )
            with use_registry(Registry(packages=modules, plugins=False, cache_dir=Path(temp))):
                return create_sample(ws, Path(temp))
        if job == "self-test":
            from importlib.util import find_spec

            from cad_for_ai.testing import fixture_model

            model, _ = (
                fixture_model("bracket", kernel="brep") if find_spec("build123d") else fixture_model("plate_holes")
            )
            job = "export"
        elif cached is not None:
            model, warnings = cached
        elif "file" in request:
            model, warnings = _import(Path(request["file"]), Path(temp))
            if job in ("measure", "section", "props", "surface-map") and model.version_hash() != args.get("expected"):
                from cad_for_ai.core.errors import CadError

                # The file can change after the HTTP thread checks its metadata
                # but before this worker reads the geometry.
                raise CadError("E_VIEW_STALE_REV", "The file changed.", "Reload the model before inspecting it.")
        else:
            model = ws.load_object(request["hash"])
        if job in ("download", "slice"):
            from cad_for_ai.viewer.printing import export_model as export_print

            output = Path(request["output"])
            scratch = Path(temp)
            if job == "slice":
                from cad_for_ai.kernel.plate import is_plate
                from cad_for_ai.viewer.slicing import slice_stl

                slicer = args.pop("slicer")
                profile = args.pop("profile", {})
                stl = scratch / "print.stl"
                mesh = export_print(model, {**args, "format": "stl"}, scratch, stl)
                plate = model if is_plate(model) and not args.get("part") else None
                report = slice_stl(stl, output, slicer, profile, plate=plate, machine=request.get("machine"))
                warnings.extend(mesh.get("warnings", []))
            else:
                report = export_print(model, args, scratch, output)
            report["warnings"] = list(dict.fromkeys([*warnings, *report.get("warnings", [])]))
            return report
        if job in ("import", "restore"):
            from cad_for_ai.core.errors import CadError

            name = request["name"]
            if model.version_hash() != request["expected"] or not ws.root.is_dir():
                raise CadError("E_VIEW_STALE_REV", "Model changed or moved.", "Reopen the project and check again.")
            with ws.lock():
                versions = ws.names().get(name, [])
                if job == "import" and versions:
                    raise CadError("E_VIEW_STALE_REV", "Model name already exists.", "Choose another name.")
                if job == "restore" and (not versions or versions[-1]["v"] != request["latest"]):
                    raise CadError("E_VIEW_STALE_REV", "A newer revision exists.", "Review the latest revision.")
                parent = versions[-1]["hash"] if versions else None
                saved = ws.save(model, name, op="viewer." + job, result=None, parent=parent)
            return {"model": name, "v": saved.version, "hash": saved.hash, "warnings": warnings}
        if job == "surface-map":
            from cad_for_ai.viewer.maps import inspect_map

            return inspect_map(model, args, Path(temp))
        if job in ("measure", "section"):
            from cad_for_ai.viewer.inspection import inspect_model

            return inspect_model(model, job, args, Path(temp))
        if job == "compare":
            from cad_for_ai import call
            from cad_for_ai.core.registry import Registry, use_registry

            earlier = ws.load_object(request["earlier"])
            with use_registry(Registry(packages=("cad_for_ai.ops.model.diff",), plugins=False, cache_dir=Path(temp))):
                result = call("model.diff", a=earlier, b=model, workspace=Path(temp), cache=False).unwrap()
            return {
                "earlier": request["earlier"],
                "current": request["hash"],
                "data": dict(result.data),
                "method": result.method,
                "accuracy": result.accuracy,
            }
        if job in ("pose", "motion"):
            return _kinematics(model, job, args)
        if job == "props":
            from dataclasses import asdict

            from cad_for_ai.core.refs import parse_entity_ref
            from cad_for_ai.kernel.select import select

            rows = []
            for ref in args["refs"]:
                parsed = parse_entity_ref(ref)
                if parsed.model is not None:
                    raise ValueError("Select features of the shown version only.")
                item = select(model, parsed.selector, qual=parsed.qual, one=True, pose=args.get("pose", {}))
                if item.kind == "face" and hasattr(item.model, "face_props"):
                    props = asdict(item.model.face_props(item.ids[0]))
                    if item.frame is not None:
                        for k in ("normal", "axis", "centroid_mm", "axis_point_mm"):
                            if props.get(k) is not None:
                                v = item.frame[:3, :3] @ props[k]
                                props[k] = (v + item.frame[:3, 3] if k.endswith("_mm") else v).tolist()
                else:
                    props = {"kind": item.kind, "names": list(item.names)}
                rows.append({"ref": ref, **props})
            return {"items": rows}
        if job != "export":
            raise ValueError("Unknown geometry job.")
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.viewer.display import export_model

        quality = request["q"]
        preview = bool(source_key and request.get("progressive") and _large_display(model))
        if preview:
            try:
                fast = hashlib.sha256(f"{quality}/preview/120000".encode()).hexdigest()[:8]
                glb, index = export_model(model, quality=fast, max_tris=120_000, preview=True)
            except CadError:
                # Some labelled geometry cannot fit the reduced triangle budget.
                preview = False
        if not preview:
            glb, index = export_model(model, quality=quality)
        if warnings:
            index["warn"] = [*index.get("warn", []), *warnings]
            # Identical surfaces can arrive with different units or material warnings.
            # They must not overwrite one another's immutable display index.
            identity = json.dumps([index["q"], index["warn"]]).encode()
            index["q"] = hashlib.sha256(identity).hexdigest()[:8]
        stem = Path(request["output"])
        atomic_write(stem.with_suffix(".glb"), glb)
        atomic_write(
            stem.with_suffix(".json"),
            json.dumps(index, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode(),
        )
        if preview:
            _preview.put(source_key, model, warnings)
        return {
            "preview": preview,
            "tris": index.get("tess", {}).get("tris", 0),
            "kind": model.kind,
            "hash": index["hash"],
            "q": index["q"],
        }


def main():
    from contextlib import nullcontext

    from cad_for_ai.core.stdio import protect_stdout

    out = protect_stdout()
    os.environ.update(CADFORAI_ALLOW_PLUGINS="0", CADFORAI_ALLOW_SCRIPTS="0", CADFORAI_VIA="viewer")
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import in_process
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.runner.lease import hold

    with use_registry(Registry(plugins=False)), in_process():
        for line in sys.stdin:
            try:
                request = json.loads(line)
                # Signing annotations validates references under the workspace lock. It must not
                # wait for CPU-bound geometry to relinquish the only available compute slot.
                annotation = request["job"] in {"selection", "notes", "views"}
                with nullcontext() if annotation else hold(timeout_s=60):
                    data = dispatch(request)
                response = json.dumps({"ok": True, "out": data}, allow_nan=False, default=lambda v: v.tolist())
            except CadError as exc:
                response = json.dumps({"ok": False, "error": {"code": exc.code, "msg": exc.msg, "fix": exc.fix}})
            except OSError as exc:
                from cad_for_ai.viewer.jobs import storage_error

                response = json.dumps({"ok": False, "error": storage_error(exc).error})
            except (ValueError, TypeError, KeyError) as exc:
                response = json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "E_VIEW_INPUT",
                            "msg": str(exc)[:240],
                            "fix": "Check the model and revision, then try again.",
                        },
                    }
                )
            except Exception:  # noqa: BLE001 - do not leak internal paths or exceptions across the process boundary
                response = json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "E_VIEW_EXPORT",
                            "msg": "The geometry worker could not build this view.",
                            "fix": "Check the model with measure.summary and validate its geometry.",
                        },
                    }
                )
            out.write(response + "\n")
            out.flush()


if __name__ == "__main__":
    main()
