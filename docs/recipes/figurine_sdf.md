---
op: sdf.sculpt
since: "1.0.0"
stability: stable
kernels: [mesh, asm]
tier: P0
---

# Sculpt an owl with a turning head from signed distance fields

Blend a body and wings, carve eye recesses in a separate head and inspect a posed assembly.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-figurine_sdf
cd demo-figurine_sdf
python ../examples/figurine_sdf/example.py
```

The [Python script](../../examples/figurine_sdf/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai measure.summary model=owl.glb
```

## Shape two independent bodies

The ordered SDF program adds the belly and wings, then creates the head and beak in a second model.
Two sphere cuts form the eyes. Each sculpt uses 0.5 mm voxels and must return a single connected body.
The example keeps separate names so an agent can adjust the head without regenerating the body.

## Pose and check

`asm.create` puts a revolute joint on the Z axis with ±60° range. `asm.pose` rotates the head by 40°.
Check `data.transforms` and the positive `data.min_gap_mm` from `asm.interference`.
The example measures approximately 0.99 mm in this pose. The geometry is voxel-derived, so compare
that gap with the resolution before drawing conclusions about small details.

`data.assembly` and `data.pose` are movable workspace references. `owl.glb` is a static export.
The joint describes motion in software. A manufactured swivel would need a pin, socket,
retention and clearance tests. See [SDF shapes](../domains/meshes-and-sdf.md).
