# Readers and writers

`io.read` and `io.write` pick a reader or writer by file extension (or `format=`) through the extension index, so a
plugin adds a file format without touching the io package.

```python
from pathlib import Path
import manifold3d as m3d
from cad_for_ai.plugin import CadError, Ctx, MeshModel, reader, writer


@reader("xyzbox", exts=(".xyzbox",), produces=("mesh",), units="file")
def read_xyzbox(path: Path, *, units: str | None, ctx: Ctx, **opts) -> MeshModel:
    x, y, z = (float(v) for v in path.read_text(encoding="utf-8").split())
    return MeshModel.from_manifold(m3d.Manifold.cube((x, y, z)), feature="box", roles_by_normal=True)


@writer("xyzbox", exts=(".xyzbox",), accepts=("mesh",))
def write_xyzbox(model, path: Path, *, units: str, tol_mm: float, angle_deg: float, ctx: Ctx, **opts) -> dict:
    (x0, y0, z0), (x1, y1, z1) = model.bbox()
    path.write_text(f"{x1 - x0} {y1 - y0} {z1 - z0}", encoding="utf-8")
    return {"bytes": path.stat().st_size}
```

- `produces` / `accepts` name model kinds: `mesh surface pointcloud brep sketch flat asm toolpath` or a registered
  kind.
- `units="file"`: the format declares its units and the reader converts to mm. `"none"`: io.read applies its
  `units=` parameter, else mm with W_UNITS_ASSUMED.
- Name the faces: `roles_by_normal=True` gives `box.top`, `box.side[+x]`; `MeshModel.from_arrays(..., labels,
  names)` takes your own groups.
- Unreadable file: `CadError("E_MODEL_LOAD", msg, fix)`; bad content: `E_MODEL_INVALID`; never a raw exception.
- A writer writes exactly `path` and returns metrics (`bytes`, `tris`, ...). Persist names, tags and intents where
  the format allows (metadata or a `<file>.cadforai.json` sidecar) so a round trip restores them.
- One module owns an extension: registering it again elsewhere raises ValueError.
- Import heavy parsers (ezdxf, trimesh) inside the functions.

Scaffold: `cadforai plugin new <plugin> --kind format` writes a reader, a writer and a round-trip test.
