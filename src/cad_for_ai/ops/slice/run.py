"""slice.run: slice one plate with a real slicer, guard the result, and compare it with the last slice (8.12)."""

from __future__ import annotations

import dataclasses
import hashlib
import math
import shutil
import time
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.extensions import SliceJob, Zone
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result, apply_status, check_tol, derive_verdict
from cad_for_ai.core.types import Angle, AsmIn, MeshIn, Point2, ProfileRef, Range, ResultRef, Time, Unit
from cad_for_ai.lib.slicers import orca, prusa  # noqa: F401 - registers the slicer adapters (tools)
from cad_for_ai.lib.slicers.base import (
    adapter_for,
    compare_summary,
    place,
    require_fdm,
    settings_differences,
    slice_key,
)
from cad_for_ai.lib.slicers.effective import config_hash, parse_points
from cad_for_ai.lib.slicers.quirks import (
    ALL_JUDGED,
    BOUNDS_MARGIN_MM,
    CODES,
    FILL_TOL,
    LayerGeometry,
    bounds_excess,
    extrusion_bounds,
    fill_guard,
    layer_geometry,
    layer_lift,
    registration_offset,
    version_tested,
)

if TYPE_CHECKING:
    import numpy as np

for _code in (
    "E_SLICE_FILL_GUARD",
    "E_SLICE_NONDETERMINISTIC",
    "W_SLICER_UNTESTED",
    "W_SLICE_SETTINGS_IGNORED",
    "W_SLICE_BASELINE_LOST",
):
    register_error(_code, **CODES[_code])
_LOST = ("E_REF_NOT_FOUND", "E_REF_STALE", "E_MODEL_LOAD")
_TOOL_ERRORS = ("E_TOOL_FAILED", "E_TOOL_NO_OUTPUT", "E_TOOL_SUSPECT")


