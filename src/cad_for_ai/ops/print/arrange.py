"""print.arrange: pack several models onto build plates, one assembly per plate (section 8.6)."""

from __future__ import annotations

import dataclasses
import re
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, NonNegLength, ProfileRef
from cad_for_ai.kernel.asm import AsmModel, PartRef
from cad_for_ai.kernel.bed import bed_fit
from cad_for_ai.lib.prep import arrange as lib
from cad_for_ai.lib.prep.place import bed_size, plate_matrix

COLS = ["model", "plate", "x_mm", "y_mm", "rotation_deg"]
_WORD = re.compile(r"[^a-z0-9_]+")


@op(
    "print.arrange",
    version="1.0.0",
    produces="asm",
    accepts=("mesh", "brep"),
    returns={
        "plates": Metric("count", "build plates used", priority=0),
        "placed": Metric(
            "table", "per model, in input order: model plate x_mm y_mm rotation_deg", shape="table", priority=0
        ),
        "utilisation_ratio": Metric("ratio", "footprint area of all parts / (plates x bed area)", priority=0),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("arrange", "pack", "nest parts", "plate layout", "several parts", "multiple models", "build plate"),
    validated_by=(
        "tests/ops/print/test_arrange.py::test_four_blocks_one_plate",
        "tests/ops/print/test_arrange.py::test_second_plate_and_turns",
        "tests/ops/print/test_arrange.py::test_plate_assemblies_and_intents",
        "tests/ops/print/test_arrange.py::test_too_large_part",
        "tests/ops/print/test_arrange.py::test_parts_keep_half_a_gap_from_the_bed_edges",
    ),
    examples=[
        Example(
            {"models": ["fixture:cube:size_mm=50", "fixture:cube:size_mm=50"], "gap_mm": 5},
            expect={"plates": (1, 0), "placed[0].x_mm": (82.5, 1e-6), "placed[1].x_mm": (137.5, 1e-6)},
            note="two 50 mm cubes 5 mm apart, the pair centred on the generic 220 x 220 bed",
        )
    ],
)
def arrange(
    ctx: Ctx,
    models: list[MeshIn],
    printer: ProfileRef = "printer:fdm_generic_0.4",
    gap_mm: NonNegLength = 5.0,
    rotate: bool = True,
) -> Result:
    """Pack models onto build plates (shelf packing, largest first); one assembly per plate.

    Args:
        models: the parts (B-reps are tessellated); each appears once.
        printer: printer profile whose bed_mm is the plate.
        gap_mm: least distance between parts (half of it to the bed's edges).
        rotate: also try each part turned 90 deg.

    Notes:
        Each part is turned so its minimum-area bounding rectangle is axis-aligned; rectangles fill rows (shelves)
        gap_mm apart and gap_mm / 2 inside the bed's edges; a new plate opens when one is full; each layout is
        centred on the bed. x_mm, y_mm: centre of the turned footprint, rotation_deg: turn about z (slice.run's
        convention). models.plate<k>: assembly of plate k's parts (lowest points on z = 0), intents and tags lifted
        part-qualified (part/target).
    """
    if not models:
        raise CadError("E_PARAM_RANGE", "print.arrange needs at least one model", "pass models=[...]", param="models")
    prof = ctx.profile(printer)
    bx, by, bz = bed_size(prof["bed_mm"])
    meshes = [ctx.load(m, "mesh") for m in models]
    names = _part_names(models)
    items = []
    areas = []
    for i, (mesh, name) in enumerate(zip(meshes, names)):
        verts = np.asarray(mesh.arrays()[0])  # type: ignore[attr-defined]
        turn, w, d = lib.min_area_rect(verts[:, :2])
        fits = (w <= bx + 1e-9 and d <= by + 1e-9) or (rotate and d <= bx + 1e-9 and w <= by + 1e-9)
        if not fits:
            raise _too_large(name, i, verts, w, d, bx, by, rotate)
        height = float(verts[:, 2].max() - verts[:, 2].min())
        if height > bz + 1e-6:
            raise CadError(
                "E_PARAM_RANGE",
                f"model {i} ({name}) is {height:.1f} mm tall; the printer builds {bz:g} mm",
                "lay it down first (print.orient, model.transform)",
                param="models",
            )
        items.append(lib.Item(index=i, width=w, depth=d, turn_deg=turn))
        areas.append(float(mesh.manifold.project().area()))  # type: ignore[attr-defined]
    packed = lib.pack(items, bx, by, float(gap_mm), bool(rotate))
    plates = 1 + max(p.plate for p in packed)
    rows = []
    per_plate: dict[int, dict[str, Any]] = {}
    for p, mesh, name in zip(packed, meshes, names):
        verts = np.asarray(mesh.arrays()[0])  # type: ignore[attr-defined]
        m4 = plate_matrix(verts, p.rotation_deg, (p.x, p.y))
        per_plate.setdefault(p.plate, {})[name] = (mesh, m4)
        rows.append([name, p.plate + 1, p.x, p.y, p.rotation_deg])
    out_models: dict[str, Any] = {}
    lifted_any = False
    for k in range(plates):
        parts = per_plate[k]
        asm, lifted = _plate_asm(parts)
        lifted_any = lifted_any or lifted
        out_models[f"plate{k + 1}"] = asm
    if lifted_any:
        note = "lifted to the plate assemblies with part-qualified targets"
        ctx.resolve_warning("W_INTENT_LOST", note)
        ctx.resolve_warning("W_TAG_LOST", note)
    util = sum(areas) / (plates * bx * by)
    return Result(
        data={"plates": plates, "placed": {"cols": list(COLS), "rows": rows}, "utilisation_ratio": util},
        models=out_models,
        summary=f"{len(models)} models on {plates} plate{'s' if plates > 1 else ''}, utilisation {util:.4f}",
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6},
    )


