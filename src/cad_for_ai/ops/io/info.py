"""io.info: what a model file holds, from its header and a quick scan, without importing it (section 8.2).

Per format: STL triangle count and binary/ascii; 3MF unit, build items, triangles and application; OBJ, PLY and OFF
element counts; glTF meshes, triangles and version (metres); XYZ/PTS points; STEP schema, header unit, faces,
entities and products (read from the text, no OCP); IGES unit and entities; BREP format version and faces; DXF
version, $INSUNITS unit, entities and layers; SVG version, width unit, shapes and layers. Formats that plugins add
without a header reader are read and summarised.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn

__all__ = ["info"]

_TETRA_STL = (
    "solid t\n"
    "facet normal 0 0 -1\nouter loop\nvertex 0 0 0\nvertex 0 10 0\nvertex 10 0 0\nendloop\nendfacet\n"
    "facet normal 0 -1 0\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 0 10\nendloop\nendfacet\n"
    "facet normal -1 0 0\nouter loop\nvertex 0 0 0\nvertex 0 0 10\nvertex 0 10 0\nendloop\nendfacet\n"
    "facet normal 1 1 1\nouter loop\nvertex 10 0 0\nvertex 0 10 0\nvertex 0 0 10\nendloop\nendfacet\n"
    "endsolid t\n"
)
_TETRA_OBJ = "v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 10\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n"
_LINE_DXF = (
    "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n"
    "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0\n20\n0\n30\n0\n11\n10\n21\n0\n31\n0\n0\nENDSEC\n0\nEOF\n"
)


def _headers() -> dict[str, Callable[[Path], dict[str, Any]]]:
    from cad_for_ai.lib.formats import dxf, meshfmt, pointcloud, step, svg, threemf

    return {
        "stl": lambda p: meshfmt.info_mesh(p, "stl"),
        "obj": lambda p: meshfmt.info_mesh(p, "obj"),
        "ply": lambda p: meshfmt.info_mesh(p, "ply"),
        "off": lambda p: meshfmt.info_mesh(p, "off"),
        "glb": lambda p: meshfmt.info_mesh(p, "glb"),
        "gltf": lambda p: meshfmt.info_mesh(p, "gltf"),
        "3mf": threemf.info_3mf,
        "xyz": pointcloud.info_points,
        "pts": pointcloud.info_points,
        "step": step.info_step,
        "iges": step.info_iges,
        "brep": step.info_brep,
        "dxf": dxf.info_dxf,
        "svg": svg.info_svg,
        "scad": lambda p: {"units_declared": None},
    }


def _by_reading(ctx: Ctx, spec: Any, path: Path) -> dict[str, Any]:
    """A format without a header reader: read it and count what the model holds."""
    from cad_for_ai.lib.formats import meshfmt

    model = spec.func(path, units=None, ctx=ctx)
    stats = meshfmt.model_stats(model)
    return {
        "objects": 1,
        "tris": stats.get("tris"),
        "faces": stats.get("faces"),
        "points": stats.get("points"),
        "units_declared": None,
    }


@op(
    "io.info",
    version="1.0.0",
    returns={
        "format": Metric("str", "file format", priority=0),
        "bytes": Metric("count", "file size"),
        "units_declared": Metric("enum", "unit the file declares (null: unitless)", priority=0),
        "objects": Metric("count", "objects, build items, meshes, products or layers"),
        "tris": Metric("count", "triangles (mesh formats)"),
        "faces": Metric("count", "faces (B-rep faces, polygon faces)"),
        "entities": Metric("count", "entities (STEP records, DXF and SVG shapes, IGES directory entries)"),
        "points": Metric("count", "points (point clouds, PLY without faces)"),
        "version": Metric("str", "format version or variant (binary/ascii, schema, $ACADVER, application)"),
        "helpers": Metric(
            "table",
            "3MF: bodies of a slicer project that io.read leaves out or cuts out: name, role, object",
            shape="table",
        ),
    },
    cost="fast",
    stability="stable",
    exclusive=[("path", "content")],
    errors=("E_REF_NOT_FOUND", "E_PARAM_RANGE", "E_PARAM_MISSING", "E_TOO_LARGE", "E_MODEL_LOAD"),
    keywords=("inspect", "header", "units", "file", "format", "triangles", "step", "stl", "3mf", "dxf"),
    validated_by=(
        "tests/ops/io/test_info.py::test_stl_counts",
        "tests/ops/io/test_info.py::test_3mf_unit_and_objects",
        "tests/ops/io/test_info.py::test_step_header",
        "tests/ops/io/test_info.py::test_dxf_and_svg_entities",
        "tests/ops/io/test_info.py::test_xyz_points",
    ),
    examples=[
        Example(
            {"content": "1 2 3", "format": "xyz"},
            expect={"points": (1, 0)},
            note="an inline one-point XYZ cloud (one line, so it runs as shown in any shell)",
        ),
        Example(
            {"content": _TETRA_STL, "format": "stl"},
            expect={"tris": (4, 0), "objects": (1, 0)},
            note="an inline ASCII STL tetrahedron: 4 facets, version ascii, no unit",
        ),
        Example(
            {"content": _TETRA_OBJ, "format": "obj"},
            expect={"tris": (4, 0), "faces": (4, 0)},
            note="the same tetrahedron as OBJ: 4 polygon faces",
        ),
        Example(
            {"content": _LINE_DXF, "format": "dxf"},
            expect={"entities": (1, 0), "objects": (1, 0)},
            note="an R2000 DXF with one LINE on layer 0: $INSUNITS 4 = mm, version AC1015",
        ),
    ],
)
def info(
    ctx: Ctx,
    path: FileIn | None = None,
    content: str | None = None,
    format: str | None = None,
    encoding: Literal["text", "base64"] = "text",
) -> Result:
    """What a model file holds from its header and a quick scan: format, unit, counts.

    Args:
        path: the file.
        content: inline file text, or base64 of a binary file (instead of path).
        format: format name or extension when the extension does not say it.
        encoding: text, or base64 for binary content.
    """
    from cad_for_ai.lib.formats import meshfmt

    if path is None and content is None:
        raise CadError(
            "E_PARAM_MISSING",
            "io.info needs path= or content=",
            "pass path=<file>, or content= with format=",
            param="path",
        )
    if path is not None:
        try:
            file = Path(ctx.workspace.file_path(path))
        except NotImplementedError:
            file = Path(path)
        if not file.is_file():
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no file {Path(path).as_posix()}",
                "check the path (a relative path is looked up in the project folder, then in the current directory)",
                param="path",
            )
        spec = meshfmt.find_extension("reader", format, file)
    else:
        file, fmt_name = meshfmt.inline_file(ctx, str(content), encoding, format)
        spec = meshfmt.find_extension("reader", fmt_name, None)
    header = _headers().get(spec.fmt)
    try:
        try:
            found = header(file) if header is not None else _by_reading(ctx, spec, file)
        except CadError:
            raise
        except (OSError, ValueError, KeyError, IndexError, struct.error) as exc:
            raise CadError(
                "E_MODEL_LOAD", f"cannot read the {spec.fmt} header of {file.name}: {exc}", "check the file"
            ) from exc
    except CadError as exc:
        if exc.code == "E_MODEL_LOAD" and content is not None and encoding == "text":
            hinted = meshfmt.base64_hint(str(content))
            if hinted is not None:
                raise meshfmt.base64_error(hinted) from exc
        raise
    data: dict[str, Any] = {"format": spec.fmt, "bytes": file.stat().st_size, **found}
    data = {k: v for k, v in data.items() if v is not None}
    parts = [f"{spec.fmt} {data['bytes']} bytes"]
    if data.get("units_declared"):
        parts.append(f"units {data['units_declared']}")
    else:
        parts.append("no units declared")
    for key in ("objects", "tris", "faces", "entities", "points"):
        if data.get(key):
            word = key if data[key] != 1 else {"entities": "entity"}.get(key, key[:-1])
            parts.append(f"{data[key]} {word}")
    if data.get("helpers"):
        from cad_for_ai.lib.formats import threemf

        parts.append(threemf.helper_words(data["helpers"]["rows"]))
    # counts read from the header or the text: exact, but no geometry was built (analytic, not exact_mesh)
    return Result(data=data, method="analytic", accuracy={"rel": 0.0}, summary=", ".join(parts))
