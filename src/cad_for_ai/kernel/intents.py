"""Built-in intent kinds (section 4.10.1), registered with register_intent_kind when this module is imported (the
cad_for_ai.kernel package imports it, so any kernel import registers them).

check.intent compiles them (WP-pipeline, lib/intent/compile.py; table in 8.15) into op calls: clearance ->
measure.clearance or asm.sweep over the joint; z_gap_layers -> check.fdm between=[a, b]; stop -> asm.sweep
first_contact_deg; solid_zone -> print.zones + gcode.coverage; no_seam -> gcode.seams; min_wall -> measure.thickness;
fit -> fit.check; symmetry -> measure.symmetry; load / fixture -> fe.voxel_static; max_mass -> measure.mass;
bed_face -> model.align then check.fdm; keep_out -> measure.clearance; dimension -> measure.distance or
measure.radius; envelope -> measure.bbox; min_radius -> measure.curvature; draft -> measure.draft; contact ->
measure.clearance; max_deflection -> fe.voxel_static; assert -> any op.

`params` maps each parameter to its unit symbol (unit-suffixed keys) or a type name: str, int, dict, list, dir
(a direction token or [x, y, z]), vec3 (three numbers), profile (a profile ref), plane (a plane spec).
Target counts: "0", "1", "2" or "1+" (one or more selectors).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from cad_for_ai.kernel.model import register_intent_kind

__all__ = ["BUILTIN_INTENT_KINDS", "BUILTIN_INTENT_SPECS"]

BUILTIN_INTENT_KINDS: tuple[str, ...] = (
    "clearance",
    "z_gap_layers",
    "stop",
    "solid_zone",
    "no_seam",
    "min_wall",
    "fit",
    "symmetry",
    "load",
    "fixture",
    "max_mass",
    "bed_face",
    "keep_out",
    "dimension",
    "envelope",
    "min_radius",
    "draft",
    "contact",
    "max_deflection",
    "assert",
)

# kind -> (targets, params, default near_policy, doc)
BUILTIN_INTENT_SPECS: Mapping[str, tuple[str, Mapping[str, str], str, str]] = MappingProxyType(
    {
        "clearance": (
            "2",
            {"min_gap_mm": "mm", "joint": "str", "range_deg": "deg"},
            "fail",
            "a and b keep at least min_gap_mm apart (over range_deg of joint when given)",
        ),
        "z_gap_layers": ("2", {"min_layers": "int"}, "warn", "at least min_layers print layers between a and b"),
        "stop": (
            "2",
            {"joint": "str", "at_deg": "deg", "tol_deg": "deg"},
            "fail",
            "a and b first touch when joint reaches at_deg (+- tol_deg)",
        ),
        "solid_zone": (
            "1",
            {"direction": "dir", "reach_mm": "mm", "min_fill_ratio": "ratio", "min_along_ratio": "ratio"},
            "warn",
            "the region prints solid (fill >= min_fill_ratio, lines along direction >= min_along_ratio)",
        ),
        "no_seam": ("1+", {}, "warn", "no layer seam on these faces"),
        "min_wall": ("1", {"min_mm": "mm"}, "warn", "walls of the region are at least min_mm thick"),
        "fit": ("2", {"fit": "str"}, "warn", "hole and shaft form the ISO 286 fit (e.g. H7/g6)"),
        "symmetry": ("1", {"plane": "plane", "tol_mm": "mm"}, "warn", "the model is symmetric about plane within tol"),
        "load": (
            "1+",
            {"force_n": "n", "pressure_mpa": "mpa", "case": "str"},
            "warn",
            "a load case: force vector [x, y, z] or pressure on these faces",
        ),
        "fixture": ("1+", {"dofs": "str", "case": "str"}, "warn", "these faces are fixed in dofs (e.g. xyz)"),
        "max_mass": ("1", {"max_g": "g", "material": "profile"}, "warn", "the model weighs at most max_g"),
        "bed_face": ("1", {}, "warn", "this face lies on the print bed"),
        "keep_out": ("1", {"min_gap_mm": "mm"}, "fail", "other parts stay min_gap_mm away from the region"),
        "dimension": (
            "1+",
            {"nominal_mm": "mm", "plus_mm": "mm", "minus_mm": "mm", "dir": "int", "measure": "str"},
            "warn",
            "a toleranced distance between two targets or a diameter of one",
        ),
        "envelope": ("1", {"max_size_mm": "mm"}, "fail", "the bounding box fits within max_size_mm [x, y, z]"),
        "min_radius": ("1", {"min_mm": "mm"}, "warn", "concave radii of the region are at least min_mm"),
        "draft": ("1+", {"min_deg": "deg", "pull": "dir"}, "warn", "faces have at least min_deg draft along pull"),
        "contact": ("2", {"max_gap_mm": "mm"}, "warn", "a and b touch: gap <= max_gap_mm and no interference"),
        "max_deflection": (
            "1",
            {"max_mm": "mm", "case": "str"},
            "warn",
            "the region deflects at most max_mm under the load case",
        ),
        "assert": (
            "0",
            {"op": "str", "with": "dict", "assert": "list", "sev": "str"},
            "warn",
            "any op whose assertions must hold (generic requirement)",
        ),
    }
)


def _register() -> None:
    for kind in BUILTIN_INTENT_KINDS:
        targets, params, near_policy, doc = BUILTIN_INTENT_SPECS[kind]
        register_intent_kind(
            kind,
            targets=targets,  # type: ignore[arg-type]
            params=params,
            doc=doc,
            near_policy=near_policy,  # type: ignore[arg-type]
        )


_register()
