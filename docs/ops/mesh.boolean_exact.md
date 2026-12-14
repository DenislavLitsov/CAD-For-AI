# mesh.boolean_exact

Union, cut or intersect meshes in exact rational arithmetic (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `MeshIn` | required | the first operand. |
| `b` | `MeshIn` | required | the second operand. |
| `op` | `union\|cut\|intersect` | required | union, cut (a minus b) or intersect. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result (exact rational arithmetic) |

## Interpretation

For coplanar and nearly degenerate input where mesh.boolean's floating-point result needs the kernel guards;
labels are kept as in mesh.boolean.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

rational arithmetic: cube 10 minus the same cube shifted 5 in x leaves 10 x 10 x 5 = 500 exactly

```json
{
  "expect": {
    "volume_mm3": [
      500.0,
      1e-12
    ]
  },
  "params": {
    "a": "fixture:cube",
    "b": "fixture:mesh_cube_shifted:dx_mm=5",
    "op": "cut"
  }
}
```

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.boolean_exact --format json`
