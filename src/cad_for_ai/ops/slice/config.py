"""slice.config: the effective slicer configuration, each value with its source (section 8.12)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import SliceJob
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ProfileRef
from cad_for_ai.lib.slicers import orca, prusa  # noqa: F401 - registers the slicer adapters (tools)
from cad_for_ai.lib.slicers.base import adapter_for, require_fdm
from cad_for_ai.lib.slicers.effective import config_hash, sources_table


@op(
    "slice.config",
    version="1.0.0",
    returns={
        "keys": Metric("count", "native settings set by the presets, profiles and overrides", priority=0),
        "config_hash": Metric("str", "sha256 (16 hex digits) of the canonical configuration"),
        "effective_flow_ratio": Metric("ratio", "filament x process flow x firmware M221 (flow_stacking)", priority=0),
        "plate_offset_mm": Metric(
            "mm", "lowest corner of the printable area; 0, 0 on a plain bed", shape="vec2", priority=0
        ),
        "sources": Metric("table", "every native key: key value source", shape="table"),
        "changed_from_vendor": Metric(
            "count", "keys not taken from the vendor preset (set by profiles, presets, overrides)", priority=0
        ),
    },
    cost="instant",
    stability="stable",
    errors=("E_PROFILE_INVALID", "E_PROFILE_NOT_FOUND", "E_PARAM_TYPE", "E_PARAM_RANGE", "E_SCRIPTS_DISABLED"),
    keywords=(
        "slicer settings",
        "nozzle diameter",
        "nozzle size",
        "effective config",
        "orcaslicer",
        "prusaslicer",
        "flow ratio",
        "bed offset",
        "inherits",
        "preset",
    ),
    validated_by=(
        "tests/ops/slice/test_config.py::test_default_config_sources",
        "tests/ops/slice/test_config.py::test_inherits_chain_records_sources",
        "tests/ops/slice/test_config.py::test_child_preset_adds_only_its_own_keys",
        "tests/ops/slice/test_config.py::test_flow_product",
        "tests/ops/slice/test_config.py::test_last_m221_wins",
        "tests/ops/slice/test_config.py::test_vendor_plate_offset",
        "tests/ops/slice/test_config.py::test_not_an_fdm_printer_or_filament",
        "tests/ops/slice/test_config.py::test_thumbnails_forced_off",
        "tests/ops/slice/test_config.py::test_prusa_config",
        "tests/ops/slice/test_config.py::test_wrong_slicer_preset",
        "tests/ops/slice/test_config.py::test_envelope_is_compact",
    ),
    examples=[
        Example(
            {"slicer": "orca"}, expect={"effective_flow_ratio": (1.0, 1e-9), "plate_offset_mm": ([0.0, 0.0], 1e-9)}
        ),
        Example(
            {
                "slicer": "orca",
                "process": "slicer:orca_fine",
                "overrides": {"filament_flow_ratio": 0.95, "print_flow_ratio": 0.98},
            },
            expect={"effective_flow_ratio": (0.931, 1e-9)},
            note="flow multipliers multiply: 0.95 x 0.98 = 0.931",
        ),
    ],
)
def config(
    ctx: Ctx,
    slicer: Literal["orca", "prusa"] = "orca",
    printer: ProfileRef = "printer:fdm_generic_0.4",
    material: ProfileRef = "material:pla",
    process: ProfileRef | None = None,
    overrides: dict = {},  # noqa: B006 - the documented signature; never mutated
) -> Result:
    """Effective slicer settings: presets, profiles and overrides merged, each with its source.

    Args:
        slicer: the slicer.
        printer: FDM printer profile.
        material: filament profile.
        process: slicer preset (slicer:<id>); its inherits chain starts at the vendor preset.
        overrides: native slicer keys, applied last ("40%" for percent keys).

    Notes:
        Later layers win: vendor preset, printer, material, rest of the chain (each preset its own keys),
        overrides, adapter (no thumbnails). Flow = filament x process x last M221. Runs no slicer.
    """
    adapter = adapter_for(slicer)
    printer_p, material_p = ctx.profile(printer), ctx.profile(material)
    require_fdm(printer, printer_p, material, material_p)
    job = SliceJob(
        models=(),
        printer=printer_p,
        material=material_p,
        process=ctx.profile(process) if process else None,
        overrides=dict(overrides or {}),
    )
    adapter.check_programs(job, ctx.settings)
    cfg = adapter.config(job)
    flow = adapter.flow(cfg)
    offset = adapter.plate_offset(cfg)
    changed = cfg.changed_from_vendor()
    summary = (
        f"{slicer}: {len(cfg.sections)} keys, {len(changed)} not from {cfg.vendor_source}; flow "
        f"{flow['product']:.4g}; plate offset ({offset[0]:g}, {offset[1]:g}) mm"
    )
    return Result(
        summary=summary,
        data={
            "keys": len(cfg.sections),
            "config_hash": config_hash(cfg),
            "effective_flow_ratio": flow["product"],
            "plate_offset_mm": [offset[0], offset[1]],
            "sources": sources_table(cfg),
            "changed_from_vendor": len(changed),
        },
        method="analytic",
        accuracy={"rel": 1e-12},
    )
