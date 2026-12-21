"""Reversible workspace and assembly edits for the viewer's isolated worker."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace

if TYPE_CHECKING:
    from cad_for_ai.kernel.asm import AsmModel


def _without_part(assembly: AsmModel, part: str) -> tuple[AsmModel, list[str], int]:
    """Keep the saved pose and every surviving instance, even children of the removed part."""
    if part not in assembly.parts:
        raise ValueError("Choose a part in the displayed assembly.")
    if len(assembly.parts) == 1:
        raise ValueError("An assembly needs at least one part. Move the entire model to Trash instead.")

    # An offset coupling can place its driven joint away from the nominal home value.
    # Capture actual homes before freeing any joint or detaching a subtree from its parent.
    values = assembly.joint_values()
    if any(values[j.name] != j.home for j in assembly.coordinate_joints()):
        from cad_for_ai.lib.kin.tree import rebase

        assembly = rebase(assembly, assembly.pose({}), values)
    removed = {j.name for j in assembly.joints if part in (j.parent, j.child)}
    removed_axes = {axis.name for j in assembly.joints if j.name in removed for axis in j.coordinates()}
    remaining = assembly.evolve(
        parts={key: ref for key, ref in assembly.parts.items() if key != part},
        placements={key: matrix for key, matrix in assembly.placements.items() if key != part},
        joints=tuple(j for j in assembly.joints if j.name not in removed),
        couplings=tuple(c for c in assembly.couplings if c.driver not in removed_axes and c.driven not in removed_axes),
        provenance=None,
    )
    remaining.pose({})
    return remaining, sorted(removed), len(assembly.couplings) - len(remaining.couplings)


def _stale() -> CadError:
    return CadError(
        "E_VIEW_STALE_REV",
        "The model or its revision changed.",
        "Review the latest version and Trash before trying again.",
    )


def change(ws: Workspace, job: str, args: dict) -> dict:
    """Edit a specific saved model. Never interpret a browser-provided name as a path or file."""
    keys = {"name", "v", "expected"}
    if job == "remove-part":
        keys.add("part")
    if job not in ("trash", "untrash", "remove-part") or set(args) != keys:
        raise ValueError("Choose a saved model and the operation to perform.")
    name, v, expected = args["name"], args["v"], args["expected"]
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name):
        raise ValueError("Choose a saved model.")
    if type(v) is not int or v < 1 or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Supply the latest revision and its full geometry hash.")
    if not ws.root.is_dir():
        raise _stale()
    if job != "remove-part":
        from cad_for_ai.lib.viewer import store

        with ws.lock():
            if job == "trash":
                # The last pick must not become active again on restore. Check
                # the revision before touching a signed record in another tab.
                versions = ws.names().get(name)
                if not versions or versions[-1]["v"] != v or versions[-1]["hash"] != expected:
                    raise _stale()
                selected = store.read_selection(ws)
                if (
                    selected["verified"]
                    and selected.get("active")
                    and (selected.get("model") == name or any(item.get("model") == name for item in selected["items"]))
                ):
                    store.write_selection(ws, {"active": False}, base_rev=selected["rev"])
            if not ws.set_trashed(name, v=v, expected=expected, trashed=job == "trash"):
                raise _stale()
        return {"model": name, "v": v, "hash": expected, "trashed": job == "trash"}

    from cad_for_ai.kernel.asm import AsmModel

    part = args["part"]
    if not isinstance(part, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", part):
        raise ValueError("Choose a part by its instance name.")
    with ws.lock():
        versions = ws.names().get(name)
        if not versions or versions[-1]["v"] != v or versions[-1]["hash"] != expected:
            raise _stale()
        model = ws.load_object(expected)
        if not isinstance(model, AsmModel):
            raise TypeError("Choose a saved assembly to remove an individual part.")
        if model.version_hash() != expected:
            raise _stale()
        updated, joints, couplings = _without_part(model, part)
        if any(not ws.has_object(digest) for digest in {ref.hash for ref in updated.parts.values()}):
            raise ValueError("A remaining component is unavailable. Restore the project from a backup first.")
        saved = ws.save(updated, name, op="viewer.remove-part", parent=expected, result=None)
    return {
        "model": name,
        "v": saved.version,
        "hash": saved.hash,
        "trashed": False,
        "part": part,
        "removedJoints": joints,
        "removedCouplings": couplings,
    }
