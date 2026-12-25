# slice.run

Slice models on one plate with OrcaSlicer or PrusaSlicer; guard and compare the G-code.

**Stable** · version 1.1.0

Accepted model kinds include mesh, brep, asm.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn \| AsmIn \| list[MeshIn]` | required | solid, list to arrange, or a saved print.plate with fixed positions. |
| `slicer` | `orca\|prusa` | `"orca"` | the slicer. |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | FDM printer. |
| `material` | `ProfileRef` | `"material:pla"` | filament. |
| `process` | `ProfileRef \| None` | `null` | slicer preset. |
| `overrides` | `dict` | `{}` | native keys, last ("40%"). |
| `zones` | `intents\|auto\|none \| list[str]` | `"none"` | intents, auto, none or ["tag", ...]; "lid::tag" is for the model lid only. |
| `rotate_deg` | `float deg` | `0` | turn about Z. |
| `at_mm` | `tuple[float, float] mm \| None` | `null` | footprint centre (default: plate centre). |
| `runs` | `int >=1 <=10` | `1` | runs compared for determinism. |
| `slicer_timeout_s` | `float s >0` | `900` | limit per slicer run. |
| `compare_to` | `last\|none \| ResultRef` | `"last"` | last, none or a result id. |
| `min_fill_ratio` | `float ratio >0 \| None` | `null` | optional minimum extruded to expected volume ratio on layers without exceptions. |
| `min_fill_layers` | `int >=1 \| None` | `null` | require at least this many layers contributing to the minimum. |
| `require_settings_match` | `bool` | `false` | require the G-code configuration to report all requested keys with matching values. |
| `support_blockers` | `list[MeshIn] \| None` | `null` | print.support_blocker zone references for one source model. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `time_s` | s | scalar | positive print time estimate, null when unavailable |
| `filament_g` | g | scalar | extruded volume x material density, null when either is unknown |
| `filament_mm3` | mm3 | scalar | extruded volume including flow multipliers, null when unavailable |
| `layers` | count | scalar | printed layers |
| `objects` | table | table | per object: name x_mm y_mm rotation_deg volume_mm3 |
| `placement_offset_mm` | mm | vec2 | walls' shift from where the model was placed |
| `rotation_deg` | deg | scalar | turn about Z of the (first) model |
| `effective_flow_ratio` | ratio | scalar | filament x process x firmware M221 flow |
| `deterministic` | bool | scalar | runs >= 2: normalised G-code identical; null for one run |
| `config_hash` | str | scalar | hash of the effective configuration |
| `slicer_version` | str | scalar | from the G-code header |
| `fill_guard_low_layers` | count | scalar | low layers with a geometry reason |
| `fill_layers_total` | count | scalar | layers examined during the model comparison including missing layers |
| `fill_layers_compared` | count | scalar | layers compared including geometry exceptions |
| `fill_layers_in_minimum` | count | scalar | compared layers contributing to the minimum |
| `fill_layers_excluded` | count | scalar | layers not compared |
| `fill_missing_layers` | count | scalar | model layers absent from the toolpath |
| `fill_min_ratio` | ratio | scalar | lowest measured fill without geometry exceptions, null when unavailable |
| `fill_layer_reasons` | table | table | reasons and counts for excluded layers and exceptions |
| `unprinted_mm3` | mm3 | scalar | model volume left out, under two lines thick (findings: where), null when a setting changes the outlines |
| `settings_match` | bool | scalar | settings agree with the G-code, null when evidence is incomplete |
| `settings_unreported` | count | scalar | requested keys absent from the G-code settings block |
| `settings_different` | count | scalar | reported values differing from the effective configuration |
| `gcode_sha256` | str | scalar | SHA-256 of the exact kept G-code bytes, including comments |
| `compared_to` | ref | scalar | result id compared with (null: none) |

## Interpretation

Compares every layer of the model with the G-code. A lost layer or part, or less than nine tenths of the least
plastic of a right layer, stops the call. A smaller loss warns (GCODE_LOW_FILL): compare two runs. Some lost
infill shows only against a good slice (compare_to). Places too thin for the slicer fail; tips, dots, strips of
one layer warn. Missing evidence for a requested check gives incomplete. files.per_layer: fill ratios. Never
contacts a printer.

[Diagnostics](../errors.md) include `E_SCRIPTS_DISABLED`, `E_TOOL_MISSING`, `E_TOOL_FAILED`, `E_TOOL_NO_OUTPUT`, `E_TOOL_SUSPECT`, `E_SLICE_FILL_GUARD`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_PROFILE_NOT_FOUND`, `E_REF_NOT_FOUND`, `E_SCHEMA_INVALID`, `E_TIMEOUT`, `SLICE_NOT_PRINTED`, `GCODE_LOW_FILL`, `GCODE_HIGH_FILL`.

