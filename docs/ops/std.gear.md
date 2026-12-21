# std.gear

Extrude a spur gear or matching rack with ideal flanks and sharp roots.

**Stable** · version 1.3.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `kind` | `spur\|rack` | `"spur"` | spur on Z or rack along X. |
| `module_mm` | `float mm >0` | `1` | transverse module. |
| `teeth` | `int` | `20` | tooth count. |
| `width_mm` | `float mm >0` | `5` | face width along +Z. |
| `pressure_deg` | `float deg` | `20` | reference pressure angle. |
| `profile_shift` | `float` | `0` | displacement in modules. |
| `backlash_mm` | `float mm >=0` | `0` | pitch thickness removed from this gear. |
| `bore_mm` | `float mm >=0` | `0` | spur shaft hole diameter. |
| `kernel` | `mesh\|brep` | `"mesh"` | triangle mesh or B-rep. |
| `flank_tol_mm` | `float mm >0 \| None` | `null` | mesh spur flank interpolation target. Defaults to 0.000001 mm, capped by the mesh tolerance. |
| `min_rim_mm` | `float mm >=0 \| None` | `null` | minimum radial material required from bore to root, including the interpolation allowance. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | spur pitch diameter |
| `tip_d_mm` | mm | scalar | spur outside diameter |
| `root_d_mm` | mm | scalar | spur root diameter |
| `base_d_mm` | mm | scalar | spur base circle |
| `tooth_thickness_mm` | mm | scalar | thickness at reference pitch |
| `pitch_mm` | mm | scalar | circular or linear pitch |
| `length_mm` | mm | scalar | rack length |
| `base_pitch_mm` | mm | scalar | pitch along the line of action |
| `tip_width_mm` | mm | scalar | tooth width across the rack tip or arc length at the spur tip |
| `root_gap_mm` | mm | scalar | space between teeth at the root, measured along the rack or root circle |
| `rim_mm` | mm | scalar | nominal radial material between a supplied bore and the tooth root |
| `rim_lower_mm` | mm | scalar | radial material after allowing for the root interpolation tolerance |

## Interpretation

Read accuracy.flank_tol_mm for the spur target. Thin rims reduce the mesh tolerance automatically.
The radial check concerns ideal geometry. It excludes root fillets, cutter undercut and loading.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.gear --json -` send just `params` on stdin.

```json
{
  "op": "std.gear",
  "params": {
    "module_mm": 2
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01,
    "flank_tol_mm": 1e-06
  },
  "data": {
    "base_d_mm": 37.588,
    "base_pitch_mm": 5.904,
    "pitch_d_mm": 40,
    "pitch_mm": 6.283,
    "root_d_mm": 35,
    "root_gap_mm": 2.227,
    "tip_d_mm": 44,
    "tip_width_mm": 1.39,
    "tooth_thickness_mm": 3.142
  },
  "method": "tess",
  "models": {
    "out": "gear1@v1"
  },
  "ok": true,
  "op": "std.gear@1.3.0",
  "summary": "spur, 20 teeth, module 2 mm, pitch 6.28319 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pitch_d_mm` | 40 | 0 |
| `tip_d_mm` | 44 | 0 |
| `root_d_mm` | 35 | 0 |
| `base_d_mm` | 37.5877 | 0.0001 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai std.gear --json -` send just `params` on stdin.

```json
{
  "op": "std.gear",
  "params": {
    "kind": "rack",
    "teeth": 5
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `length_mm` | 15.708 | 0.001 |

## Example 3

A demonstration gear with a lighter mesh and the same nominal diameters.

Pass this object to the MCP tool `cad_call`. For `cadforai std.gear --json -` send just `params` on stdin.

```json
{
  "op": "std.gear",
  "params": {
    "bore_mm": 5,
    "flank_tol_mm": 0.0001,
    "module_mm": 1,
    "teeth": 36
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pitch_d_mm` | 36 | 0 |
| `tip_d_mm` | 38 | 0 |

## Example 4

The gear fits its bore but fails the specified radial rim requirement.

Pass this object to the MCP tool `cad_call`. For `cadforai std.gear --json -` send just `params` on stdin.

```json
{
  "op": "std.gear",
  "params": {
    "bore_mm": 15,
    "min_rim_mm": 1.5,
    "module_mm": 1,
    "teeth": 20
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rim_mm` | 1.25 | 1e-08 |
| `root_d_mm` | 17.5 | 1e-08 |

## Verification

- [`tests/ops/std/test_gear.py::test_spur`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_gear.py)
- [`tests/ops/std/test_gear.py::test_rack`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_gear.py)
- [`tests/ops/std/test_gear.py::test_mating_pair_rolls_without_overlap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_gear.py)
- [`tests/ops/std/test_gear.py::test_spur_flank_sampling_bound`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_gear.py)
- [`tests/ops/std/test_gear.py::test_thin_rim_stays_connected_and_bounded`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_gear.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.gear --format json`
