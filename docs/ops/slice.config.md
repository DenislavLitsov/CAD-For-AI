# slice.config

Effective slicer settings: presets, profiles and overrides merged, each with its source.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `slicer` | `orca\|prusa` | `"orca"` | the slicer. |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | FDM printer profile. |
| `material` | `ProfileRef` | `"material:pla"` | filament profile. |
| `process` | `ProfileRef \| None` | `null` | slicer preset (slicer:<id>); its inherits chain starts at the vendor preset. |
| `overrides` | `dict` | `{}` | native slicer keys, applied last ("40%" for percent keys). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `keys` | count | scalar | native settings set by the presets, profiles and overrides |
| `config_hash` | str | scalar | sha256 (16 hex digits) of the canonical configuration |
| `effective_flow_ratio` | ratio | scalar | filament x process flow x firmware M221 (flow_stacking) |
| `plate_offset_mm` | mm | vec2 | lowest corner of the printable area; 0, 0 on a plain bed |
| `sources` | table | table | every native key: key value source |
| `changed_from_vendor` | count | scalar | keys not taken from the vendor preset (set by profiles, presets, overrides) |

## Interpretation

Later layers win: vendor preset, printer, material, rest of the chain (each preset its own keys),
overrides, adapter (no thumbnails). Flow = filament x process x last M221. Runs no slicer.

[Diagnostics](../errors.md) include `E_PROFILE_INVALID`, `E_PROFILE_NOT_FOUND`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_SCRIPTS_DISABLED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai slice.config --json -` send just `params` on stdin.

```json
{
  "op": "slice.config",
  "params": {
    "slicer": "orca"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-12
  },
  "data": {
    "changed_from_vendor": 33,
    "config_hash": "13499f397b8c6dfb",
    "effective_flow_ratio": 1,
    "keys": 48,
    "plate_offset_mm": [
      0,
      0
    ],
    "sources": {
      "cols": [
        "key",
        "value",
        "source"
      ],
      "rows": [
        [
          "thumbnails",
          "",
          "adapter"
        ],
        [
          "cool_plate_temp",
          "60",
          "material:pla"
        ],
        [
          "cool_plate_temp_initial_layer",
          "60",
          "material:pla"
        ],
        [
          "eng_plate_temp",
          "60",
          "material:pla"
        ],
        [
          "eng_plate_temp_initial_layer",
          "60",
          "material:pla"
        ],
        [
          "filament_density",
          "1.24",
          "material:pla"
        ],
        [
          "filament_type",
          "PLA",
          "material:pla"
        ],
        [
          "hot_plate_temp",
          "60",
          "material:pla"
        ],
        [
          "hot_plate_temp_initial_layer",
          "60",
          "material:pla"
        ],
        [
          "nozzle_temperature",
          "210",
          "material:pla"
        ],
        [
          "nozzle_temperature_initial_layer",
          "210",
          "material:pla"
        ],
        [
          "textured_plate_temp",
          "60",
          "material:pla"
        ]
      ]
    }
  },
  "method": "analytic",
  "ok": true,
  "op": "slice.config@1.0.0",
  "summary": "orca: 48 keys, 33 not from slicer:orca_base; flow 1; plate offset (0, 0) mm",
  "truncated": {
    "data.sources": [
      12,
      48
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `effective_flow_ratio` | 1.0 | 1e-09 |
| `plate_offset_mm` | [0.0, 0.0] | 1e-09 |

## Example 2

flow multipliers multiply: 0.95 x 0.98 = 0.931

Pass this object to the MCP tool `cad_call`. For `cadforai slice.config --json -` send just `params` on stdin.

```json
{
  "op": "slice.config",
  "params": {
    "overrides": {
      "filament_flow_ratio": 0.95,
      "print_flow_ratio": 0.98
    },
    "process": "slicer:orca_fine",
    "slicer": "orca"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `effective_flow_ratio` | 0.931 | 1e-09 |

## Verification

- [`tests/ops/slice/test_config.py::test_default_config_sources`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_inherits_chain_records_sources`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_child_preset_adds_only_its_own_keys`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_flow_product`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_last_m221_wins`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_vendor_plate_offset`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_not_an_fdm_printer_or_filament`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_thumbnails_forced_off`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_prusa_config`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_wrong_slicer_preset`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)
- [`tests/ops/slice/test_config.py::test_envelope_is_compact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_config.py)

[Related operations](../capabilities.md#slice) · [Agent guide](../agent-guide.md) · `cadforai describe slice.config --format json`
