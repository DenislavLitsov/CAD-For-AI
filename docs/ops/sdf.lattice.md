# sdf.lattice

Fill a closed mesh with a TPMS lattice (gyroid, Schwarz P, diamond) inside a solid skin.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | a closed mesh (B-reps are tessellated). |
| `kind` | `gyroid\|schwarz_p\|diamond` | `"gyroid"` | gyroid, schwarz_p or diamond. |
| `cell_mm` | `float mm >0` | `10` | lattice period. |
| `wall_mm` | `float mm >0` | `1.0` | lattice wall thickness. |
| `skin_mm` | `float mm >=0` | `1.0` | solid skin kept under the surface (0 = the lattice opens at the surface). |
| `voxel_mm` | `float mm >0 \| None` | `null` | grid size; default wall_mm / 4 (at least 1e-3 of the diagonal). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the latticed part |
| `solid_ratio` | ratio | scalar | lattice volume fraction inside the skin |
| `voxel_mm` | mm | scalar | voxel size used |

## Interpretation

The voids are meshed by marching cubes (within voxel/2) and cut from the model with an exact boolean, so
the outside keeps its names; void surfaces are <feature>.lattice. solid_ratio approaches the thin-wall
estimate A t / a (A = 3.09 gyroid, 2.35 Schwarz P, 3.84 diamond).

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`.

## Example 1

Regression values for this lattice, skin and sampling grid. Different pitches change the result.

Pass this object to the MCP tool `cad_call`. For `cadforai sdf.lattice --json -` send just `params` on stdin.

```json
{
  "op": "sdf.lattice",
  "params": {
    "cell_mm": 10,
    "model": "fixture:cube:size_mm=20",
    "voxel_mm": 0.5,
    "wall_mm": 1
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.25,
    "voxel_mm": 0.5
  },
  "data": {
    "solid_ratio": 0.3101,
    "volume_mm3": 3981.03,
    "voxel_mm": 0.5
  },
  "method": "voxel",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "sdf.lattice@1.0.0",
  "summary": "volume_mm3 3981.03, solid_ratio 0.3101, voxel_mm 0.5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `solid_ratio` | 0.31 | 0.01 |
| `volume_mm3` | 3981 | 40 |
| `voxel_mm` | 0.5 | 1e-08 |

## Verification

- [`tests/ops/sdf/test_lattice.py::test_gyroid_solid_ratio`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_lattice.py)
- [`tests/ops/sdf/test_lattice.py::test_skin_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_lattice.py)

[Related operations](../capabilities.md#sdf) · [Agent guide](../agent-guide.md) · `cadforai describe sdf.lattice --format json`
