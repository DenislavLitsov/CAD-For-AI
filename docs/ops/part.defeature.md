# part.defeature

Remove feature faces (blends, chamfers, holes, bosses); the neighbours close the gap.

**Beta** · version 1.2.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `faces` | `FaceSel` | required | the faces to remove: names, a selector such as faces(of=round), or refs from measure.features rows. |
| `hole_policy` | `require_all\|complete\|selected` | `"require_all"` | require every related hole face, complete the recognised hole, or edit only selected faces. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `faces_removed` | count | scalar | faces removed |
| `volume_mm3` | mm3 | scalar | volume after defeaturing |
| `volume_change_mm3` | mm3 | scalar | volume after minus volume before |
| `removed_refs` | ref | list | input face references removed |
| `added_refs` | ref | list | extra hole references included by explicit completion |
| `inferred_refs` | ref | list | hole members verified from circular topology on an unnamed import |
| `neighbours` | table | table | original adjacent references and whether the same name is still present |

## Interpretation

Check removed_refs, inferred_refs and neighbours. Imports require complete circular boundaries
on one axis. Selecting just a floor with hole_policy=selected may open a through-hole.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `E_PARAM_CONFLICT`.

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
    "added_refs": [],
    "faces_removed": 4,
    "inferred_refs": [],
    "neighbours": {
      "cols": [
        "ref",
        "name_retained"
      ],
      "rows": [
        [
          "plate.end",
          true
        ],
        [
          "plate.side[e]",
          true
        ],
        [
          "plate.side[n]",
          true
        ],
        [
          "plate.side[s]",
          true
        ],
        [
          "plate.side[w]",
          true
        ],
        [
          "plate.start",
          true
        ]
      ]
    },
    "removed_refs": [
      "round.blend[plate.side[e]^plate.side[n]]",
      "round.blend[plate.side[e]^plate.side[s]]",
      "round.blend[plate.side[n]^plate.side[w]]",
      "round.blend[plate.side[s]^plate.side[w]]"
    ],
    "volume_change_mm3": 27.47,
    "volume_mm3": 18571.68
  },
  "method": "exact_brep",
  "models": {
    "out": "bracket@v1"
  },
  "ok": true,
  "op": "part.defeature@1.2.0",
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
- [`tests/ops/part/test_defeature.py::test_blind_hole_requires_explicit_completion`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_defeature.py)
- [`tests/integration/test_imported_features.py::test_imported_hole_is_completed_without_filling_neighbour`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_features.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.defeature --format json`
