---
package: WP-measure-a
tier: P0
---
# Measurement basics and model inspection

Exact numbers for any model: call `measure.summary` first, then the op for the number you need. B-reps are measured
exactly (OCCT), meshes polygon-exactly (the triangles as they are), sketches with true arcs.

## Ops

```
measure.summary(model) -> kind units bodies volume_mm3 area_mm2 bbox_min_mm bbox_max_mm size_mm genus watertight valid faces tris points
measure.distance(a, b, mode=min|max, search_mm=None, pose={}) -> distance_mm point_a_mm point_b_mm ref_a ref_b
measure.angle(a, b: Dir3 | EntitySel, pose={}) -> angle_deg supplement_deg fit_rms_mm
measure.radius(entity) -> radius_mm diameter_mm center_mm axis kind fit_rms_mm
measure.length(entity) -> length_mm perimeter_mm outer_mm inner_mm
measure.area(target, projected: Dir3 = None) -> area_mm2 projected_area_mm2
measure.volume(model) -> volume_mm3 bodies(id volume_mm3)
measure.mass(model, material=default, density_g_cm3=None, pose={}) -> mass_g volume_mm3 density_g_cm3 com_mm
    inertia_com_g_mm2 principal_g_mm2 principal_axes gyration_mm degenerate parts(part material mass_g)
measure.stability(model, up="+z", pose={}, material=None, density_g_cm3=None)
    -> stable tip_angle_deg tip_edge_mm com_mm com_height_mm support_area_mm2
measure.bbox(model, oriented=false, pose={}) -> min_mm max_mm size_mm obb_center_mm obb_axes obb_size_mm
measure.section(model, plane) -> area_mm2 perimeter_mm regions holes centroid_mm ixx_mm4 iyy_mm4 ixy_mm4 i1_mm4
    i2_mm4 j_mm4 min_width_mm; models.section (flat, layer SECTION)
measure.topology(model) -> bodies shells faces edges vertices tris euler genus voids open_edges nonmanifold_edges
    face_types
measure.point(model, at_mm) -> inside distance_mm nearest_mm ref
measure.ray(model, origin_mm, dir, max_mm=1000) -> hits(distance_mm at_mm ref normal)
model.info(model) -> kind name version hash units_source provenance_op lineage tags intents names parts
model.faces(model, select="faces(all)", limit=20) -> faces(ref type area_mm2 centroid_mm dir r_mm) n
model.edges(model, select="edges(all)", limit=20) -> edges(ref type length_mm r_mm convex dihedral_deg) n
model.history(model) -> versions(v hash kind op result time)
```

```
cadforai measure.distance a="fixture:two_boxes::box_a.side[+x]" b="fixture:two_boxes::box_b.side[-x]"   # 0.5
cadforai measure.mass model=bracket material=material:al6061
cadforai measure.distance a="arm_asm::arm/all" b="arm_asm::base/all" pose='{"hinge": "90deg"}'   # bash
@'
{"a": "arm_asm::arm/all", "b": "arm_asm::base/all", "pose": {"hinge": "90deg"}}
'@ | cadforai measure.distance --json -                                    # PowerShell
```

## Inputs

- Entities: a model (a solid), `model::selector` (faces, edges, `axis(...)`, `plane(...)`), `asm::part/selector`
  at `pose`, sketch entities `sk::e3`, `point(x,y,z)`.
- Mass and stability: an assembly part uses its own material, else `material` (default: `settings.defaults`,
  material:pla), else `density_g_cm3` (exclusive); parts are placed at `pose` and combined by the parallel-axis
  theorem.
- `measure.summary` and `measure.bbox` take every kind; keys that do not apply are left out.

## Algorithms

- B-rep: `BRepGProp`, `BRepExtrema_DistShapeShape`, `BRepAdaptor`; section moments from the exact section faces;
  box axes from the tessellation's hull, extents exact. Sheets count as their solid; open shells and inside-out
  solids are E_MODEL_INVALID.
- Mesh: polyhedral integrals; exact point, segment and triangle distances (cKDTree candidates); fits for angles and
  radii (never raw facet normals); `Manifold.slice` sections with Green's theorem.
- Stability: support = hull of the contacts within 0.01 mm of the floor (mesh vertices; B-reps: flat faces facing
  down and exact lowest points, so a sphere is a point contact: not stable, angle 0); `tip_angle_deg` = min
  atan(edge distance / COM height).
- Topology: genus = (2 shells - euler - boundary loops) / 2; voids = shells beyond one per body.

## Accuracy and conventions

- `method`: `exact_brep` and `exact_mesh` (rel 1e-9), `tess` for tessellations of B-reps (abs_mm = chord
  tolerance, rel = 4 (1 - cos angle)), `analytic` for sketches and constructs. Topology counts are exact.
- Inertia products are negative in the tensor; principal moments ascend; axes are rows, largest component
  positive; equal moments are listed in `degenerate`.
- Angles: planar faces by outward normal (0..180), lines and axes unsigned (0..90); a curved face has an angle only
  against its axis (else E_PARAM_TYPE).
- `search_mm` limits a distance search: a larger gap returns `search_mm` with W_ESTIMATE (method `estimate`).
- Sections: a face lying in the plane belongs to the section, on B-reps and meshes. At the top of a plate under a boss,
  or at the floor of a pocket, the section is the full plate. Cut 0.01 mm beside the face to see the boss alone, or the
  plate with the pocket as a hole. A turned part from a STEP file with only four decimals needs 0.05 mm, one with three
  0.3 mm: rounding tilts its faces, and one that is closer still counts as lying in the plane. Name the face
  (`plane(plate.top)`) instead of typing its height: a height rounded to six digits lies above or below it.

## Limits

- A B-rep against a mesh is measured on the B-rep's tessellation (`tess`).
- Oriented boxes: the smallest over hull-face and principal directions, not always the minimum-volume box.
- `--crosscheck` of stability on curved feet may differ: the tessellation has facets in the 0.01 mm band.
- Stability assumes a rigid flat floor and a rigid part: no friction or dynamics.
- `model.history` lists workspace versions only; `time` is volatile.
