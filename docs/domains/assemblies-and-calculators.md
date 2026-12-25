---
package: WP-mech
tier: P1
---
# Assemblies

Use `asm.create` to connect mesh or B-rep solids. Check one position with `asm.interference` or search a motion
with `asm.sweep`. Replay the closest position with `asm.pose` and use `asm.bom` for the parts list and mass.
For load, deflection, gearing, fits and thermal calculations see the [mechanical calculators](calculators.md).

## Align two parts

Use `asm.mate` to change the home placement of one part. This example lifts the lid by 2 mm. It verifies
the gap independently on the returned assembly.

```python
from cad_for_ai import call

mate = call(
    "asm.mate",
    asm="fixture:asm_hinge",
    a="base/base.top",
    b="lid/lid.bottom",
    kind="distance",
    value_mm=2,
).unwrap()
assert mate.data["moved"] == "lid"
assert call("asm.interference", asm=mate.models["out"]).unwrap().data["min_gap_mm"] == 2
```

By default the second part moves. Set `move="base"` to move the first one. Select one feature per part
using `part/feature` or `assembly::part/feature`. Choose `coincident` for opposing planes or matching vertices,
`concentric` for shafts and holes, `parallel` to align directions, or `angle` with `value_deg` to set the
angle between normals or axes. A positive `value_mm` offsets a plane along the stationary face's outward
normal. Axial sliding and rotation about a common axis stay free for concentric parts.

A mate sets one placement. It adds no joint and does not solve a chain of constraints. `remaining_dof`
counts freedoms left by this mate alone. Check actual contact with `asm.interference` after placement.

## Check a sliding carriage

Two 10 mm cubes start 15 mm apart from centre to centre. The carriage moves 4 mm towards the stop, so the gap
falls from 5 mm to 1 mm. This example checks a required clearance of 0.8 mm and repeats the measurement at
the closest pose. Use a signed axis token such as `"-x"` or `"+z"`, or a three-component
vector such as `[0, 0, 1]`. A bare `"z"` is not a direction token.

```python
from math import isclose

from cad_for_ai import call

home = [[1, 0, 0, 15], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
slide = {
    "name": "travel",
    "kind": "prismatic",
    "parent": "stop",
    "child": "carriage",
    "axis": "-x",
    "range_mm": [0, 4],
}
assembly = call(
    "asm.create",
    parts={"stop": "fixture:cube", "carriage": "fixture:cube"},
    placements={"carriage": home},
    joints=[slide],
)
rig = assembly.unwrap().models["out"]

run = call("asm.sweep", asm=rig, joint="travel", min_gap_mm=0.8).unwrap()
pose = run.data["at_pose"]
gap = call("asm.interference", asm=rig, pose=pose).unwrap().data["min_gap_mm"]
assert isclose(gap, run.data["min_gap_mm"], abs_tol=run.accuracy["abs_mm"])
assert isclose(gap, 1.0, abs_tol=1e-6)
placed = call("asm.pose", asm=rig, pose=pose).unwrap()
bill = call("asm.bom", asm=rig, material="material:pla").unwrap()
print(pose, gap, placed.data["transforms"], bill.data["total_mass_g"])
```

The closest pose is `{"travel": 4.0}`. The carriage translation is now `[11, 0, 0]` mm. The bill counts both
instances, even though they use the same cube. With the bundled PLA profile their total mass is 2.48 g.

## Define the mechanism

- Give each instance its own name. The assembly pins its model version. Reference an entire instance with
  `rig::carriage/all` if the assembly is saved as `rig`. Use `materials={"carriage": "material:pla"}` in
  `asm.create` to override the bill's fallback material for that instance.
- Supply rigid 4×4 home placements in assembly coordinates. Unspecified parts start at the identity.
  Joint `origin_mm` and `axis` use the assembly frame at home and move with the parent.
- Use `fixed` for a rigid connection, `revolute` with `range_deg` and `home_deg` for a hinge, or `prismatic`
  with `range_mm` and `home_mm` for a slide. A pose gives absolute readings. Omitted joints start at home.
- For gears, `couplings=[{"driver":"input","driven":"output","ratio":-2}]` turns a 30° input into a −60°
  output. The general rule is `driven = ratio * driver + offset`. Supply only free joints in a pose.
  `asm.create` reports their count as `dof`.
- `asm.pose` returns a movable assembly with the chosen pose as its new home. Use `merge=True` to get a mesh
  union instead. This tessellates B-rep parts.

## Solve a linkage and replay the result

