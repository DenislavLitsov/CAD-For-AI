"""measure.features: holes, fillets, chamfers, pockets, bosses, ribs and slots from the face-adjacency graph."""

from __future__ import annotations

import difflib
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import SolidIn

_TESTS = "tests/ops/measure/test_features.py::"
_ONE = {
    "holes": "hole",
    "fillets": "fillet",
    "chamfers": "chamfer",
    "pockets": "pocket",
    "bosses": "boss",
    "ribs": "rib",
    "slots": "slot",
}
_COLS = {
    "holes": ["ref", "d_mm", "depth_mm", "through", "cbore", "csk", "thread_match"],
    "fillets": ["ref", "r_mm", "convex"],
    "chamfers": ["ref", "angle_deg", "width_mm"],
    "pockets": ["refs", "depth_mm", "min_width_mm"],
    "bosses": ["ref", "d_mm", "h_mm"],
    "ribs": ["ref", "thickness_mm", "height_mm", "length_mm"],
    "slots": ["ref", "width_mm", "length_mm"],
}


@op(
    "measure.features",
    version="1.0.0",
    returns={
        "holes": Metric("table", "ref d_mm depth_mm through cbore [d, depth] csk [d, angle] thread_match", "table", 0),
        "fillets": Metric("table", "ref r_mm convex", "table", priority=0),
        "chamfers": Metric("table", "ref angle_deg width_mm (the setback on the larger face)", "table"),
        "pockets": Metric("table", "refs (floor, walls) depth_mm min_width_mm", "table"),
        "bosses": Metric("table", "ref d_mm h_mm (beta)", "table"),
        "ribs": Metric("table", "ref thickness_mm height_mm length_mm (beta)", "table"),
        "slots": Metric("table", "ref width_mm length_mm (beta)", "table"),
        "counts": Metric("count", "features found per kind", "map", priority=0),
    },
    accepts=("mesh", "brep"),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_PARAM_RANGE"),
    keywords=("feature recognition", "holes", "counterbore", "countersink", "fillet", "chamfer", "pocket", "boss"),
    validated_by=(
        _TESTS + "test_plate_four_holes_mesh",
        _TESTS + "test_plate_four_holes_brep",
        _TESTS + "test_block_counts_and_sizes",
        _TESTS + "test_blind_hole_countersink_and_chamfer",
        _TESTS + "test_kinds_limits_the_tables",
        _TESTS + "test_closed_void_is_no_pocket",
        _TESTS + "test_prism_sides_are_no_chamfers",
        _TESTS + "test_filleted_pocket_and_rounded_hole_rim",
    ),
    examples=[
        Example(
            {"model": "fixture:plate_holes"},
            expect={"counts.holes": (4, 0), "holes[0].d_mm": (5.0, 1e-9), "holes[0].depth_mm": (5.0, 1e-9)},
            note="a 80 x 20 x 5 plate with four d5 through holes",
        )
    ],
)
def features(ctx: Ctx, model: SolidIn, kinds: list[str] | str = "all") -> Result:
    """Recognise holes, fillets, chamfers, pockets, bosses, ribs and slots with their sizes.

    Args:
        model: the solid (B-rep: exact faces and edges; mesh: label groups and their primitive fits).
        kinds: all, or kinds (holes fillets chamfers pockets bosses ribs slots): a list or "holes,fillets".

    Notes:
        Holes: full concave cylinders, coaxial counterbores and countersinks; thread_match: the ISO 261 coarse
        thread M1.6-M36 whose tap drill (d - pitch) is d. Fillets: partial cylinders or tori tangent to two faces.
        Chamfers: planar bevels of straight edges; width_mm is the setback (part.chamfer's distance_mm). Pockets:
        planar floors with concave walls. Bosses, ribs, slots and the mesh path are beta.
    """
    from cad_for_ai.lib.measure import features as lf
    from cad_for_ai.lib.measure.deviation import sig2_up

    wanted = _kinds(kinds)
    loaded = ctx.load(model)
    if loaded.kind == "brep":
        graph = lf.brep_graph(loaded)
        method, accuracy = "exact_brep", {"abs_mm": 0.01, "abs_deg": graph.angle_tol_deg}
    elif loaded.kind == "mesh":
        graph = lf.mesh_graph(loaded)
        tess = loaded.provenance.tess if loaded.provenance is not None else None
        method = "tess" if tess else "exact_mesh"
        accuracy = {
            "abs_mm": sig2_up(max(graph.tol_mm, float(tess["tol_mm"]) if tess else 0.0)),
            "abs_deg": graph.angle_tol_deg,
        }
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.features reads solids (mesh or brep), not a {loaded.kind} model",
            "pass a solid; repair a surface with mesh.repair first",
            param="model",
        )
    ctx.progress(0.5, "recognising")
    found = lf.recognize(graph)
    data: dict[str, Any] = {}
    counts: dict[str, int] = {}
    for kind in lf.KINDS:
        if kind not in wanted:
            continue
        rows = getattr(found, kind)
        cols = _COLS[kind]
        data[kind] = {"cols": cols, "rows": [[r[c] for c in cols] for r in rows]}
        counts[kind] = len(rows)
    data["counts"] = counts
    summary = ", ".join(f"{n} {k if n != 1 else _ONE[k]}" for k, n in counts.items())
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)


def _kinds(kinds: Any) -> list[str]:
    """The requested kinds from "all", a list, "holes,fillets" or a JSON list whose quotes a shell stripped
    ("[holes,fillets]"); unknown kinds are E_PARAM_RANGE with the near misses as a retry."""
    from cad_for_ai.lib.measure import features as lf

    if isinstance(kinds, str):
        text = kinds.strip()
        if text == "all":
            return list(lf.KINDS)
        names = [s.strip().strip("'\"") for s in text.strip("[]").split(",")]
    else:
        names = [str(k).strip() for k in kinds]
    names = [n for n in names if n]
    if names == ["all"]:
        return list(lf.KINDS)
    bad = [k for k in names if k not in lf.KINDS]
    if not bad and names:
        return names
    guess = {k: difflib.get_close_matches(k, lf.KINDS, n=1, cutoff=0.6) for k in bad}
    retry = None
    if bad and all(guess.values()):
        retry = {"kinds": [guess[k][0] if k in guess else k for k in names]}
    raise CadError(
        "E_PARAM_RANGE",
        f"kinds: unknown feature kind(s) {bad}" if bad else "kinds: name at least one feature kind",
        "pass all, or kinds from the allowed list (a list or a comma-separated string)",
        param="kinds",
        allowed=[*lf.KINDS, "all"],
        did_you_mean=sorted({g[0] for g in guess.values() if g}),
        retry=retry,
    )
