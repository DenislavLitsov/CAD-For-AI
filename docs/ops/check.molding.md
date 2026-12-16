# check.molding

Can it be injection moulded? Draft, undercuts, walls, thick zones, sharp corners.

**Beta** · version 1.2.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part (a B-rep keeps its names). |
| `pull` | `Dir3` | `"+z"` | the direction the mould opens. |
| `parting` | `auto \| float` | `"auto"` | "auto" or the parting height (mm) along pull. |
| `min_draft_deg` | `float deg >=0 <=90` | `1.0` | draft every face needs (or the profile's, if larger). |
| `molding` | `ProfileRef` | `"molding:generic_abs"` | moulding profile. |
| `wall_basis` | `measured\|profile` | `"measured"` | measured uses the median local wall. Profile uses the profile's nominal_wall_mm. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `molding` | ref | scalar | effective molding process profile |
| `wall_basis` | enum | scalar | source of the nominal wall used for thick zones and corner radii |
| `nominal_wall_mm` | mm | scalar | wall reference used by the thickness and corner rules |
| `median_wall_mm` | mm | scalar | median measured wall sample, null if unavailable |
| `draft_limit_deg` | deg | scalar | effective minimum including the selected profile floor |
| `corner_limit_mm` | mm | scalar | minimum internal fillet radius used |
| `thick_limit_mm` | mm | scalar | sample thickness above which a zone is reported |
| `area_below_draft_mm2` | mm2 | scalar | area drafted less than the draft limit (measure.draft) |
| `undercut_area_mm2` | mm2 | scalar | surface neither mould half releases |
| `wall_min_mm` | mm | scalar | thinnest wall (exact rays across the walls) |
| `wall_max_mm` | mm | scalar | thickest wall (inscribed spheres) |
| `wall_ratio` | ratio | scalar | wall_max_mm / wall_min_mm |
| `sharp_internal_corners` | count | scalar | concave creases and fillets under min_corner_r_ratio x wall |
| `thick_zones` | count | scalar | places thicker than max_thick_ratio x the selected wall reference |

## Interpretation

Draft from measure.draft; undercut = surface neither half releases. Beta: no flow or cooling; fillets
are found on labelled meshes and B-reps only.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PROFILE_INVALID`, `MOLD_DRAFT`, `MOLD_UNDERCUT`, `MOLD_THIN_WALL`, `MOLD_THICK_ZONE`, `MOLD_SHARP_CORNER`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.molding --json -` send just `params` on stdin.

```json
{
  "op": "check.molding",
  "params": {
    "model": "fixture:side_hole_wall"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 1e-06,
    "abs_mm": 0.12,
    "undercut_area_mm2": 1e-06,
    "voxel_mm": 0.24,
    "wall_min_mm": 0.001,
    "wall_ratio": 0.0242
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
        "mold.area_below_draft_mm2",
        "fail",
        975.729,
        0,
        -975.729
      ],
      [
        "mold.undercut_area_mm2",
        "fail",
        62.731,
        0,
        -62.731
      ],
      [
        "mold.wall_min_mm",
        "pass",
        5,
        1.2,
        3.8
      ],
      [
        "mold.wall_max_mm",
        "warn",
        5.03,
        3.5,
        -1.53
      ],
      [
        "mold.wall_ratio",
        "pass",
        1.005,
        2,
        0.995
      ],
      [
        "mold.thick_zones",
        "pass",
        0,
        0,
        0
      ],
      [
        "mold.sharp_internal_corners",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "area_below_draft_mm2": 975.729,
    "corner_limit_mm": 2.5,
    "draft_limit_deg": 1,
    "median_wall_mm": 5,
    "molding": "molding:generic_abs",
    "nominal_wall_mm": 5,
    "sharp_internal_corners": 0,
    "thick_limit_mm": 10,
    "thick_zones": 0,
    "undercut_area_mm2": 62.731,
    "wall_basis": "measured",
    "wall_max_mm": 5.03,
    "wall_min_mm": 5,
    "wall_ratio": 1.005
  },
  "findings": {
    "n": 5,
    "top": [
      {
        "at": [
          0,
          2.5,
          10
        ],
        "code": "MOLD_DRAFT",
        "hint": "387.8 mm2 drafted under 1 deg (least 0): taper it along the pull",
        "limit": 1,
        "ref": "wall.side[+y]",
        "sev": "fail",
        "size": 387.793,
        "unit": "deg",
        "value": 0
      },
      {
        "at": [
          0,
          -2.5,
          10
        ],
        "code": "MOLD_DRAFT",
        "hint": "387.8 mm2 drafted under 1 deg (least 0): taper it along the pull",
        "limit": 1,
        "ref": "wall.side[-y]",
        "sev": "fail",
        "size": 387.793,
        "unit": "deg",
        "value": 0
      },
      {
        "at": [
          10,
          0,
          10
        ],
        "code": "MOLD_DRAFT",
        "hint": "100.1 mm2 drafted under 1 deg (least 0): taper it along the pull",
        "limit": 1,
        "ref": "wall.side[+x]",
        "sev": "fail",
        "size": 100.072,
        "unit": "deg",
        "value": 0
      },
      {
        "at": [
          -10,
          0,
          10
        ],
        "code": "MOLD_DRAFT",
        "hint": "100.1 mm2 drafted under 1 deg (least 0): taper it along the pull",
        "limit": 1,
        "ref": "wall.side[-x]",
        "sev": "fail",
        "size": 100.072,
        "unit": "deg",
        "value": 0
      },
      {
        "at": [
          0.53,
          1.53,
          8.08
        ],
        "code": "MOLD_UNDERCUT",
        "count": 72,
        "extent": [
          -1.93,
          -2.36,
          8.07,
          1.93,
          2.36,
          11.93
        ],
        "hint": "no mould half releases it: add a side action or open it along the pull",
        "ref": "hole.wall",
        "sev": "fail",
        "size": 62.731,
        "z_mm": [
          8.07,
          11.93
        ]
      }
    ]
  },
  "method": "voxel",
  "ok": true,
  "op": "check.molding@1.2.0",
  "summary": "FAIL draft 975.7 mm2 under 1 deg; undercut 62.73 mm2; wall 5-5.03 mm",
  "verdict": "fail"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `undercut_area_mm2` | 62.731 | 0.001 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai check.molding --json -` send just `params` on stdin.

```json
{
  "op": "check.molding",
  "params": {
    "min_draft_deg": 1.0,
    "model": "fixture:draft_box"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_below_draft_mm2` | 0.0 | 1e-06 |

## Verification

- [`tests/ops/check/test_molding.py::test_sharp_internal_corners`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)
- [`tests/ops/check/test_molding.py::test_side_hole_is_an_undercut`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)
- [`tests/ops/check/test_molding.py::test_hollow_sphere_wall_ratio`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)
- [`tests/ops/check/test_molding.py::test_undrafted_box_area_below_draft`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)
- [`tests/ops/check/test_molding.py::test_one_degree_draft_against_two_rules`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)
- [`tests/ops/check/test_molding.py::test_thin_wall_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)
- [`tests/ops/check/test_molding.py::test_nominal_wall_choice_controls_thick_zones`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_molding.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.molding --format json`