[asm.solve](../ops/asm.solve.md) adds closure conditions to an open joint tree for one
position calculation. Specify the points in the assembly home frame. This example fixes
the crank to a quarter turn and makes the coupler and rocker tips meet.

```json
{
  "op": "asm.solve",
  "params": {
    "asm": "fixture:asm_four_bar",
    "constraints": [
      {"joint":"crank","angle_deg":90},
      {"coincident":["coupler","rocker"],"points_mm":[[140,0,0],[200,0,0]],"branch":"open"}
    ]
  }
}
```

Expect a rocker angle of about 109.3494°, zero remaining degrees of freedom and
`residual_mm` below 0.000001. Pass `data.pose` as the reply prints it to `asm.pose` on
the same input. Keep all digits: rounded by hand, the angles leave a visible closure
error. The solver leaves the original tree intact.
Re-solve each drive value when following a closed mechanism through a motion.
Linear interpolation of solved endpoints can break the closure in between.

- Use `distance_mm` to prescribe a sliding coordinate and `angle_deg` for a rotation.
  Supply independent keys. Couplings propagate the prescribed readings.
- For two parallel revolute links, `open` places the meeting point on the positive side
  of the line from the first pivot to the second, viewed along the first axis from its
  positive end. `crossed` selects the opposite side. Omit the branch for general 3D points.
- `dof` uses the rank of the local closure Jacobian after fixed inputs are removed.
  Singular poses can change the rank. A failed bounded numerical search does not prove
  that every assembly configuration is impossible.

## Give one connection multiple coordinates

[asm.add_joint](../ops/asm.add_joint.md) attaches a child with no incoming joint.
The same kinds are accepted by `asm.create`. One physical joint can expose several
keys in the returned `coordinates` table and the viewer.

| Kind | Pose keys for a joint named `pivot` | Motion |
|---|---|---|
| Cylindrical | `pivot.z`, `pivot.rz` | slide in mm and turn in degrees along the specified axis |
| Planar | `pivot.x`, `pivot.y`, `pivot.rz` | two translations in the plane and a rotation around its normal |
| Ball | `pivot.rx`, `pivot.ry`, `pivot.rz` | three rotations about a common point |

The supplied axis sets local Z. Project assembly X into its perpendicular plane for local X.
When the absolute X component of the axis is at least 0.99 the basis starts from Y.
Local Y completes the right-handed frame. The ball rotation matrix is Rx × Ry × Rz,
expressed in that basis. Reopening an `asm.pose` result preserves absolute readings.
Keep the default `sidecar=true` to preserve joints in CAD_For_AI's embedded 3MF record.
With `sidecar=false` the exported 3MF contains the placed geometry without motion data.

```sh
cadforai asm.add_joint asm=fixture:asm_free_lid name=pivot parent=base child=lid kind=ball 'origin_mm=[0,0,10]' save_as=rig
cadforai asm.pose asm=rig@v1 'pose={"pivot.rx":25,"pivot.ry":-40,"pivot.rz":55}' save_as=articulated
cadforai asm.sweep asm=rig@v1 joint=pivot.rx 'range_deg=[0,25]'
```

For unconstrained axes provide an explicit sweep range or a keyframe path. Review intersections
separately. A joint permits rotation or translation without creating physical hinge geometry.

## Measure point speed and cam lift

[asm.velocity](../ops/asm.velocity.md) evaluates a point in the saved home assembly frame.
Supply one independent drive and a signed rate with units, such as `10 rpm`, `60 deg/s`
or `120 mm/min`. Driven coordinates contribute through coupling ratios. On the four-bar
fixture, the point [170, 0, 0] is 50 mm from the rocker pivot. At 10 rpm it moves
52.36 mm/s in +Y at home. For another position, save the pose and update the point's
assembly coordinates first. The operation does not infer extra closure constraints.

[asm.cam_follower](../ops/asm.cam_follower.md) samples a projected profile at equal
angles around an axis through the origin. With +Z rotation the follower is on +X.
Choose a flat face, knife tip or roller. A roller defaults to 1 mm radius. The sampled
lift is relative to the smallest position and the table gives absolute pressure angle
in degrees at every sample. `fixture:asm_eccentric_cam` has 5 mm eccentricity and
10 mm total lift with a flat follower. `profile_method=regular_circle` means a single,
regularly spaced rim with at least 32 equal chords was reconstructed as a circle.
Use `fit_circle=false` for the actual faceted edge contact. Increase `steps` to check
peak sensitivity. Pressure at sharp corners is an estimate.