def _part_names(models: list[Any]) -> list[str]:
    """Part names [a-z][a-z0-9_]* from the refs (workspace names, fixture names, file stems), numbered when they
    repeat (box, box_2, ...); refs without a usable name become part<k>."""
    from cad_for_ai.core.refs import parse_model_ref

    raw: list[str] = []
    for k, m in enumerate(models):
        base = ""
        if isinstance(m, str):
            try:
                ref = parse_model_ref(m)
            except CadError:
                ref = None
            if ref is not None and ref.kind in ("name", "fixture"):
                base = ref.value
            elif ref is not None and ref.kind == "file":
                base = ref.value.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
        else:
            base = str((getattr(m, "meta", {}) or {}).get("name") or "")
        word = _WORD.sub("_", base.lower()).strip("_")
        if not word or not word[0].isalpha():
            word = f"part{k + 1}"
        raw.append(word[:40])
    out: list[str] = []
    seen: dict[str, int] = {}
    for word in raw:
        n = seen.get(word, 0) + 1
        seen[word] = n
        out.append(word if n == 1 else f"{word}_{n}")
    return out


def _plate_asm(parts: dict[str, tuple[Any, np.ndarray]]) -> tuple[AsmModel, bool]:
    """An assembly of the parts placed on one plate, with the parts' intents and selector tags lifted
    (part-qualified); True when anything was lifted."""
    intents = []
    tags: dict[str, str] = {}
    taken: set[str] = set()
    for name in sorted(parts):
        mesh, _ = parts[name]
        for intent in mesh.intents:
            iid = intent.id if intent.id not in taken else f"{name}_{intent.id}"[:64]
            taken.add(iid)
            targets = tuple(t if "::" in t else f"{name}/{t}" for t in intent.targets)
            intents.append(dataclasses.replace(intent, id=iid, targets=targets))
        for tag, value in mesh.tags.items():
            if str(value).startswith("fp:"):
                continue
            key = tag if tag not in tags else f"{name}_{tag}"
            tags[key] = f"{name}/{value}"
    asm = AsmModel(
        parts={name: PartRef(mesh.version_hash(), name) for name, (mesh, _) in parts.items()},
        placements={name: m4 for name, (_, m4) in parts.items()},
        intents=tuple(intents),
        tags=tags,
    ).with_parts({name: mesh for name, (mesh, _) in parts.items()})
    return asm, bool(intents or tags)


def _too_large(
    name: str, i: int, verts: np.ndarray, w: float, d: float, bx: float, by: float, rotate: bool
) -> CadError:
    """E_PARAM_RANGE for a part whose bounding rectangle fits neither way; names a z turn that fits when one does."""
    if not rotate and d <= bx and w <= by:
        return CadError(
            "E_PARAM_RANGE",
            f"model {i} ({name}) fits the {bx:g} x {by:g} bed only turned 90 deg",
            "allow turns: rotate=true",
            param="rotate",
            retry={"rotate": True},
        )
    _, turn = bed_fit(verts[:, :2], (bx, by))
    if turn is not None:
        return CadError(
            "E_PARAM_RANGE",
            f"model {i} ({name}) fits the {bx:g} x {by:g} bed only turned {turn:g} deg, which arrange does not try",
            f"place it alone: print.place rotate_deg={turn:g}",
            param="models",
        )
    return CadError(
        "E_PARAM_RANGE",
        f"model {i} ({name}, {w:.1f} x {d:.1f} mm) does not fit the {bx:g} x {by:g} bed",
        "split it (mesh.split) or use a printer profile with a larger bed_mm",
        param="models",
    )
