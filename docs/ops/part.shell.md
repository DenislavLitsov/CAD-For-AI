# part.shell

Hollow a solid to walls of constant thickness, opening the given faces.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `open_faces` | `FaceSel \| None` | `null` | faces removed to open the shell (none: a closed solid with an inner void). |
| `thickness_mm` | `float mm >0` | required | wall thickness. |
| `inward` | `bool` | `true` | walls grow inside the original surface (true) or outside it (false: the part grows). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the walls |
| `min_wall_mm` | mm | scalar | wall thickness by construction (offset faces) |

## Interpretation

Roles inner[<face name>] for the inner wall offset from each face; the rim of an opened face keeps its
name. min_wall_mm is the thickness the offset builds (corners are thicker).

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.shell --json -` send just `params` on stdin.

```json
{
  "op": "part.shell",
  "params": {
    "model": "fixture:box:kernel=brep",
    "open_faces": "box.top",
    "thickness_mm": 1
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
    "min_wall_mm": 1,
    "volume_mm3": 1824
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.shell@1.0.0",
  "summary": "volume_mm3 1824, min_wall_mm 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1824.0 | 0.001 |

## Verification

- [`tests/ops/part/test_shell.py::test_open_top_shell_of_a_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_shell.py)
- [`tests/ops/part/test_shell.py::test_inner_faces_are_named_after_their_faces`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_shell.py)
- [`tests/ops/part/test_shell.py::test_closed_shell_and_outward_shell`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_shell.py)
- [`tests/ops/part/test_shell.py::test_too_thick_shell_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_shell.py)
- [`tests/ops/part/test_shell.py::test_outward_shell_with_an_open_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_shell.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.shell --format json`