## Interpret clearance and contact

`asm.interference` checks all pairs by default. A zero gap can mean touching or overlapping. Look for positive
`max_overlap_mm3` and read the `pairs` table to identify the parts. B-reps are tessellated for these checks.

`asm.sweep` skips rigid pairs by default. Pass the same explicit `pairs=[["stop", "carriage"]]` to both
operations when replaying a selected pair in a larger assembly. The sweep's `pair` contains part references
with the `/all` suffix, while `pairs` takes instance names. The minimum gap and peak overlap can occur at
different poses.

Use a joint's range or pass a sequence such as `path=[{"travel": 0}, {"travel": 4}, {"travel": 1}]` instead
of `joint`. Keyframe intervals have equal duration. For a hinge sweep, `first_contact_deg` gives the first
detected contact. Extrema are sampled. A sweep can return `incomplete` when the travel between samples
could hide a violation. This includes persistent contact between sliding faces. Narrow the range and check
the suspect pair separately. The reported `at_pose` keeps the full joint readings for replay. If several
poses have zero gap, the sweep selects the one with the largest measured overlap.

### Decide whether the sampling resolves the clearance

`step_deg` starts at 5° by default. `step_mm` starts at 1 mm and accepts lengths such as
`"0.25mm"`. Both limits apply to all joints, including driven axes. The engine includes
every keyframe and takes at least two steps per segment. It subdivides possible crossings
even with `refine=False`. Refinement also searches local minima and bisects contact transitions.
The cap is 20,000 evaluated poses. Split an oversized path or choose specific pairs on
`E_TOO_LARGE`. A sampled pass applies to the selected geometry, path and requested checks.

To limit how far surfaces can move between samples, pass `max_relative_step_mm`.
For two slides moving opposite ways by 2 and 4 mm over the same interval, a 0.5 mm
relative limit requires at least 12 steps. A shared carrier rotation cancels from
that pair's bound. A hinge moving against a fixed part uses an enclosing radius,
so a long arm may need many more evaluations. Check the returned maximum.

| Read this result | Use it to decide |
| --- | --- |
| `min_gap_mm`, `min_gap_lower_mm` | The first is the smallest gap found. The second bounds separation on the checked meshes between samples. A zero lower bound permits contact or overlap. Check `accuracy.abs_mm` for sampling and mesh tolerance. |
| `max_step_deg`, `max_step_mm` | Largest actual angle or linear increment after subdivision. A geared output can set the limit. A missing unit means there was no joint of that kind. |
| `max_relative_travel_mm` | Largest bound on relative point travel between neighbouring samples. A distant hinge can move a point much further than a short slide. |
| `unresolved_intervals`, `review_interval` | Number of intervals where acceptable endpoints can hide a violation. If positive, start with the supplied pair and the two free-joint poses. Recheck the rest before drawing a conclusion about the full path. |
| `first_contact_pose`, `first_contact_pair` | First sampled contact in travel order. Replay separately from `at_pose`, which can be deeper into a collision. If contact starts at the initial pose, first contact is that starting pose. |
| `first_overlap_pose`, `first_overlap_pair`, `first_overlap_mm3`, `first_overlap_path_ratio` | First detected positive shared volume. On a rail this can occur much later than first contact. Replay the supplied pose and pair using `asm.interference`. Absent when there is no sampled penetration. |
| `first_overlap_deg` | For a hinge, the angle at which the parts begin to block each other. A closed lid touches its base at 0 deg and reaches its stop at 90 deg: `first_contact_deg` is 0, `first_overlap_deg` is 90. |
| `first_contact_mm`, `first_contact_deg`, `first_contact_path_ratio` | Position along the requested motion. A missing contact has no measured position. Path ratios use equal-duration intervals. |
| `interference_range_mm`, `interference_range_deg` | First and last sampled overlap in traversal order. There can be clear stretches between them. The values decrease for a reverse stroke. |

Parts read from STL files can share a film of 0.0000004 mm where they rest on each other, or stand that far apart,
because the file rounds its numbers. With `touch_mm=0.001` a gap or shared volume that is no thicker than this counts as
contact. The angle of the first overlap is still the one at which the parts meet. The default 0 counts every shared
volume.

While parts keep touching, or stand closer than they move between two samples, no gap rules out an overlap in between.
`contact_step_mm=1` looks for overlap there once per 1 mm of relative travel: what is thicker than that, both parts
together, cannot pass unseen. It needs far fewer poses than `max_relative_step_mm`, which shortens every interval. The
sweep spends up to 4,000 poses on it, so parts of some metres get longer steps. The smallest gap is not refined then.

