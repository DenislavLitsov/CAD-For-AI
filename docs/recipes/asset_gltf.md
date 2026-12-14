---
op: mesh.decimate
since: "1.0.0"
stability: stable
kernels: [mesh, surface]
tier: P0
---

# Repair and simplify a mesh for glTF export

Close a small break, reduce triangle count within a deviation budget and reopen the GLB to verify the result.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-asset_gltf
cd demo-asset_gltf
python ../examples/asset_gltf/example.py
```

The [Python script](../../examples/asset_gltf/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai measure.summary model=asset.glb
```

## Repair before reducing detail

The script takes one triangle out of a 10 mm radius sphere. To process a real file,
pass the saved model from `io.read` to `mesh.repair`. The example sets `voxel_fallback=False` so
an unsuccessful local repair stops the workflow instead of rebuilding the whole surface.
Check `data.holes_filled` and the input units before simplifying.

`mesh.decimate` uses `tol_mm=0.08`. The reported `hausdorff_mm` is a sampled distance.
The reference run reduced 3,968 triangles to 1,500 at about 0.055 mm deviation. Exact counts can
vary by platform. Require fewer triangles and a deviation within the design budget.

## Inspect the deliverable

The script writes `asset.glb` without a metadata sidecar and reads the file again. The reopened mesh
must have one watertight body. The recorded byte count includes the GLB container. Before using a real
game asset, also inspect its shading, UV seams and materials. See [mesh operations](../domains/meshes-and-sdf.md).