@op(
    "slice.run",
    version="1.1.0",
    accepts=("mesh", "brep", "asm"),
    produces="toolpath",
    returns={
        "time_s": Metric("s", "positive print time estimate, null when unavailable", priority=0),
        "filament_g": Metric("g", "extruded volume x material density, null when either is unknown", priority=0),
        "filament_mm3": Metric("mm3", "extruded volume including flow multipliers, null when unavailable"),
        "layers": Metric("count", "printed layers", priority=0),
        "objects": Metric("table", "per object: name x_mm y_mm rotation_deg volume_mm3", shape="table"),
        "placement_offset_mm": Metric("mm", "walls' shift from where the model was placed", shape="vec2"),
        "rotation_deg": Metric("deg", "turn about Z of the (first) model"),
        "effective_flow_ratio": Metric("ratio", "filament x process x firmware M221 flow"),
        "deterministic": Metric("bool", "runs >= 2: normalised G-code identical; null for one run"),
        "config_hash": Metric("str", "hash of the effective configuration"),
        "slicer_version": Metric("str", "from the G-code header"),
        "fill_guard_low_layers": Metric("count", "low layers with a geometry reason"),
        "fill_layers_total": Metric("count", "layers examined during the model comparison including missing layers"),
        "fill_layers_compared": Metric("count", "layers compared including geometry exceptions"),
        "fill_layers_in_minimum": Metric("count", "compared layers contributing to the minimum"),
        "fill_layers_excluded": Metric("count", "layers not compared"),
        "fill_missing_layers": Metric("count", "model layers absent from the toolpath", priority=0),
        "fill_min_ratio": Metric(
            "ratio", "lowest measured fill without geometry exceptions, null when unavailable", priority=0
        ),
        "fill_layer_reasons": Metric("table", "reasons and counts for excluded layers and exceptions", "table", 2),
        "settings_match": Metric("bool", "settings agree with the G-code, null when evidence is incomplete"),
        "settings_unreported": Metric("count", "requested keys absent from the G-code settings block"),
        "settings_different": Metric("count", "reported values differing from the effective configuration"),
        "gcode_sha256": Metric(
            "str", "SHA-256 of the exact kept G-code bytes, including comments", priority=2, volatile=True
        ),
        "compared_to": Metric("ref", "result id compared with (null: none)"),
    },
    cost="heavy",
    cacheable=False,
    deterministic=False,
    stability="stable",
    errors=(
        "E_SCRIPTS_DISABLED",
        "E_TOOL_MISSING",
        "E_TOOL_FAILED",
        "E_TOOL_NO_OUTPUT",
        "E_TOOL_SUSPECT",
        "E_SLICE_FILL_GUARD",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_PROFILE_NOT_FOUND",
        "E_REF_NOT_FOUND",
        "E_SCHEMA_INVALID",
        "E_TIMEOUT",
    ),
    keywords=(
        "slice",
        "slicer",
        "orcaslicer",
        "prusaslicer",
        "gcode",
        "print time",
        "filament",
        "modifier zones",
        "support blockers",
        "compare slices",
    ),
    validated_by=(
        "tests/ops/slice/test_run.py::test_argv_and_project",
        "tests/ops/slice/test_run.py::test_recorded_output_collected",
        "tests/ops/slice/test_run.py::test_second_slice_compares_with_first",
        "tests/ops/slice/test_run.py::test_compare_to_none_skips",
        "tests/ops/slice/test_run.py::test_fill_guard_first_layer_ignored",
        "tests/ops/slice/test_run.py::test_fill_guard_middle_layer_raises",
        "tests/ops/slice/test_run.py::test_two_models_arranged",
        "tests/ops/slice/test_run.py::test_zones_become_modifier_parts",
        "tests/ops/slice/test_run.py::test_support_blockers_follow_parent",
        "tests/ops/slice/test_run.py::test_toolpath_outside_model_is_suspect",
        "tests/ops/slice/test_run.py::test_exit_minus_24_decoded",
        "tests/ops/slice/test_run.py::test_runs_determinism",
        "tests/ops/slice/test_run.py::test_compare_to_a_result",
        "tests/ops/slice/test_run.py::test_model_too_big_and_conflicts",
        "tests/ops/slice/test_run.py::test_missing_slicer",
        "tests/ops/slice/test_run.py::test_slices_index_entry",
        "tests/ops/slice/test_run.py::test_gcode_ops_get_the_plate_transform",
        "tests/ops/slice/test_run.py::test_turned_footprint_centred_on_at_mm",
        "tests/ops/slice/test_run.py::test_not_an_fdm_printer_or_filament",
        "tests/ops/slice/test_run.py::test_failed_run_keeps_its_inputs",
        "tests/ops/slice/test_run.py::test_slicer_timeout_names_slicer_timeout_s",
        "tests/ops/slice/test_run.py::test_settings_read_otherwise_warn",
        "tests/ops/slice/test_run.py::test_required_fill_and_settings_evidence",
        "tests/integration/test_slice_dropout.py::test_slice_reports_actual_coverage_and_kept_bytes",
    ),
    examples=[
        Example(
            {"model": "fixture:cube:size_mm=20", "overrides": {"sparse_infill_density": "100%"}},
            expect={
                "layers": (100, 0),
                "effective_flow_ratio": (1, 1e-6),
                "fill_missing_layers": (0, 0),
                "fill_layers_total": (100, 0),
            },
            note="manual: needs OrcaSlicer 2.4 (a live slice); 20 mm cube at 0.2 mm -> 100 layers",
        )
    ],
)
def run(
    ctx: Ctx,
    model: MeshIn | AsmIn | list[MeshIn],
    slicer: Literal["orca", "prusa"] = "orca",
    printer: ProfileRef = "printer:fdm_generic_0.4",
    material: ProfileRef = "material:pla",
    process: ProfileRef | None = None,
    overrides: dict = {},  # noqa: B006 - the documented signature; never mutated
    zones: Literal["intents", "auto", "none"] | list[str] = "none",
    rotate_deg: Angle = 0,
    at_mm: Point2 | None = None,
    runs: Annotated[int, Range(ge=1, le=10)] = 1,
    slicer_timeout_s: Annotated[Time, Range(gt=0)] = 900,
    compare_to: Literal["last", "none"] | ResultRef = "last",
    min_fill_ratio: Annotated[float, Unit("ratio"), Range(gt=0)] | None = None,
    min_fill_layers: Annotated[int, Range(ge=1)] | None = None,
    require_settings_match: bool = False,
    support_blockers: list[MeshIn] | None = None,
) -> Result:
    """Slice models on one plate with OrcaSlicer or PrusaSlicer; guard and compare the G-code.

    Args:
        model: solid, list to arrange, or a saved print.plate with fixed positions.
        slicer: the slicer.
        printer: FDM printer.
        material: filament.
        process: slicer preset.
        overrides: native keys, last ("40%").
        zones: intents, auto, none or ["tag", ...]; "lid::tag" is for the model lid only.
        rotate_deg: turn about Z.
        at_mm: footprint centre (default: plate centre).
        runs: runs compared for determinism.
        slicer_timeout_s: limit per slicer run.
        compare_to: last, none or a result id.
        min_fill_ratio: optional minimum extruded to expected volume ratio on layers without exceptions.
        min_fill_layers: require at least this many layers contributing to the minimum.
        require_settings_match: require the G-code configuration to report all requested keys with matching values.
        support_blockers: print.support_blocker zone references for one source model.

    Notes:
        The automatic dropout guard always runs. Check fill_layers_in_minimum, fill_layers_excluded
        and fill_missing_layers. Missing evidence for a requested check gives incomplete unless another check fails.
        The per-layer CSV contains the measured ratios and exclusions. No printer connection is made.
    """
    printer_p, material_p = ctx.profile(printer), ctx.profile(material)
    require_fdm(printer, printer_p, material, material_p)
    process_p = ctx.profile(process) if process else None
    base_job = SliceJob(
        models=(), printer=printer_p, material=material_p, process=process_p, overrides=dict(overrides or {})
    )
    adapter_for(slicer).check_programs(base_job, ctx.settings)
    adapter = ctx.tool(slicer)
    adapter.configure(ctx.settings)
    exe = adapter.find(ctx.settings)
    if exe is None:  # ctx.tool checked it; a race with an uninstall lands here
        raise CadError("E_TOOL_MISSING", f"slice.run: {slicer} was not found", f"install {slicer}")
    refs = list(model) if isinstance(model, (list, tuple)) else [model]
    if not refs:
        raise CadError("E_PARAM_RANGE", "slice.run needs at least one model", "pass model=<ref>", param="model")
    if len(refs) > 1 and (at_mm is not None or float(rotate_deg) != 0.0):
        raise CadError(
            "E_PARAM_CONFLICT",
            "at_mm and rotate_deg place one model; a list of models is placed by print.arrange",
            "drop at_mm and rotate_deg, or slice the models one at a time",
            param="at_mm" if at_mm is not None else "rotate_deg",
        )
    target = _compare_target(ctx, compare_to)
    cfg = adapter.config(base_job)
    (bx0, by0), (bx1, by1) = adapter.bed_area(cfg)
    centre = ((bx0 + bx1) / 2.0, (by0 + by1) / 2.0)
    sources = [ctx.load(r) for r in refs]
    saved_layout = any(item.kind == "asm" for item in sources)
    if support_blockers and (len(refs) != 1 or saved_layout):
        raise CadError(
            "E_PARAM_CONFLICT",
            "support blockers need a single source model",
            "use the model used by print.support_blocker and its zone references",
            param="support_blockers",
        )
    if saved_layout:
        from cad_for_ai.kernel.plate import inspect_plate

        if len(refs) != 1 or at_mm is not None or rotate_deg or zones != "none":
            raise CadError(
                "E_PARAM_CONFLICT",
                "A saved plate already defines the print geometry.",
                "Pass one print.plate model without zones, at_mm or rotate_deg.",
                param="model",
            )
        # A non-rectangular, shifted or excluded build area needs its own placement rules.
        points = {tuple(p) for p in parse_points(cfg.get(adapter.bed_key, []))}
        if points != {(0, 0), (bx1, 0), (bx1, by1), (0, by1)} or cfg.get("bed_exclude_area"):
            raise CadError(
                "E_PROFILE_INVALID",
                "Print plates need a rectangular bed starting at (0,0).",
                "Choose a rectangular profile without excluded zones.",
                param="printer",
            )
        height = float(cfg.get("printable_height") or cfg.get("max_print_height") or 0)
        brim = 0 if cfg.get("brim_type") == "no_brim" else float(cfg.get("brim_width") or 0)
        layout = inspect_plate(sources[0], bed_mm=[bx1, by1, height], brim_mm=brim)
        layout.require_ready()
        placed = list(layout.placed.values())
        object_refs = list(layout.placed)
        spots = [(tuple(row["at_mm"]), 0.0) for row in layout.positions.values()]
        matrices = []
    else:
        object_refs = refs
        meshes = [ctx.load(src, "mesh") for src in sources]
        if len(refs) == 1:
            spots = [((at_mm[0], at_mm[1]) if at_mm is not None else centre, float(rotate_deg))]
        else:
            spots = _arranged(ctx, refs, printer, printer_p, centre)
        placed, matrices = [], []
        for mesh, (xy, rot) in zip(meshes, spots):
            p, m = place(mesh, xy, rot)
            placed.append(p)
            matrices.append(m)
    _check_fits(placed, (bx0, by0, bx1, by1), cfg, at_mm, centre, float(rotate_deg))
    zone_list = _zones(ctx, refs, sources, zones, printer, matrices, [s[1] for s in spots])
    if support_blockers:
        zone_list.extend(_blockers(ctx, support_blockers, ctx.load(sources[0], "mesh"), matrices[0]))
    try:
        probe = adapter.probe(ctx, exe, printer_p, material_p)
    except CadError as err:
        _name_inputs(ctx, adapter, err)
        raise
    adapter.tag_version = str(probe.get("version") or "")
    data_file = adapter.data(ctx)
    if adapter.tag_version and not version_tested(adapter.tag_version, data_file):
        tested = ", ".join(str(t) for t in data_file.get("tested") or ()) or "none"
        ctx.warn("W_SLICER_UNTESTED", f"{slicer} {adapter.tag_version} is not a tested version (tested: {tested})")
    job = SliceJob(
        models=tuple(placed),
        printer=printer_p,
        material=material_p,
        process=process_p,
        zones=tuple(zone_list),
        placements=tuple((float(xy[0]), float(xy[1]), float(rot)) for xy, rot in spots),
        overrides=dict(overrides or {}),
    )
    ctx.progress(0.05, f"slicing with {slicer}")
    out, tool_run = _slice(ctx, adapter, job, float(slicer_timeout_s), int(runs))
    ctx.progress(0.6, "reading the G-code")
    stats = dict(out.stats)
    version = str(stats.get("version") or adapter.tag_version or "unknown")
    if version != adapter.tag_version and version != "unknown":
        adapter.remember_probe(exe, {"slicer": stats.get("slicer", ""), "version": version, "exe": exe.as_posix()})
    settings = _settings_ignored(ctx, cfg, stats.get("config") or {})
    gcode_path = ctx.out_path("plate", "gcode")
    shutil.copyfile(out.gcode, gcode_path)
    files = {"gcode": ctx.workspace.rel(gcode_path), "log": ctx.workspace.rel(tool_run.log)}
    if out.project_3mf is not None and out.project_3mf.is_file():
        project_path = ctx.out_path("project", "3mf")
        shutil.copyfile(out.project_3mf, project_path)
        files["project_3mf"] = ctx.workspace.rel(project_path)
    read = ctx.call(
        "gcode.read",
        path=files["gcode"],
        plate_transform=matrices[0].tolist() if len(matrices) == 1 else None,
    )
    toolpath = _toolpath(ctx, read)
    combined = placed[0] if len(placed) == 1 else placed[0].boolean(placed[1:], "union", feature="plate")
    # The toolpath carries the model -> plate transform of a single model, so the gcode ops get the model in its
    # own frame; a plate of several models has no single transform and they get the placed union.
    for_gcode = refs[0] if len(refs) == 1 and not saved_layout else combined
    layer = adapter.layer_settings(cfg, printer_p)
    geom = layer_geometry(
        combined,
        layer["first_mm"],
        layer["layer_mm"],
        layer["width_mm"],
        ctx,
        outer_mm=layer["outer_mm"],
        foot_mm=layer["foot_mm"],
    )
    lo, hi = combined.bbox()
    tp_bounds = extrusion_bounds(toolpath)
    if tp_bounds is None:
        raise CadError(
            "E_TOOL_SUSPECT",
            f"{slicer}: the G-code {files['gcode']} extrudes none of the model's own features",
            "check the model is a closed solid inside the printable area (io.info, mesh.repair)",
            log=files["log"],
        )
    lift = layer_lift(tp_bounds, geom)  # a raft raises the model's layers
    excess = bounds_excess(tp_bounds, (lo, hi), lift)
    if excess > BOUNDS_MARGIN_MM:
        raise CadError(
            "E_TOOL_SUSPECT",
            f"{slicer}: the toolpath of G-code {files['gcode']} reaches {excess:.2f} mm outside the placed model "
            f"(allowed {BOUNDS_MARGIN_MM:g} mm): the slicer moved or turned it",
            "check the placement (rotate_deg, at_mm) and that the slicer runs with --orient 0 --arrange 0",
            log=files["log"],
        )
    offset = registration_offset(tp_bounds, (lo, hi), geom.inset_bounds, layer["outer_mm"])
    flow = adapter.flow(cfg)
    ctx.progress(0.75, "fill guard")
    filling = _fill_guard(ctx, toolpath, for_gcode, geom, layer, float(flow["product"]), lift, files)
    checks: list[Check] = []
    missing = []
    if min_fill_ratio is not None:
        if filling["fill_min_ratio"] is None:
            missing.append("fill ratio")
        else:
            checks.append(
                Check(
                    "slice.fill_min_ratio",
                    filling["fill_min_ratio"],
                    min_fill_ratio,
                    ">=",
                    "ratio",
                    tol=0.001,
                    near_policy="fail",
                )
            )
    if min_fill_layers is not None:
        if filling["fill_layers_in_minimum"] is None:
            missing.append("layer count")
        else:
            checks.append(
                Check("slice.fill_layers_in_minimum", filling["fill_layers_in_minimum"], min_fill_layers, ">=")
            )
    if require_settings_match:
        if settings["settings_match"] is None:
            missing.append("settings readback")
        else:
            checks.append(Check("slice.settings_match", settings["settings_match"], True, "=="))
    if missing:
        ctx.warn("W_ESTIMATE", "Missing verification evidence for " + ", ".join(missing) + ". Review the G-code.")
    deterministic = tool_run.deterministic
    if deterministic is not None:
        checks.append(Check("slice.deterministic", bool(deterministic), True, "==", why=f"{runs} runs"))
    tp_ref = ctx.save(toolpath, "toolpath")
    index = ctx.index("slices")
    key = slice_key(refs, printer, material, slicer, lambda ref: _result_model(ctx, ref))
    compared_to, against = _baseline(index, key, compare_to, target)
    summary_tail = ""
    if against is not None:
        ctx.progress(0.85, "comparing with the last slice")
        try:
            cmp = ctx.call("gcode.compare", a=against, b=tp_ref, model=for_gcode)
        except CadError as err:
            if compare_to != "last" or err.code not in _LOST:
                raise
            ctx.warn("W_SLICE_BASELINE_LOST", f"the last slice's toolpath {against} is gone ({err.code}); not compared")
            compared_to, cmp = None, None
        if cmp is not None:
            for check in cmp.checks:  # keep gcode.compare's tolerance band: slice.run's accuracy differs
                folded = dataclasses.replace(check)
                if folded.tol is None:
                    folded.tol = check_tol(check, cmp.accuracy)
                checks.append(folded)
            summary_tail = compare_summary(cmp.data)
    filament_mm3 = _filament_mm3(read, stats)
    density = _positive(material_p.get("density_g_cm3"))
    mass = _positive(filament_mm3 * density / 1000.0) if filament_mm3 and density else None
    layer_count = _positive(read.data.get("layers")) or _positive(stats.get("layers"))
    layers = int(layer_count) if layer_count and layer_count.is_integer() else None
    time_s = _positive(stats.get("time_s")) or _positive(read.data.get("time_s"))
    objects = [
        [_name(r, i), float(xy[0]), float(xy[1]), float(rot), float(mesh.volume_mm3())]
        for i, (r, (xy, rot), mesh) in enumerate(zip(object_refs, spots, placed))
    ]
    result_data = {
        "time_s": time_s,
        "filament_g": mass,
        "filament_mm3": filament_mm3,
        "layers": layers,
        "objects": {"cols": ["name", "x_mm", "y_mm", "rotation_deg", "volume_mm3"], "rows": objects},
        "placement_offset_mm": [offset[0], offset[1]],
        "rotation_deg": float(spots[0][1]),
        "effective_flow_ratio": float(flow["product"]),
        "deterministic": deterministic,
        "config_hash": config_hash(cfg),
        "slicer_version": version,
        **filling,
        **settings,
        "gcode_sha256": _gcode_digest(ctx, gcode_path),
        "compared_to": compared_to,
    }
    accuracy = {"abs_mm": 0.1, "rel": 1e-6}
    for c in checks:
        apply_status(c, accuracy)
    verdict = derive_verdict(checks, [], "incomplete" if missing else None)
    head = ", ".join(
        (
            f"{layers} layers" if layers else "layers unknown",
            _duration(time_s) if time_s else "time unknown",
            f"{mass:.2f} g" if mass else "mass unknown",
        )
    )
    if verdict:
        head = f"{verdict.upper()} {head}"
    summary = f"{head} ({slicer} {version})" + (f"; {summary_tail}" if summary_tail else "")
    entry = {
        "model": refs[0] if len(refs) == 1 and isinstance(refs[0], str) else key.split("|", 1)[0],
        "toolpath": tp_ref,
        "rid": ctx.rid,
        "printer": printer,
        "material": material,
        "slicer": slicer,
        "version": version,
        "config_hash": result_data["config_hash"],
        "gcode": files["gcode"],
        "digest": dict(tool_run.digests).get(f"out/{adapter.gcode_name}", ""),
        "time": time.time(),
    }
    if ctx.workspace.private is None:  # a slice inside a check is not the one the user's next slice is compared with
        index.put(key, entry)
    return Result(
        data=result_data,
        checks=checks,
        models={"toolpath": tp_ref},
        files=files,
        verdict=verdict,
        summary=summary[:160],
        method="slicer",
        accuracy=accuracy,
    )


