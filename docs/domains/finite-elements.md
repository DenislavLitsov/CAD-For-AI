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
                voxel_mm=None, infill=solid|homogenised, avg_radius_vox=1.0, max_dofs=1500000, from_intents=true)
  -> safety_factor max_disp_mm max_von_mises_mpa stiffness_n_per_mm utilisation_ratio max_interlayer_tension_mpa
     reaction_balance_ratio dofs iterations converged          check fe.safety_factor >= 1, findings FE_HOTSPOT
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
- `W_FE_LARGE_DISPLACEMENT`: moved over 5 % of its size; the linear result is only qualitative.
- `W_ESTIMATE` always: compare variants (wall, rib, orientation), do not trust one number.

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
