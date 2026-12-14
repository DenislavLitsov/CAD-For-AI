# CAD_For_AI viewer

[Open the prototype source](prototype). The viewer runs in a browser and uses the sample models in this repository.
You can rotate and section the models, select named faces, measure distances and compare revisions.

## Run locally

From the repository root, start a local server with Python.

```sh
python -m http.server 8765 --bind 127.0.0.1 --directory viewer/prototype
```

Open [the viewer](http://127.0.0.1:8765/) in a WebGL-enabled browser. Stop the server with Ctrl+C.
Use a window at least 640 pixels wide. There is no build step. The page loads Three.js, camera-controls, Lucide
and two fonts from jsDelivr, so it needs internet access.

## Try the sample project

1. Choose **Try the sample project**. Drag to orbit and scroll to zoom.
2. Click a face to see its name and area. In a narrow window, choose **Details** to expand the inspector.
3. Press **M** and click two points to measure the distance. Press **Escape** to leave the tool.
4. Press **S** to try a section view. Use the **Findings** menu to switch to dimension lines.
5. Press **N** to simulate a new revision. Select **Compare** to inspect the changes. Open the **Prototype** menu
   at the bottom left to reset the demo.

The project list, file picker, AI connections, notes, findings and revision events are simulated. The prototype
does not open personal files, start an AI app or change its settings. Copy buttons use the system clipboard.
Measurements use the sample meshes. Reloading resets the demo.

## Check the assets

With the development dependencies installed, run the following command at the repository root.

```sh
python -m pytest -m integration tests/integration/test_viewer_assets.py
```

The checks match each GLB mesh to its JSON metadata and verify face names, triangle counts and finding references.