## Example 1

manual: needs OrcaSlicer 2.4 (a live slice); 20 mm cube at 0.2 mm -> 100 layers

Pass this object to the MCP tool `cad_call`. For `cadforai slice.run --json -` send just `params` on stdin.

```json
{
  "op": "slice.run",
  "params": {
    "model": "fixture:cube:size_mm=20",
    "overrides": {
      "sparse_infill_density": "100%"
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.1,
    "rel": 1e-06
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "slice.unprinted_mm3",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "compared_to": null,
    "config_hash": "7a3a95eefecaf560",
    "deterministic": null,
    "effective_flow_ratio": 1,
    "filament_g": 9.936,
    "filament_mm3": 8012.51,
    "fill_guard_low_layers": 0,
    "fill_layers_compared": 100,
    "fill_layers_excluded": 0,
    "fill_layers_in_minimum": 98,
    "fill_layers_total": 100,
    "fill_min_ratio": 1.0017,
    "fill_missing_layers": 0,
    "layers": 100,
    "objects": {
      "cols": [
        "name",
        "x_mm",
        "y_mm",
        "rotation_deg",
        "volume_mm3"
      ],
      "rows": [
        [
          "fixture:cube:size_mm=20",
          110,
          110,
          0,
          8000
        ]
      ]
    },
    "placement_offset_mm": [
      0,
      0
    ],
    "rotation_deg": 0,
    "settings_different": 0,
    "settings_match": true,
    "settings_unreported": 0,
    "slicer_version": "2.4.2",
    "time_s": 4532,
    "unprinted_mm3": 0
  },
  "files": {
    "gcode": ".cadforai/out/r-<id>-plate.gcode",
    "log": ".cadforai/logs/r-<id>.txt",
    "per_layer": ".cadforai/out/r-<id>-per_layer.csv",
    "project_3mf": ".cadforai/out/r-<id>-project.3mf"
  },
  "method": "slicer",
  "models": {
    "toolpath": "cube-toolpath@v1"
  },
  "more": [
    "data.fill_layer_reasons"
  ],
  "ok": true,
  "op": "slice.run@1.1.0",
  "summary": "PASS 100 layers, 1h 15m, 9.94 g (orca 2.4.2)",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `layers` | 100 | 0 |
| `effective_flow_ratio` | 1 | 1e-06 |
| `fill_missing_layers` | 0 | 0 |
| `fill_layers_total` | 100 | 0 |

## Verification

- [`tests/ops/slice/test_run.py::test_argv_and_project`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_recorded_output_collected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_second_slice_compares_with_first`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_compare_to_none_skips`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_fill_guard_first_layer_ignored`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_a_layer_with_narrow_gaps_is_judged_by_the_others`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_two_models_arranged`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_zones_become_modifier_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_support_blockers_follow_parent`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_toolpath_outside_model_is_suspect`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_exit_minus_24_decoded`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_runs_determinism`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_compare_to_a_result`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_model_too_big_and_conflicts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_missing_slicer`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_slices_index_entry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_gcode_ops_get_the_plate_transform`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_turned_footprint_centred_on_at_mm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_not_an_fdm_printer_or_filament`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_failed_run_keeps_its_inputs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_slicer_timeout_names_slicer_timeout_s`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_settings_read_otherwise_warn`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_required_fill_and_settings_evidence`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_lost_layers_are_refused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_a_missing_part_of_a_plate_is_refused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_a_fin_that_is_not_printed_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_a_layer_that_lost_lines_is_refused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_a_small_loss_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/ops/slice/test_run.py::test_pointed_parts_lose_only_their_tip`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)
- [`tests/integration/test_slice_dropout.py::test_slice_reports_actual_coverage_and_kept_bytes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_slice_dropout.py)

[Related operations](../capabilities.md#slice) · [Agent guide](../agent-guide.md) · `cadforai describe slice.run --format json`
