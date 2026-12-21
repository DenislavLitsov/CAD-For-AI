---
package: WP-fe
tier: P1
---
# Finite elements: voxel stress, deflection and printed strength

Will it hold, how much does it bend? `fe.voxel_static` solves linear statics on voxels of the model or of its
printed beads (weak layers): weakest places, a safety factor and how far to trust them.

## Op

```
fe.voxel_static(model, fixtures=[], loads=[], mode=model|printed, toolpath=None, material=material:pla,
                voxel_mm=None, infill=solid|homogenised, avg_radius_vox=1.0, max_dofs=1500000, from_intents=true,
                max_snap_mm=None, compare_voxel_mm=None, grid_tolerance_ratio=None)
  -> safety_factor max_disp_mm max_von_mises_mpa stiffness_n_per_mm utilisation_ratio max_interlayer_tension_mpa
     reaction_balance_ratio moment_balance_ratio dofs iterations converged
     applied_force_n reaction_force_n applied_moment_nmm reaction_moment_nmm
     balance_origin_mm balance_span_mm force_scale_n strain_energy_nmm voxel_mm elements
     fixture_reactions load_resultants shared_fixture_dofs max_point_snap_mm max_disp_ratio
     comparison_voxel_mm grid_comparison max_grid_change_ratio grid_sensitive_metric grid_within_tolerance
     check fe.safety_factor >= 1, findings FE_HOTSPOT
  fixture = ref (x, y, z held) | {"at": ref, "dofs": "z"} (roller, symmetry plane)
  load = {"at": ref, "force_n": [x, y, z]} (total) | {"at": ref, "pressure_mpa": p}
```

Reserved: `fe.tet_static`, `fe.modal`, `fe.thermal`, `fe.buckling`, `fe.positions` (`cadforai ops --planned`).

```
cadforai fe.voxel_static model=fixture:bracket fixtures='["plate.side[w]"]' loads='[{"at":"plate.side[e]","force_n":[0,0,-50]}]'
```

```
@'
{"model": "fixture:bracket", "fixtures": ["plate.side[w]"], "loads": [{"at": "plate.side[e]", "force_n": [0, 0, -50]}]}
'@ | cadforai fe.voxel_static --json -
```

Refs are selectors on the model (faces, bodies, edges, vertices, `point(x,y,z)`; `a+b` unites); on an assembly
each names one part (`lid/hinge1.pin`), solved alone at the home pose. Without fixtures or loads the model's
`fixture` and `load` intents are used (the case-less case first; explicit loads: one call per case).

## Reading results

- `safety_factor` = 1 / `utilisation_ratio`; utilisation = max(von Mises / yield, interlayer tension /
  (bond_strength_ratio x uts)). Within SF x (`stress_rel` + `uncertainty_ratio`) of 1 the check is `near` (below 1:
  fail).
