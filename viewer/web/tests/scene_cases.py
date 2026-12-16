"""Generate disposable viewer assets without opening any existing model or client profile."""

from __future__ import annotations

import base64
import json
import os
import tempfile
from pathlib import Path


def generate():
    import numpy as np
    from jsonschema import Draft202012Validator

    from cad_for_ai import call
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.kernel.pointcloud import PointCloudModel
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.kernel.surface import SurfaceModel
    from cad_for_ai.viewer.display import export_model

    contract = Path(__file__).resolve().parents[2] / "schemas/viewer-index-1.json"
    validator = Draft202012Validator(json.loads(contract.read_text(encoding="utf-8")))

    def send(name, obj, **params):
        glb, index = export_model(obj, quality="d15c0a11", **params)
        validator.validate(index)
        print(json.dumps({"name": name, "index": index, "glb": base64.b64encode(glb).decode("ascii")}, allow_nan=False))

    matrix = np.eye(4)
    matrix[:3, 3] = [-1e6, 3e7, 42.375]
    send("translated", get_fixture("box", x_mm=12, y_mm=30, z_mm=5)[0].transform(matrix))
    send("hinge", get_fixture("asm_hinge")[0])
    bracket = get_fixture("bracket", kernel="brep")[0]
    send("bracket", bracket)
    send("preview", bracket, preview=True)
    sphere = call("mesh.primitive", shape="sphere", r_mm=32, segments=256, feature="round").model()
    send("dense", sphere)
    send("reduced", sphere, max_tris=4096)
    wide = call("mesh.primitive", shape="sphere", r_mm=32, segments=380, feature="wide").model()
    send("wide", wide)
    points = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
    palette = np.array([[255, 0, 0], [0, 0, 255], [0, 255, 0], [128, 128, 128]])
    send("scan", PointCloudModel(points=points, colors=palette))
    send(
        "single",
        SurfaceModel(
            verts=points[:3],
            tris=np.array([[0, 1, 2]]),
            labels=np.array([1]),
            names=NameTable({1: "sheet.side"}),
        ),
    )
    send(
        "surface",
        SurfaceModel(
            verts=points,
            tris=np.array([[0, 1, 2], [0, 2, 3]]),
            labels=np.array([5, 7]),
            names=NameTable({5: "panel.front", 7: "panel.back"}),
            attrs={"color": np.repeat(palette[:2], 3, axis=0)},
        ),
    )
    edges = [
        {"id": "e0", "type": "line", "p0": [0, 0], "p1": [1, 2]},
        {"id": "e1", "type": "circle", "c": [3, 4], "r": 2},
    ]
    send("sketch", SketchModel(entities=edges, plane=((10, 20, 30), (1, 0, 0), (0, 0, 1))))
    send("flat", FlatModel(layers={"CUT": edges}))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cad-viewer-scenes-") as root:
        before = Path.cwd()
        for key in list(os.environ):
            if key.startswith("CADFORAI_"):
                del os.environ[key]
        for key in (
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "XDG_STATE_HOME",
            "XDG_DATA_HOME",
            "CADFORAI_WORKSPACE",
        ):
            os.environ[key] = root
        os.environ.update(
            CADFORAI_ALLOW_PLUGINS="0", CADFORAI_ALLOW_SCRIPTS="0", CADFORAI_DAEMON="off", CADFORAI_MAX_WORKERS="2"
        )
        try:
            os.chdir(root)
            generate()
        finally:
            os.chdir(before)