def _gcode_digest(ctx: Ctx, path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            ctx.check_cancel()
            digest.update(chunk)
    return digest.hexdigest()


def _duration(seconds: float) -> str:
    s = round(seconds)
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{h}h {m}m" if h else (f"{m}m {sec}s" if m else f"{sec}s")


def _name(ref: Any, index: int) -> str:
    if isinstance(ref, str):
        return ref.split("::", 1)[0]
    return f"model{index + 1}"


def _slice(ctx: Ctx, adapter: Any, job: SliceJob, per_run_s: float, runs: int) -> tuple[Any, Any]:
    """run_tool with slicer_timeout_s per run (runs share runs x slicer_timeout_s, within the call's own time).
    A timeout of that limit names slicer_timeout_s; a failed run keeps its inputs (project 3MF, presets, the
    slicer's own logs) in one zip under .cadforai/out/ named in the message."""
    from cad_for_ai.core.tools import run_tool

    limit = per_run_s * runs
    remaining = ctx.remaining_s()
    timeout = limit if remaining is None else min(limit, remaining)
    adapter.workdirs.clear()
    try:
        return run_tool(adapter, job, ctx=ctx, timeout_s=timeout, repeat=runs)
    except CadError as err:
        if err.code == "E_TIMEOUT" and (remaining is None or limit <= remaining):
            err.msg = f"{adapter.name}: a slicer run took over slicer_timeout_s {per_run_s:g} s; killed"
            err.fix = "raise slicer_timeout_s, or run it as a job (--job)"
            err.param = "slicer_timeout_s"
            err.retry = {"slicer_timeout_s": per_run_s * 4}
        _name_inputs(ctx, adapter, err)
        raise


def _name_inputs(ctx: Ctx, adapter: Any, err: CadError) -> None:
    """A failed slicer run (E_TOOL_FAILED, E_TOOL_NO_OUTPUT, E_TOOL_SUSPECT): keep its inputs and name them in the
    message's first clause (its work folder is deleted with the call; a long message is shortened from its end)."""
    if err.code not in _TOOL_ERRORS:
        return
    kept = _keep_inputs(ctx, adapter.workdirs[-1] if adapter.workdirs else None)
    if kept:
        head, sep, rest = err.msg.partition(": ")
        err.msg = f"{head} (inputs kept in {kept}){sep}{rest}"


def _keep_inputs(ctx: Ctx, workdir: Path | None) -> str | None:
    """Zip a failed run's inputs and the slicer's own logs (not the G-code) into .cadforai/out/; its path."""
    if workdir is None or not Path(workdir).is_dir():
        return None
    found = [
        p
        for folder in (Path(workdir), Path(workdir) / "out")
        if folder.is_dir()
        for p in sorted(folder.iterdir())
        if p.is_file() and p.suffix.lower() in (".3mf", ".json", ".ini", ".log", ".stl", ".txt")
    ]
    if not found:
        return None
    try:
        path = ctx.out_path("inputs", "zip")
    except (NotImplementedError, CadError):
        return None
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in found:
            z.write(p, p.relative_to(workdir).as_posix())
    return str(ctx.workspace.rel(path))


def _compare_target(ctx: Ctx, compare_to: Any) -> str | None:
    """The toolpath ref of an explicit compare_to result id, checked before slicing (last and none: None)."""
    if compare_to in (None, "none", "last"):
        return None
    ref = str(compare_to)
    rid, _, path = ref.partition(".")
    parts = path.split(".") if path else ["models", "toolpath"]
    if len(parts) != 2 or parts[0] != "models":
        raise CadError(
            "E_PARAM_RANGE",
            f"compare_to {ref} is not a toolpath: pass a slice.run result id (r:ID or r:ID.models.toolpath)",
            "pass the id of an earlier slice.run result, or compare_to=last",
            param="compare_to",
            retry={"compare_to": rid},
        )
    try:
        workspace = ctx.workspace
    except NotImplementedError:
        return f"{rid}.models.{parts[1]}"
    if not workspace.has_result(rid):
        raise CadError(
            "E_REF_NOT_FOUND",
            f"compare_to: no stored result {rid} in this workspace",
            "pass the id of an earlier slice.run result, or compare_to=last",
            param="compare_to",
            retry={"compare_to": "last"},
        )
    models = dict(workspace.result(rid).get("models") or {})
    if not isinstance(models.get(parts[1]), str):
        raise CadError(
            "E_REF_NOT_FOUND",
            f"compare_to: {rid} has no model {parts[1]!r} (not a slice.run result?)",
            "pass the id of an earlier slice.run result, or compare_to=last",
            param="compare_to",
            allowed=sorted(models),
        )
    return f"{rid}.models.{parts[1]}"


def _result_model(ctx: Ctx, ref: str) -> str | None:
    """The model ref a stored result holds ("r:ID.models.out" -> "bracket@v3"), None when it cannot be read."""
    rid, _, path = ref.partition(".")
    role = path.split(".", 1)[1] if path.startswith("models.") else "out"
    try:
        models = dict(ctx.workspace.result(rid).get("models") or {})
    except (CadError, NotImplementedError):
        return None
    found = models.get(role)
    return found if isinstance(found, str) else None


def _arranged(
    ctx: Ctx, refs: list[Any], printer: str, printer_p: Any, centre: tuple[float, float]
) -> list[tuple[tuple[float, float], float]]:
    """Plate points and rotations of several models from print.arrange (one plate), moved by the difference
    between the printable area's centre and the printer profile's bed centre (a vendor plate offset)."""
    res = ctx.call("print.arrange", models=refs, printer=printer)
    plates = int(res.data.get("plates") or 1)
    if plates > 1:
        raise CadError(
            "E_PARAM_RANGE",
            f"the {len(refs)} models need {plates} plates; slice.run slices one plate",
            "slice fewer models per call, or use a printer profile with a larger bed_mm",
            param="model",
        )
    table = res.data.get("placed") or {}
    cols = list(table.get("cols") or ["model", "plate", "x_mm", "y_mm", "rotation_deg"])
    rows = [dict(zip(cols, row)) for row in table.get("rows") or []]
    if len(rows) != len(refs):
        raise CadError(
            "E_INTERNAL",
            f"print.arrange placed {len(rows)} of {len(refs)} models",
            "report it: print.arrange returns one placed row per model",
        )
    bed = printer_p.get("bed_mm") or [0, 0]
    dx, dy = centre[0] - float(bed[0]) / 2.0, centre[1] - float(bed[1]) / 2.0
    return [((float(r["x_mm"]) + dx, float(r["y_mm"]) + dy), float(r.get("rotation_deg") or 0.0)) for r in rows]


def _check_fits(
    placed: list[Any],
    area: tuple[float, float, float, float],
    cfg: Any,
    at_mm: Any,
    centre: tuple[float, float],
    rotate_deg: float,
) -> None:
    """E_PARAM_RANGE before slicing when a placed model leaves the printable area (OrcaSlicer would exit -50) or
    is taller than the printer prints; the retry moves it to the plate centre or turns it to fit."""
    x0, y0, x1, y1 = area
    if x1 <= x0 or y1 <= y0:
        return
    height = cfg.get("printable_height") or cfg.get("max_print_height")
    tol = 1e-6
    for mesh in placed:
        (a, b, _), (c, d, top) = mesh.bbox()
        if a < x0 - tol or b < y0 - tol or c > x1 + tol or d > y1 + tol:
            where = (
                f"the placed model spans x {a:.1f}..{c:.1f}, y {b:.1f}..{d:.1f} mm, outside the printable area "
                f"x {x0:g}..{x1:g}, y {y0:g}..{y1:g} mm"
            )
            if at_mm is not None and c - a <= x1 - x0 + tol and d - b <= y1 - y0 + tol:
                raise CadError(
                    "E_PARAM_RANGE",
                    where,
                    "move it with at_mm (the centre of its footprint)",
                    param="at_mm",
                    retry={"at_mm": [round(centre[0], 3), round(centre[1], 3)]},
                )
            retry = None
            if len(placed) == 1:
                from cad_for_ai.kernel.bed import bed_fit

                _, angle = bed_fit(mesh.arrays()[0], (x1 - x0, y1 - y0))
                if angle is not None:
                    retry = {"rotate_deg": round(rotate_deg + angle, 3)}
            raise CadError(
                "E_PARAM_RANGE",
                where,
                "turn it with rotate_deg (retry), move it with at_mm, or use a printer profile with a larger bed_mm",
                param="rotate_deg" if retry else "model",
                retry=retry,
            )
        if height not in (None, "") and float(str(height)) > 0 and top > float(str(height)) + tol:
            raise CadError(
                "E_PARAM_RANGE",
                f"the model is {top:.1f} mm tall; the printer prints {float(str(height)):g} mm",
                "lay the model down (model.transform) or use a printer profile with a taller bed_mm",
                param="model",
            )


def _blockers(ctx: Ctx, refs: list[MeshIn], source: Any, matrix: np.ndarray) -> list[Zone]:
    """Apply the exact parent placement. Use only a fixed blocker role from saved metadata."""
    digest = source.version_hash()
    result = []
    for i, ref in enumerate(refs, 1):
        mesh = ctx.load(ref, "mesh")
        zone = mesh.meta.get("zone")
        if (
            not isinstance(zone, Mapping)
            or zone.get("kind") != "support_blocker"
            or zone.get("source_hash") != digest
            or zone.get("settings") != {"enable_support": False}
        ):
            raise CadError(
                "E_PARAM_CONFLICT",
                f"support blocker {i} does not match the model",
                "recreate it with print.support_blocker on this exact revision",
                param="support_blockers",
            )
        result.append(
            Zone(
                mesh=mesh.transform(matrix),
                role="modifier",
                name=f"blocker{i}",
                support_blocker=True,
                settings={"enable_support": False},
            )
        )
    return result


def _own_tags(ctx: Ctx, tags: list[str], sources: list[Any]) -> list[list[str]]:
    """The tags for each model: one with a model in front ("lid::mount") is for that model, the others are for all."""
    own: list[list[str]] = [[] for _ in sources]
    for tag in tags:
        refused = []
        for source, mine in zip(sources, own):
            try:
                mine.append(ctx.selector(tag, source))
            except CadError as err:
                if err.code != "E_PARAM_CONFLICT":
                    raise
                refused.append(err)
        if len(refused) == len(sources):
            raise refused[0]
    return own


def _zones(
    ctx: Ctx,
    refs: list[Any],
    sources: list[Any],
    zones: Any,
    printer: str,
    matrices: list[np.ndarray],
    rotations: list[float],
) -> list[Zone]:
    """Modifier zones from print.zones, placed with their model."""
    if zones == "none" or zones is None or zones == []:
        return []
    out: list[Zone] = []
    tags = _own_tags(ctx, zones, sources) if isinstance(zones, list) else [None] * len(refs)
    for ref, own, matrix, rot in zip(refs, tags, matrices, rotations):
        if own is not None:
            if not own:
                continue
            res = ctx.call("print.zones", model=ref, source="tags", tags=own, printer=printer)
        else:
            res = ctx.call("print.zones", model=ref, source=str(zones), printer=printer)
        table = res.data.get("zones") or {}
        cols = list(table.get("cols") or ["name", "role", "direction_deg", "volume_mm3"])
        rows = [dict(zip(cols, row)) for row in table.get("rows") or []]
        models = res.models
        for i, row in enumerate(rows):
            name = str(row.get("name") or f"zone{i + 1}")
            found = models.get(f"zone_{name}")
            if found is None:
                keys = [k for k in models if k.startswith("zone_")]
                found = models.get(keys[i]) if i < len(keys) else None
            if found is None:
                raise CadError(
                    "E_INTERNAL",
                    f"print.zones listed zone {name} without its model zone_{name}",
                    "report it: print.zones returns models.zone_<name> per zone",
                )
            mesh = ctx.load(found, "mesh") if isinstance(found, str) else found
            direction = row.get("direction_deg")
            out.append(
                Zone(
                    mesh=mesh.transform(matrix),
                    role="modifier" if str(row.get("role") or "solid") == "modifier" else "solid",
                    direction_deg=None if direction is None else float(direction) + float(rot),
                    name=name,
                )
            )
    return out


def _toolpath(ctx: Ctx, read: Result) -> Any:
    found = read.models.get("out")
    if found is None:
        raise CadError("E_INTERNAL", "gcode.read returned no toolpath (models.out)", "report it")
    return ctx.load(found, "toolpath") if isinstance(found, str) else found


def _positive(value: Any) -> float | None:
    """Zero estimates on a toolpath with verified extrusion are missing evidence."""
    return float(value) if type(value) in (float, int) and math.isfinite(value) and value > 0 else None


def _filament_mm3(read: Result, stats: dict[str, Any]) -> float | None:
    """The extruded volume: gcode.read's (every flow multiplier, M221 included), else the slicer's cm3."""
    value = _positive(read.data.get("extruded_mm3"))
    if value is not None:
        return value
    cm3 = _positive(stats.get("filament_cm3"))
    return _positive(cm3 * 1000.0) if cm3 else None


def _fill_guard(
    ctx: Ctx,
    toolpath: Any,
    model: Any,
    geom: LayerGeometry,
    layer: dict[str, float],
    flow: float,
    lift: float,
    files: dict[str, str],
) -> dict[str, Any]:
    """gcode.fill for every judged layer (`model` in the frame the toolpath's plate transform expects), judged by
    quirks.fill_guard on the placed geometry; raises E_SLICE_FILL_GUARD for low layers without a geometry reason
    and preserves coverage evidence from the same calculation."""
    fill = ctx.call("gcode.fill", toolpath=toolpath, model=model, min_ratio=ALL_JUDGED)
    # ALL_JUDGED is a sentinel used to ask for layer rows. Its deliberately
    # high threshold is never a user requirement. Keep the actual evidence.
    metrics = {
        f"fill_{key}": fill.data.get(key)
        for key in (
            "layers_total",
            "layers_compared",
            "layers_in_minimum",
            "layers_excluded",
            "missing_layers",
            "min_ratio",
            "layer_reasons",
        )
    }
    if fill.files.get("per_layer"):
        files["per_layer"] = fill.files["per_layer"]
    table = fill.data.get("low_layers") or {}
    cols = list(table.get("cols") or ["z_mm", "extruded_mm3", "expected_mm3", "ratio", "reason"])
    rows = [dict(zip(cols, row)) for row in table.get("rows") or []]
    if not rows:
        return {**metrics, "fill_guard_low_layers": 0}
    verdict = fill_guard(
        rows,
        geom,
        top_layers=int(layer["top"]),
        bottom_layers=int(layer["bottom"]),
        width_mm=float(layer["width_mm"]),
        flow=flow,
        lift_mm=lift,
    )
    if verdict.unexplained:
        n = len(verdict.unexplained)
        shown = ", ".join(f"z {z:g} mm {r:.3f} of {p:.3f}" for z, r, p in verdict.unexplained[:2])
        more = f" and {n - 2} more" if n > 2 else ""
        raise CadError(
            "E_SLICE_FILL_GUARD",
            f"{n} layer(s) over {FILL_TOL:.0%} below the predicted fill, no reason (G-code {files['gcode']}): "
            f"{shown}{more}",
            CODES["E_SLICE_FILL_GUARD"]["fix"],
            log=files["log"],
        )
    return {**metrics, "fill_guard_low_layers": len(verdict.explained)}


def _baseline(index: Any, key: str, compare_to: Any, target: str | None) -> tuple[str | None, str | None]:
    """(compared_to, toolpath ref to compare with) for compare_to last / none / a result (`target`: its checked
    toolpath ref)."""
    if compare_to in (None, "none"):
        return None, None
    if compare_to == "last":
        last = index.get(key)
        if not isinstance(last, dict) or not last.get("toolpath"):
            return None, None
        return str(last.get("rid") or last["toolpath"]), str(last["toolpath"])
    ref = str(compare_to)
    return ref.split(".", 1)[0], target or f"{ref.split('.', 1)[0]}.models.toolpath"


def _settings_ignored(ctx: Ctx, cfg: Any, dump: dict[str, str]) -> dict[str, Any]:
    """Warn when settings passed to the slicer are missing from its G-code's config block (an unknown key) or
    read there with another value (0.4 for a percent key reads 0.4%)."""
    if not dump:
        return {"settings_match": None, "settings_unreported": len(cfg.flat()), "settings_different": None}
    missing, differing = settings_differences(cfg, dump)
    result = {
        "settings_match": False if differing else None if missing else True,
        "settings_unreported": len(missing),
        "settings_different": len(differing),
    }
    if not missing and not differing:
        return result
    parts = [f"{k} {ours!r} read as {theirs!r}" for k, ours, theirs in differing[:3]]
    if missing:
        parts.append("not known: " + ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else ""))
    ctx.warn(
        "W_SLICE_SETTINGS_IGNORED",
        f"{len(missing) + len(differing)} setting(s) not used as passed: " + "; ".join(parts),
        keys=[k for k, _, _ in differing[:20]] + missing[:20],
    )
    return result