For the numeric bound, consider two neighbouring gaps `a` and `b`. If one part can move
at most `d` mm relative to the other between those samples, the gap at any intermediate
pose is at least `(a + b - d) / 2` mm. This follows by adding the two bounds from the
endpoints. Common motion of both parts cancels. The engine takes the smallest bound
over the path and clamps it to zero for the separation metric. A negative value before
clamping can indicate unresolved overlap. Volume remains a sampled quantity.

For one monotonic stroke, a contact that lasts **strictly longer** than the largest
sample spacing of its coordinate must include a sample, subject to the geometric
tolerance. Shorter events can be found through adaptive subdivision, but there is no
universal smallest contact width. For example, a test with a 0.010 mm wide foot passing
a 0.006 mm wide bump on a rail has a 0.016 mm overlap interval. A 0.125 mm grid misses
the bump and returns `incomplete`. Reducing the initial step to 0.1 mm on that same
sliding contact exposes the overlap. Recompute the actual spacing on every run.

### Recheck an unresolved interval

The following example uses a hinge with a persistent common edge. A finer check can
still be incomplete. Use the actual returned values to replay poses. The reply prints them with
the digits this needs.

```python
from cad_for_ai import call

rig = "fixture:asm_hinge"
sweep = call("asm.sweep", asm=rig, joint="hinge", range_deg=[0, 90]).unwrap()
assert sweep.verdict == "incomplete"
window = sweep.data["review_interval"]
pairs = [[name.removesuffix("/all") for name in window["pair"]]]
local = call(
    "asm.sweep",
    asm=rig,
    pairs=pairs,
    path=[window["from_pose"], window["to_pose"]],
    step_deg=0.1,
    step_mm=0.1,
).unwrap()
print(local.verdict, local.data["min_gap_mm"], local.data["unresolved_intervals"])
if "first_contact_pose" in local.data:
    check = call("asm.interference", asm=rig, pose=local.data["first_contact_pose"], pairs=pairs).unwrap()
    print(check.data["min_gap_mm"], check.data["max_overlap_mm3"])
```

In an existing project keep the same pinned assembly, original clearance threshold and
other constraints when rechecking. A local pass covers only the new interval and pair.
Report a known failure first, along with any unanswered intervals or failed extra checks.

Try `cadforai asm.sweep asm=fixture:asm_hinge joint=hinge "range_deg=[0,90]"` to see an example of persistent
contact. The CLI returns exit code 1 with an `incomplete` verdict even though the operation ran successfully.
Both `asm.interference` and `asm.sweep` treat a positive gap within eight floating-point
steps of the largest absolute pair coordinate as contact, capped at 0.000000001 mm.
This keeps a rotating shared edge from repeatedly registering as separated because of
roundoff. A sampled zero gap with zero overlap cannot rule out interference between poses.

Pass `also=[{"op": "measure.bbox"}]` to record an additional result for each sampled pose. The sweep
chooses the model and pose for the check. Adaptive sampling can add poses between the initial steps.

### Replay a linear slide without a project file

The two PLA cubes in `fixture:asm_slide` each have 10 mm sides. Their centres start 14.5 mm
apart. The moving cube travels toward the fixed one, so the gap in millimetres equals 4.5
minus the travel. Verify the smallest distance with a separate interference call.

```python
from cad_for_ai import call

assembly = "fixture:asm_slide"
motion = call("asm.sweep", asm=assembly, joint="travel", range_mm=[0, 4])
assert motion.ok and motion.verdict == "pass"
assert motion.data["at_mm"] == 4
replay = call("asm.interference", asm=assembly, pose=motion.data["at_pose"])
assert replay.ok and abs(replay.data["min_gap_mm"] - 0.5) < 1e-6
```

For a reversing path use the following `cad_call` payload. The minimum occurs at
`at_path_ratio=0.5` because both keyframe intervals have equal duration. The mass
remains 2.48 g as the centre of mass moves. Read the `also` table for each pose and
use a separate measurement if a downstream calculation needs full precision.

```json
{
  "op": "asm.sweep",
  "params": {
    "asm": "fixture:asm_slide",
    "path": [{"travel": 3.9}, {"travel": 4}, {"travel": 3.8}],
    "also": [{"op": "measure.mass"}],
    "refine": false
  }
}
```

## Limits

The joint graph must be acyclic. Motion is kinematic and does not simulate gravity, forces or collision
response.