- `FE_HOTSPOT`, governing first: `size` the utilisation, `value`/`limit` the stress and its limit (MPa), `ref`.
- Singular places (a clamp's rim, point or edge loads and supports, sharp inner corners, partly bonded layers) have
  no finite peak: it grows as voxels shrink. A peak there gets `stress_rel` 0.5 and `W_LOW_RESOLUTION` naming it:
  compare variants at one `voxel_mm`; round the corner or spread the load.
- `accuracy.rel` (displacements, stiffness): 0.03 when the thinnest wall spans >= 4 voxels and walls voxelise
  whole, else more (`W_LOW_RESOLUTION` says why). `accuracy.stress_sensitivity`: the peak with a 1.5 x patch over
  the reported one.
- Model mode with FDM data: z is the print direction (summary `(interlayer)` when that governs).
- `max_disp_ratio` compares the largest node displacement to the largest model extent.
  Above 0.05 the engine raises `W_FE_LARGE_DISPLACEMENT` and returns `incomplete` unless a
  check already failed. The linear result is only qualitative in this range.
- `W_ESTIMATE` always: compare variants (wall, rib, orientation), do not trust one number.

## Verify the reactions

Read both balance ratios before comparing variants. Applied and reaction vectors use
the solver's X, Y and Z directions. Moments are about `balance_origin_mm`, the centre of
the solved node bounds. Use the same origin when recomputing either moment.

| Returned field | Meaning |
| --- | --- |
| `force_scale_n` | Sum of the magnitudes of the applied nodal forces. Opposite loads still have a positive scale. |
| `reaction_balance_ratio` | Magnitude of the net applied force plus support reaction, divided by the force scale. |
| `moment_balance_ratio` | Magnitude of the summed moments divided by the force scale and largest node span, `balance_span_mm`. |
| `strain_energy_nmm` | Half the dot product of nodal force and displacement for linear loading from zero. |

Both residuals must be at most 0.000001. A larger residual gives `E_FE_EQUILIBRIUM`.
Earlier versions divided the force residual by the magnitude of the net force unless it was
effectively zero. Nearly opposing loads could make that ratio unstable. Single-direction
forces give the same scale under either definition.

Try a pure couple through MCP. The fixture spans 10 mm in Z. The forces cancel and
leave a moment of 100 N mm about Y. The support contributes −100 N mm. A scalar
stiffness based on net force is undefined here. Report the moment, displacement and energy.

```json
{
  "op": "fe.voxel_static",
  "params": {
    "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10",
    "material": "material:pla",
    "voxel_mm": 2.5,
    "fixtures": ["box.side[-x]"],
    "loads": [
      {"at": "box.top", "force_n": [10, 0, 0]},
      {"at": "box.bottom", "force_n": [-10, 0, 0]}
    ]
  },
  "detail": "full"
}
```

The `files.field` NPZ contains `boundary_nodes` indices into `node_xyz` for every
loaded or supported node. In that same order, `boundary_xyz_mm` and `boundary_u_mm`
give positions and displacements, `fixed_dofs` identifies held components and
`applied_n` and `reactions_n` give forces. Each row has three components.
Load this numerical file with `numpy.load(path, allow_pickle=False)`. To recover a
moment, subtract `balance_origin_mm` from each position, take its cross product with
the corresponding force and sum those vectors. Use `cad_show` for unrounded results.

## Review the solution on a saved model

Use a fresh project for this test. Send the following two requests to `cad_call` through
MCP. Start with a solid 40 × 8 × 6 mm beam. Pass the returned `models.out` as `model`
in the second request. Keep the job ID if the solver needs longer, then use `cad_job`
to wait for that job.

```json
{"op":"mesh.primitive","params":{"shape":"box","size_mm":[40,8,6],"feature":"beam","save_as":"beam"}}
```

```json
{
  "op": "fe.voxel_static",
  "params": {
    "model": "beam@v1",
    "voxel_mm": 2,
    "material": "material:pla",
    "fixtures": ["beam.side[-x]"],
    "loads": [{"at":"beam.side[+x]","force_n":[0,0,-12]}]
  }
}
```

On this grid the 240 elements have 420 nodes. Expect a maximum von Mises stress of
about 8.91 MPa near the held end and a maximum displacement of about 0.506 mm at the
other end. The support makes this a poor model for an absolute peak stress. The
reference computation reports `W_LOW_RESOLUTION`, with `accuracy.stress_rel=0.5`
and `accuracy.rel=0.1` for displacement. These are estimates from the model. A physical test would need its own
uncertainty analysis. For a different load or mesh, report the actual
verdict and accuracy returned by the solver.

In the same project open **Checks → fe.voxel_static → Show solver field**.
See [how the controls and peak marker work](../viewer.md#review-stress-and-displacement).
For an agent, use `cad_show` on the solver's result ID and ask for
`data.max_von_mises_mpa`, `data.max_disp_mm`, `data.fixture_reactions` and `accuracy`.
Check convergence, the selected material, load transfer, voxel spacing and any warning
before using a number. The displayed peak is the maximum of the selected quantity.
Another stress measure, including interlayer tension, can control the verdict.

### Sample file for humans and agents

`fe.voxel_static` 1.4 adds `files.field_samples` for fields registered to model
coordinates. The existing `files.field` NPZ is still the complete numerical solution.
The JSON sample file identifies the source geometry by `hash`, the result by `result`,
and the field by `mode`, `voxel_mm` and `part`. An assembly solution covers one part
placed at its home pose. Printed solutions require voxels registered to the model.
The browser displays only results tied to an exact saved revision.

| Column | Meaning |
| --- | --- |
| `node` | Zero-based row in the complete node arrays |
| `x_mm`, `y_mm`, `z_mm` | Original model coordinates, before displacement |
| `von_mises_mpa` | Equivalent stress at this solver node, in MPa |
| `displacement_mm` | Magnitude of the three displacement components, in mm |

Read `cols` before using `rows`. Up to 8,192 nodes, every solver node is included.
Larger solves use one reproducible sample from each of 8,188 intervals in node order
plus the minimum and maximum of each quantity. Duplicate node IDs are removed, so
`len(rows)` can be slightly below the limit. The `nodes` field always counts the entire
solution. The sample preserves the ranges but can miss local detail. Do not integrate
loads or estimate the volume of a high-stress region by counting these points.

The file checksum covers the remaining JSON fields in sorted compact ASCII form.
It detects accidental changes. A person able to replace a project can also replace a
checksum. Treat imported reports as project data and rerun the analysis when the
source is uncertain. Older reports retain their numerical results. Run a fresh solve
to generate the new table.

## Audit individual loads and supports

Use the full result when choosing between support layouts. The two tables can also be
retrieved independently through MCP. Call `cad_show` once for each field using the same
saved result ID. These reads do not solve the model again.
Follow the [page and index instructions](../agent-guide.md#read-exact-numbers-without-rerunning-the-model)
to read one force component or decode a long report.

```json
{"ref":"r:ID","path":"data.fixture_reactions"}
```

```json
{"ref":"r:ID","path":"data.load_resultants"}
```

Both tables have `cols` and `rows`. Read the zero-based `index`, the target `ref`,
`force_n` and `moment_nmm` for each entry. Moments use the same `balance_origin_mm`
as the total. Retrieve those coordinates before comparing moments across grids.

To keep a response small, request only the relevant components and supporting evidence.
For example, use the following `fields` with `cad_call` to get the first support's identity
and vertical force. The corresponding CLI option is a comma-separated `--fields` list.

```json
["verdict","converged","shared_fixture_dofs","fixture_reactions.rows.0.ref","fixture_reactions.rows.0.force_n.2"]
```

Read the selected force from `data.fixture_reactions.rows["0"].force_n["2"]`. In a
full table, read the corresponding entry from an array using its `cols` header. Use
`cad_show` with `data.fixture_reactions.rows.0.force_n.2` for the stored digits.
See [component selection](../agent-guide.md#request-one-component-or-a-table-cell).

- `load_resultants` lists each load before combining opposing components. `held_ratio`
  is the fraction of the sum of absolute force components applied directly to constrained
  components. A zero load has no fraction. Pressure acts on the selected voxel faces.
- `fixture_reactions` assigns each constrained component to exactly one row.
  Different directions on the same node are independent. If multiple fixtures hold the
  same node in the same direction, its individual load split is unknown. A final row
  with null `index` and `ref` contains those reactions once. Include this row when summing.
  `counted_dofs` counts the components attributed to the row. Each fixture's
  `shared_dofs` counts its excluded components. The unique total is `shared_fixture_dofs`.
- `snap_mm` measures the largest offset between a requested point or vertex and its
  selected surface node. `node_mm` gives the actual coordinates when the selection
  maps to one node. For distributed faces these fields are null. `max_point_snap_mm`
  is the largest such offset across the solve, or null if none applied.

Point and vertex loads and supports select the nearest surface node. The default limit
is 1.5 voxel edges, plus 0.6 mm in printed mode. Set `max_snap_mm=0` for a point known to
coincide with a node. On `E_REF_NOT_FOUND`, check units, the part coordinate system,
the surface and the voxel spacing. Increasing the limit can change the load arm. A
deliberate override beyond the default distance adds an estimate warning. Check the
reported location before using the result. Prefer a face when the load is distributed.

### Check a reaction split independently

This example puts a 40 N distributed load and an 8 N point load on a 40 mm span.
The point is 30 mm from the left support. Taking moments about that support gives a
right reaction of `(40 × 20 + 8 × 30) / 40 = 26` N and a left reaction of 22 N.
The two extra in-plane restraints remove rigid motion. This checks force transfer.
The local stress at the point load remains sensitive to grid spacing.

```python
from math import isclose
from cad_for_ai import call

case = {
    "model": "fixture:box:x_mm=40,y_mm=8,z_mm=4",
    "fixtures": [
        {"at": "box.side[-x]", "dofs": "z"},
        {"at": "box.side[+x]", "dofs": "z"},
        {"at": "point(-20,-4,0)", "dofs": "xy"},
        {"at": "point(20,-4,0)", "dofs": "y"},
    ],
    "loads": [
        {"at": "box.top", "pressure_mpa": 0.125},
        {"at": "point(10,0,4)", "force_n": [0, 0, -8]},
    ],
    "max_snap_mm": 0,
}
for pitch in (2, 1):
    reply = call("fe.voxel_static", voxel_mm=pitch, **case)
    data = reply.unwrap().data
    table = data["fixture_reactions"]
    force = table["cols"].index("force_n")
    left, right = (row[force][2] for row in table["rows"][:2])
    assert isclose(left, 22, abs_tol=1e-5) and isclose(right, 26, abs_tol=1e-5)
    assert data["shared_fixture_dofs"] == 0
    assert data["moment_balance_ratio"] < 1e-6
    print(pitch, left, right, reply.verdict, data["max_point_snap_mm"])
```

## Check grid sensitivity

For a two-grid check, send this to `cad_call`. Both solves use the same
revision, constraints, loads and material. The larger edge is solved first.
The cap on degrees of freedom applies to each solve separately.

```json
{"op":"fe.voxel_static","params":{
  "model":"fixture:box:x_mm=20,y_mm=8,z_mm=8",
  "material":"material:pla","fixtures":["box.side[-x]"],
  "loads":[{"at":"box.side[+x]","force_n":[0,0,-10]}],
  "voxel_mm":1,"compare_voxel_mm":2,"grid_tolerance_ratio":0.001
},"detail":"full"}
```

The primary grid has 1,280 solid elements. Use `cad_show` with the result ID
and `path="data.grid_comparison"` to recover unrounded values. Each row gives
a metric, its coarse and fine values and their absolute difference divided
by the larger magnitude. Two zero values give zero change. The comparison
uses maximum displacement, von Mises stress, strain energy and utilisation
when available. `grid_sensitive_metric` identifies the largest change.

`converged` reports the linear equation solver's status. In this example both
solves converge but the change exceeds the requested 0.1% tolerance.
The verdict is incomplete when the tolerance is missed or when the coarse
solve identifies a failure that disappears on refinement. A failure at the
primary resolution remains a failure. The field files and ordinary results
always belong to the primary grid. For printed analysis both grids use the
same registered toolpath. The stress averaging radius is in voxels, so its
physical extent changes with the grid.

Agreement at two resolutions is a sensitivity observation. It cannot
establish convergence of a stress singularity or validate a material,
constraint or manufacturing process. Use more resolutions and compare
against an independent measurement before relying on a load prediction.

Keep the model revision, material, constraints, loading and comparison point fixed.
Run each solve to completion. When working over MCP, wait for a job ID with `cad_job`.
The following Python example compares a 100 × 10 × 10 mm cantilever under a 10 N end
load using the bundled PLA profile. The simple beam reference is about 1.143 mm.

```python
from cad_for_ai import call

for edge in (5, 2.5, 2, 1.25):
    reply = call(
        "fe.voxel_static",
        model="fixture:box:x_mm=100,y_mm=10,z_mm=10",
        material="material:pla",
        voxel_mm=edge,
        fixtures=["box.side[-x]"],
        loads=[{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
    )
    solved = reply.unwrap()
    data = solved.data
    print(data["voxel_mm"], data["elements"], data["max_disp_mm"], data["strain_energy_nmm"])
    print(reply.verdict, reply.warn, solved.accuracy)
```

| Voxel edge (mm) | Elements | Maximum displacement (mm) | Elastic energy (N mm) |
| ---: | ---: | ---: | ---: |
| 5 | 80 | 1.13256 | 5.64676 |
| 2.5 | 640 | 1.13898 | 5.67876 |
| 2 | 1,250 | 1.14026 | 5.68510 |
| 1.25 | 5,120 | 1.14204 | 5.69390 |

Displacement approaches the beam reference in this example. A peak at the clamp can
remain sensitive to the grid. A successful solve and small residuals establish numerical
equilibrium only. Material choice, real boundary conditions and print quality need their own evidence.

## How it works

- **Voxels.** Solid when the centre is inside. Default edge = thinnest wall / 6, at most half the gap between bodies,
  fitted to `max_dofs`, snapped to whole voxels through the wall. Printed: `gcode.voxelize`, at most half a layer.
- **Bodies.** A body a rigid motion can move, or bodies a gap apart that the voxels join, raise
  `E_FE_DISCONNECTED` naming them (print-in-place parts are separate bodies).
- **Elements.** 8-node hexahedra with Wilson's incompatible modes (no bending lock). Printed: orthotropic (Huber)
  in 12 bead directions; layers bond where columns overlap.
- **Solve.** Jacobi-preconditioned CG to rtol 1e-8 (sparse LU below 6000 DOFs), about 1 KB per DOF; above
  `max_dofs` `E_TOO_LARGE` with a `voxel_mm` that fits. 37k DOFs: about 1.5 s; a 100 x 20 x 2 plate at defaults
  (386k DOFs): 2 min. Reactions balance the loads to 1e-6.
- **Peak stresses.** Nodal stresses averaged over surface patches of each face (`avg_radius_vox` voxels, at least
  a tenth of its radius): raw nodal peaks on voxel stair corners grow as voxels shrink.
- **infill=homogenised** (model mode): the core under the default printer's shells gets density x E, strength.

## Accuracy (benchmarks in tests/ops/fe)

| Case | Closed form | Measured |
|---|---|---|
| axial bar on rollers | F L / (E A) | 1e-6 |
| cantilever 100 x 10 x 10, 4 voxels thick | F L^3 / (3 E I) = 2.0 mm; M c / I = 3.0 MPa | +0.1 %; 3.00 |
| plate 40 wide, d10 hole | Kt = 2 + (1 - d/w)^3 = 2.42 | -19 % at 4 voxels/radius, -7 % at 8, -2 % at 16 |
| semicircular edge notches | Kt = 3.065 | -21 % at 4, -9 % at 8, -6 % at 16 |
| thick tube, internal pressure | Lame, von Mises 23.33 MPa | -10 % at 4, 0 % at 8, -1 % at 16 |
| printed bar along z | E_z A / L | 1e-3 |
| beads along / across; half-overlapping layers | 1 / e_across_ratio; springs in series | -0.4 %; +4.6 % |
| two-wall hollow neck / solid | filled-area ratio | within 3 % |
| recorded 10 mm cube (OrcaSlicer) | real vs stubbed voxeliser | 1.6 % |

`stress_rel`: 0.15 at >= 8 voxels per radius of the curved face at the peak, 0.25 at >= 4, else 0.5 with
`W_LOW_RESOLUTION` (use voxel_mm <= radius / 8); flat faces count as resolved.

## Limits

Linear elastic, small displacements, no contact, plasticity or creep; materials carry their `uncertainty_ratio`
(PLA 0.3). Printed sparse infill is as good as the voxels resolve its beads.
