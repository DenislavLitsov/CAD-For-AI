# part.defeature

Remove feature faces (blends, chamfers, holes, bosses); the neighbours close the gap.

**Beta** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `faces` | `FaceSel` | required | the faces to remove: names, a selector such as faces(of=round), or refs from measure.features rows. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `faces_removed` | count | scalar | faces removed |
| `volume_mm3` | mm3 | scalar | volume after defeaturing |
| `volume_change_mm3` | mm3 | scalar | volume after minus volume before |

## Interpretation

BRepAlgoAPI_Defeaturing; neighbouring faces keep their names. Remove whole features: a blend chain or a
hole wall without the faces it closes against fails (E_GEOM_OP_FAILED). Beta gap: partial features are
not completed automatically, and measure.features rows are taken by their face refs only.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.defeature --json -` send just `params` on stdin.

```json
{
  "op": "part.defeature",
  "params": {
    "faces": "faces(of=round)",
    "model": "fixture:bracket"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "faces_removed": 4,
    "volume_change_mm3": 27.47,
    "volume_mm3": 18571.68
  },
  "method": "exact_brep",
  "models": {
    "out": "bracket@v1"
  },
  "ok": true,
  "op": "part.defeature@1.0.0",
  "summary": "faces_removed 4, volume_mm3 18571.68, volume_change_mm3 27.47"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 18571.681469 | 0.001 |

## Verification

- [`tests/ops/part/test_defeature.py::test_removing_the_bracket_blends`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_defeature.py)
- [`tests/ops/part/test_defeature.py::test_removing_the_hole_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_defeature.py)
- [`tests/ops/part/test_defeature.py::test_removing_a_face_that_closes_nothing_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_defeature.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.defeature --format json`
