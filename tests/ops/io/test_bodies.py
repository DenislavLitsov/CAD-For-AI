"""Files with several bodies: inside out, overlapping, there twice, one in another, mirrored and scaled copies, helper
bodies of a slicer project. The files are written in the test with numpy, struct and zipfile, the volumes are worked out by
hand."""

from __future__ import annotations

import io
import itertools
import struct
import zipfile
from pathlib import Path

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.mesh import Material, MeshModel
from cad_for_ai.kernel.model import Intent
from cad_for_ai.kernel.select import select
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.testing import call, envelope

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
Part = tuple[np.ndarray, np.ndarray]
FORMATS = ["stl", "obj", "ply", "off", "3mf", "glb"]


# --- shapes and files, independent of the toolkit ----------------------------------------------------------------------


def box(lo: tuple[float, ...], hi: tuple[float, ...], turn: np.ndarray | None = None) -> Part:
    """A box with its triangles facing outwards, turned about the origin by a 3x3 matrix."""
    corners = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    verts = np.asarray(lo, float) + corners * (np.asarray(hi, float) - np.asarray(lo, float))
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    return (verts if turn is None else verts @ turn.T), tris


def joined(*parts: Part) -> Part:
    first = np.cumsum([0, *(len(v) for v, _ in parts)])
    return np.vstack([v for v, _ in parts]), np.vstack([t + n for (_, t), n in zip(parts, first)])


def inside_out(part: Part) -> Part:
    return part[0], part[1][:, ::-1]


def volume(part: Part) -> float:
    """The plain sum over the triangles, negative for a body that is inside out."""
    a, b, c = (part[0][part[1][:, k]] for k in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def turned(axis: tuple[float, ...], deg: float) -> np.ndarray:
    x, y, z = np.asarray(axis, float) / np.linalg.norm(axis)
    k, a = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]]), np.radians(deg)
    return np.eye(3) + np.sin(a) * k + (1 - np.cos(a)) * k @ k


def mesh_xml(part: Part, extra: str = "") -> str:
    verts = "".join('<vertex x="{!r}" y="{!r}" z="{!r}"/>'.format(*map(float, p)) for p in part[0])
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{extra}/>' for a, b, c in part[1].tolist())
    return f"<mesh><vertices>{verts}</vertices><triangles>{tris}</triangles></mesh>"


def package(resources: str, build: str, files: dict[str, str] | None = None, unit: str = "millimeter") -> bytes:
    """A 3MF with this content."""
    prod = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{rel}"><Relationship Target="/3D/3dmodel.model" Id="r0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        zf.writestr(
            "3D/3dmodel.model",
            f'<model unit="{unit}" xmlns="{CORE}" xmlns:p="{prod}"><resources>{resources}</resources>'
            f"<build>{build}</build></model>",
        )
        for name, text in (files or {}).items():
            zf.writestr(name, text)
    return out.getvalue()


def glb(part: Part) -> bytes:
    import json

    verts, index = (part[0] / 1000).astype("<f4"), part[1].reshape(-1).astype("<u4")
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {
                "bufferView": 0, "componentType": 5126, "count": len(verts), "type": "VEC3",
                "min": verts.min(0).tolist(), "max": verts.max(0).tolist(),
            },
            {"bufferView": 1, "componentType": 5125, "count": len(index), "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteLength": verts.nbytes},
            {"buffer": 0, "byteOffset": verts.nbytes, "byteLength": index.nbytes},
        ],
        "buffers": [{"byteLength": verts.nbytes + index.nbytes}],
    }  # fmt: skip
    head = json.dumps(doc).encode()
    head += b" " * (-len(head) % 4)
    body = verts.tobytes() + index.tobytes()
    chunks = struct.pack("<I4s", len(head), b"JSON") + head + struct.pack("<I4s", len(body), b"BIN\0") + body
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def file_of(part: Part, fmt: str) -> bytes:
    verts, tris = part
    points = [" ".join(f"{c:.9g}" for c in p) for p in verts]
    if fmt == "stl":
        rec = np.zeros(len(tris), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
        rec["v"] = verts[tris]
        return b"\0" * 80 + np.uint32(len(tris)).tobytes() + rec.tobytes()
    if fmt == "obj":
        faces = [f"f {a + 1} {b + 1} {c + 1}" for a, b, c in tris.tolist()]
        return "\n".join([*(f"v {p}" for p in points), *faces, ""]).encode()
    rows = [f"3 {a} {b} {c}" for a, b, c in tris.tolist()]
    if fmt == "ply":
        head = ["ply", "format ascii 1.0", f"element vertex {len(verts)}"]
        head += [f"property float {c}" for c in "xyz"]
        head += [f"element face {len(tris)}", "property list uchar int vertex_indices", "end_header"]
        return "\n".join([*head, *points, *rows, ""]).encode()
    if fmt == "off":
        return "\n".join(["OFF", f"{len(verts)} {len(tris)} 0", *points, *rows, ""]).encode()
    if fmt == "glb":
        return glb(part)
    return package(f'<object id="1" type="model">{mesh_xml(part)}</object>', '<item objectid="1"/>')


def saved(name: str, data: bytes) -> str:
    root = Path(Workspace.find().root)
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_bytes(data)
    return name


def read(name: str, data: bytes, **params: object) -> dict:
    """io.read of a file with this content; its model is saved as "part"."""
    path = saved(name, data)
    if name.rsplit(".", 1)[-1] in ("stl", "obj", "ply", "off"):
        params.setdefault("units", "mm")
    env = envelope("io.read", path=path, save_as="part", **params)
    assert env["ok"], env.get("error")
    return env


def tagged(model: object, tag: str) -> object:
    """What the one face with this tag is like: area, middle, normal."""
    (name,) = select(model, tag).names
    return model.face_props(next(label for label, n in model.names.items() if n == name))


def faulty(env: dict) -> list[str]:
    return [w["msg"] for w in env.get("warn", []) if w["code"] == "W_BODIES_FAULTY"]


# --- the bodies of one mesh --------------------------------------------------------------------------------------------

TURN = turned((1, 2, 3), 40)
PLATE = box((0, 0, 0), (10, 20, 30), TURN)  # 6000
SMALL = box((50, 0, 0), (60, 10, 10), TURN)  # 1000, apart from it
SHIFTED = box((5, 0, 0), (15, 20, 30), TURN)  # 6000, half of it in the plate
ROOM = box((2, 2, 2), (8, 18, 28), TURN)  # 6 x 16 x 26 = 2496, inside the plate
BESIDE = box((10, 5, 5), (20, 15, 15), TURN)  # 1000, touches the plate
BAD = {
    "inside_out": (joined(PLATE, inside_out(SMALL)), 7000, 5000, 2, "1 body is inside out, turned round: 1000 mm3"),
    "all_inside_out": (inside_out(joined(PLATE, inside_out(ROOM), SMALL)), 4504, -4504, 2, "2 bodies are inside out"),
    "overlap": (joined(PLATE, SHIFTED), 9000, 12000, 1, "2 bodies overlap, united: 6000 + 6000 mm3"),
    "twice": (joined(PLATE, PLATE), 6000, 12000, 1, "1 body is there twice, counted once: 6000 mm3"),
    "buried": (joined(PLATE, ROOM), 6000, 8496, 1, "1 body lies in the material of another one, adding nothing"),
}


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("case", BAD)
def test_faulty_bodies_are_put_right_in_every_format(case: str, fmt: str) -> None:
    """The volume of the material and not the plain sum, with a warning that names the body, its volume and both numbers.
    The saved model weighs the same (density 1: a gram per 1000 mm3), has its centre inside its box and is a valid solid
    with as many bodies; heal=true changes nothing about it."""
    part, right, plain, bodies, words = BAD[case]
    assert volume(part) == pytest.approx(plain)
    env = read(f"{case}.{fmt}", file_of(part, fmt))
    data = env["data"]
    assert data["kind"] == "mesh" and data["watertight"] is True and data["bodies"] == bodies
    assert data["volume_mm3"] == pytest.approx(right, rel=1e-5)
    (msg,) = faulty(env)
    assert msg.startswith(f"{case}.{fmt}: {words}")
    assert f"volume {right} mm3, the plain sum is {plain} mm3" in msg
    assert env["summary"].endswith("(faulty bodies)")
    mass = call("measure.mass", model="part", density_g_cm3=1.0).data
    assert mass["volume_mm3"] == pytest.approx(right, rel=1e-5) and mass["mass_g"] == pytest.approx(right / 1000)
    lo, hi = np.asarray(data["bbox_min_mm"]), np.asarray(data["bbox_max_mm"])
    assert ((lo < mass["com_mm"]) & (mass["com_mm"] < hi)).all() and min(mass["principal_g_mm2"]) > 0
    check = call("check.solid", model="part")
    assert check.verdict == "pass" and check.data["valid"] is True and check.data["bodies"] == bodies
    healed = read(f"{case}.{fmt}", file_of(part, fmt), heal=True)
    assert healed["data"]["volume_mm3"] == pytest.approx(right, rel=1e-5)


@pytest.mark.parametrize("fmt", FORMATS)
def test_good_files_stay_as_they_are(fmt: str) -> None:
    """A part with a real cavity, one that touches it and one apart: no warning, 6000 - 2496 + 1000 + 1000 = 5504 mm3 in
    three bodies, all 48 triangles, a valid solid; the same after writing and reading it again."""
    part = joined(PLATE, inside_out(ROOM), BESIDE, SMALL)
    for name, data in ((f"good.{fmt}", file_of(part, fmt)), (f"again.{fmt}", None)):
        if data is None:
            call("io.write", model="part", path=name)
            data = (Path(Workspace.find().root) / name).read_bytes()
        env = read(name, data)
        assert "warn" not in env or not faulty(env)
        assert env["data"]["volume_mm3"] == pytest.approx(5504, rel=1e-5)
        assert (env["data"]["bodies"], env["data"]["tris"]) == (3, 48)
    assert call("check.solid", model="part").data["bodies"] == 3


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("case", BAD)
def test_the_file_itself_is_judged_as_it_is(case: str, fmt: str) -> None:
    """check.solid of a file, by its name: not valid, though a solid read from it is, with the reason and one warning of each
    kind; measure.summary gives the volume of the material and calls the file invalid. A good file passes both."""
    part, right, _, bodies, _ = BAD[case]
    name = saved(f"{case}.{fmt}", file_of(part, fmt))
    env = envelope("check.solid", model=name)
    assert env["ok"] and env["verdict"] == "fail" and env["data"]["valid"] is False
    assert env["data"]["bodies"] == bodies and env["data"]["watertight"] is True
    wrong = {"inside_out": "a body inside out", "all_inside_out": "2 bodies inside out", "overlap": "2 bodies overlap"}
    wrong |= {"twice": "a body twice", "buried": "a body in the material of another"}
    assert f"invalid: {wrong[case]}" in env["summary"]
    codes = [w["code"] for w in env["warn"]]
    assert codes.count("W_BODIES_FAULTY") == 1 and len(set(codes)) == len(codes)
    assert "turned round" not in faulty(env)[0] and "united" not in faulty(env)[0]  # nothing was done to it
    look = envelope("measure.summary", model=name)
    assert look["data"]["volume_mm3"] == pytest.approx(right, rel=1e-5) and look["data"]["valid"] is False
    good = saved(f"good.{fmt}", file_of(joined(PLATE, inside_out(ROOM), BESIDE, SMALL), fmt))
    assert envelope("check.solid", model=good)["verdict"] == "pass"
    assert envelope("measure.summary", model=good)["data"]["valid"] is True


@pytest.mark.parametrize("turn", [0, 17, 45])
@pytest.mark.parametrize("fmt", FORMATS)
def test_a_pin_in_its_hole_comes_back_as_two_bodies(fmt: str, turn: int) -> None:
    """A plate of 40 x 30 x 8 mm and the pin that fills its hole, made and written here: 9600 mm3 in two bodies, whichever
    corners of the two circles meet, without a warning, as a solid and as a surface, and all of it is valid."""
    call("part.primitive", shape="box", size_mm=[40, 30, 8], save_as="block")
    call("part.primitive", shape="cylinder", r_mm=5, h_mm=8, save_as="pin")
    call("part.boolean", a="block", b="pin", op="cut", save_as="plate")
    call("model.transform", model="pin", rotate_deg=[0, 0, turn], save_as="pin2")
    call("asm.create", parts={"plate": "plate", "pin": "pin2"}, save_as="both")
    name = f"both.{fmt}"
    call("io.write", model="both", path=name, sidecar=False)
    params = {"units": "mm"} if fmt in ("stl", "obj", "ply", "off") else {}
    env = envelope("io.read", path=name, as_kind="mesh", save_as="part", **params)
    assert env["ok"] and not faulty(env), env
    assert env["data"]["volume_mm3"] == pytest.approx(9600, rel=1e-5) and env["data"]["bodies"] == 2
    skin = envelope("io.read", path=name, as_kind="surface", save_as="skin", **params)
    assert skin["data"]["watertight"] is True and not faulty(skin)
    look = call("measure.summary", model="skin").data
    assert look["valid"] is True and look["bodies"] == 2 and look["volume_mm3"] == pytest.approx(9600, rel=1e-5)
    for model in ("part", "skin"):
        check = call("check.solid", model=model)
        assert check.verdict == "pass" and check.data["bodies"] == 2, check.summary


def round_parts() -> dict[str, float]:
    """A block of 30 mm with a closed ball-shaped room of radius 8 ("hollow"), the ball that fills it, the block in halves
    (cut at z = 0), the ball in halves (at x = 0 and at z = 0), and the volume of each by formula."""
    call("part.primitive", shape="box", size_mm=[30, 30, 30], save_as="block")
    call("part.primitive", shape="sphere", r_mm=8, save_as="ball")
    call("part.primitive", shape="box", size_mm=[100, 100, 100], save_as="tool")
    for name, at in (("block", (0, 0, 0)), ("ball", (0, 0, 0)), ("tool", (50, 0, 0)), ("tool", (0, 0, 50))):
        look = call("measure.summary", model=name).data
        middle = [(a + b) / 2 for a, b in zip(look["bbox_min_mm"], look["bbox_max_mm"])]
        way = "xz"[at[0] == 0] if name == "tool" else ""
        call("model.transform", model=name, translate_mm=[a - m for a, m in zip(at, middle)], save_as=name + way)
    call("part.boolean", a="block", b="ball", op="cut", save_as="hollow")
    for name, way in (("ball", "x"), ("ball", "z"), ("hollow", "z")):
        for k, op in ((1, "intersect"), (2, "cut")):
            call("part.boolean", a=name, b=f"tool{way}", op=op, save_as=f"{name}_{way}{k}")
    ball = 4 / 3 * np.pi * 8**3
    volumes = {"ball": ball, "hollow": 27000 - ball, "hollow_z1": 13500 - ball / 2, "hollow_z2": 13500 - ball / 2}
    return volumes | {f"ball_{half}": ball / 2 for half in ("x1", "x2", "z1", "z2")}


# parts of one file -> how many of them lie in others and are only named
ROUND = {
    "a closed room and two half balls": (["hollow", "ball_x1", "ball_x2"], 0),
    "the same, cut across": (["hollow", "ball_z1", "ball_z2"], 0),
    "two halves of the block round the ball": (["hollow_z1", "hollow_z2", "ball"], 0),
    "all four halves": (["hollow_z1", "hollow_z2", "ball_x1", "ball_x2"], 0),
    "the ball and its two halves": (["ball", "ball_x1", "ball_x2"], 2),
}


def round_file(case: str, volumes: dict[str, float], fmt: str, **tolerance: float) -> None:
    """Writes the parts of a case to one file, reads it and compares volume, number of bodies and warnings."""
    parts, buried = ROUND[case]
    call("asm.create", parts={part: part for part in parts}, save_as="all")
    call("io.write", model="all", path=f"all.{fmt}", sidecar=False, **tolerance)
    params = {"units": "mm"} if fmt in ("stl", "obj") else {}
    env = envelope("io.read", path=f"all.{fmt}", as_kind="mesh", save_as="part", **params)
    assert env["ok"], env.get("error")
    right = sum(volumes[part] for part in parts[: len(parts) - buried])
    assert env["data"]["volume_mm3"] == pytest.approx(right, rel=3e-3), (case, faulty(env))
    assert env["data"]["bodies"] == len(parts) - buried, case
    if buried:
        assert f"{buried} bodies lie in the material of others" in faulty(env)[0]
    else:
        assert not faulty(env), case


@pytest.mark.brep
@pytest.mark.parametrize("fmt", ["stl", "obj", "glb", "3mf"])
def test_round_parts_that_touch_come_back_as_they_are(fmt: str) -> None:
    """Exact solids that touch along a ball, each with facets of its own, written as one file and read back: the volume of
    each part, a body for each, no warning, a valid file. The halves in the ball itself add nothing, and both are named."""
    volumes = round_parts()
    for case, (parts, buried) in ROUND.items() if fmt == "stl" else list(ROUND.items())[:1]:
        round_file(case, volumes, fmt, angle_deg=10.0)
        if fmt != "3mf":  # there the parts stay parts
            check = call("check.solid", model=f"all.{fmt}")
            assert check.data["valid"] is (not buried) and check.data["bodies"] == len(parts) - buried, check.summary


@pytest.mark.brep
def test_round_parts_that_touch_at_the_default_tolerance() -> None:
    """The same as nobody sets a tolerance: 130000 triangles, a closed room and what fills it, the halves round a ball."""
    volumes = round_parts()
    for case in ("a closed room and two half balls", "two halves of the block round the ball"):
        round_file(case, volumes, "stl")


@pytest.mark.brep
def test_a_thread_and_the_nut_that_was_cut_with_it() -> None:
    """An exact M6 thread of 4 mm in a square nut of 9 x 9 x 2 mm that was cut with it: their flanks have facets of their own
    that miss each other by up to 60 degrees along the turns of the thread. Two bodies, no warning, a valid file, and the
    volume of both, made with coarse facets."""
    call("std.thread", spec="M6x1", length_mm=4, kernel="brep", save_as="rod")
    call("part.primitive", shape="box", size_mm=[9, 9, 2], save_as="block")
    look = {name: call("measure.summary", model=name).data for name in ("rod", "block")}
    shift = [
        sum(look["rod"][k][i] for k in ("bbox_min_mm", "bbox_max_mm")) / 2
        - sum(look["block"][k][i] for k in ("bbox_min_mm", "bbox_max_mm")) / 2
        for i in range(3)
    ]
    call("model.transform", model="block", translate_mm=shift, save_as="block")
    call("part.boolean", a="block", b="rod", op="cut", save_as="nut")
    call("asm.create", parts={"rod": "rod", "nut": "nut"}, save_as="both")
    call("io.write", model="both", path="both.stl", sidecar=False, angle_deg=20.0)
    right = sum(call("measure.summary", model=name).data["volume_mm3"] for name in ("rod", "nut"))
    env = envelope("io.read", path="both.stl", units="mm", save_as="part")
    assert env["ok"] and not faulty(env), faulty(env)
    assert env["data"]["bodies"] == 2 and env["data"]["volume_mm3"] == pytest.approx(right, rel=2e-3)
    alone = sorted(body.volume_mm3() for body in Workspace.find().load("part").decompose())
    assert alone == pytest.approx(
        sorted(call("measure.summary", model=name).data["volume_mm3"] for name in ("rod", "nut")), rel=5e-3
    )


@pytest.mark.brep
def test_one_of_several_parts_that_touch_is_inside_out() -> None:
    """A block of 20 mm with two pins that cross in it, in four parts that fill it: the block, a pin, the other one without the
    crossing, and the crossing. Whichever of them is inside out, it is named and turned round, and the four are 8000 mm3. The
    block is most of the file, so the sense of the file says nothing about the others."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.convert import to_mesh

    shapes = [BRepPrimAPI_MakeBox(gp_Pnt(-10, -10, -10), 20, 20, 20).Shape()]
    for at, way, radius in (((4, 3, -20), (0, 0, 1), 4), ((-20, 0, 2), (1, 0, 0), 3)):
        pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*way)), radius, 40).Shape()
        shapes = [op(shape, pin).Shape() for shape in shapes for op in (BRepAlgoAPI_Cut, BRepAlgoAPI_Common)]
    parts = []
    for shape in shapes:
        mesh = to_mesh(BrepModel.from_shape(shape, feature="part"), tol_mm=0.01, angle_deg=15.0)
        verts, tris, _ = mesh.arrays()
        parts.append((np.asarray(verts), np.asarray(tris).astype(int)))
    assert sum(map(volume, parts)) == pytest.approx(8000, rel=1e-3) and len(parts) == 4
    for k in range(4):
        for seed in range(4):
            verts, tris = joined(*(inside_out(p) if i == k else p for i, p in enumerate(parts)))
            tris = tris[np.random.default_rng(seed).permutation(len(tris))]
            env = read("parts.stl", file_of((np.round(verts, 7) @ turned((1, seed, 2), 30 * seed).T, tris), "stl"))
            assert env["data"]["volume_mm3"] == pytest.approx(8000, rel=1e-3) and env["data"]["bodies"] == 4
            (msg,) = faulty(env)
            assert f"1 body is inside out, turned round: {volume(parts[k]):.4g}"[:-1] in msg and "overlap" not in msg
        assert call("check.solid", model="parts.stl").data["valid"] is False


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_insert_a_hair_larger_than_its_room_is_kept(fmt: str) -> None:
    """A press fit, or a rounding: the insert reaches 0.001 or 0.005 mm into the walls all round, as deep as a contact may.
    Both bodies stay as they are, 6000 - 2496 and the insert, without a warning, and the file is valid. 0.05 mm is an
    overlap: the insert lies in the material of the plate."""
    for more, bodies in ((0.001, 2), (0.005, 2), (0.05, 1)):
        insert = box((2 - more,) * 3, (8 + more, 18 + more, 28 + more), TURN)
        env = read(f"fit.{fmt}", file_of(joined(PLATE, inside_out(ROOM), insert), fmt))
        right = 3504 + (6 + 2 * more) * (16 + 2 * more) * (26 + 2 * more) if bodies == 2 else 6000
        assert env["data"]["volume_mm3"] == pytest.approx(right, rel=1e-5) and env["data"]["bodies"] == bodies
        assert len(faulty(env)) == 2 - bodies
        assert call("check.solid", model=f"fit.{fmt}").data["valid"] is (bodies == 2)


def test_touching_cubes_with_corners_in_the_middle_of_edges() -> None:
    """Four cubes of 1000 mm3 round an edge, with a corner in the middle of the edges of two of them, and sides that are cut
    from a corner of that edge: triangles without area on the common edges. Four bodies, no warning; check.solid says that
    there are such triangles and that the file is valid all the same."""

    def cube(at: tuple[float, ...], split: bool) -> Part:
        verts, tris = box(at, tuple(c + 10 for c in at))
        if not split:
            return verts, tris
        out, middle = [], {}
        for quad in tris.reshape(-1, 6)[:, [0, 1, 2, 5]].tolist():
            ring = []
            for p, q in zip(quad, (*quad[1:], quad[0])):
                key = (min(p, q), max(p, q))
                middle.setdefault(key, len(verts) + len(middle))
                ring += [p, middle[key]]
            out += [(ring[0], ring[i], ring[i + 1]) for i in range(1, 7)]
        return np.vstack([verts, [verts[list(key)].mean(axis=0) for key in middle]]), np.array(out)

    flat = 0
    for order in range(4):
        cubes = [cube((10 * (k % 2), 10 * (k // 2), 0), (k + order) % 4 < 2) for k in range(4)]
        verts, tris = joined(*cubes)
        assert volume((verts, tris)) == pytest.approx(4000)
        a, b, c = (verts[tris[:, k]] for k in range(3))
        flat = int((np.linalg.norm(np.cross(b - a, c - a), axis=1) == 0).sum())
        tris = tris[np.random.default_rng(order).permutation(len(tris))]
        env = read("cubes.stl", file_of((verts @ TURN.T, tris), "stl"))
        assert env["data"]["bodies"] == 4 and not faulty(env)
        assert env["data"]["volume_mm3"] == pytest.approx(4000, rel=1e-5)
        env = read("cubes.stl", file_of((verts, tris), "stl"))
        assert env["data"]["bodies"] == 4 and not faulty(env)
        check = call("check.solid", model="cubes.stl")
        assert check.data["valid"] is True and check.data["bodies"] == 4
    assert flat > 0


@pytest.mark.parametrize("fmt", ["obj", "off", "3mf"])
def test_good_parts_far_away_and_very_thin_ones_are_solids(fmt: str) -> None:
    """A wall in map coordinates (500 km east, 5400 km north, in mm), an angle of 6 mm sheet 10 km away, a foil of 0.016 mm and
    a wire of 0.1 mm that are 30 and 60 m long: read as solids of their volume, silent, and valid."""
    angle = joined(box((1e7, 0, 0), (1e7 + 100, 6, 50)), box((1e7, 6, 0), (1e7 + 6, 100, 50)))
    for part, right, bodies in (
        (box((5e8, 5.4e9, 0), (5e8 + 4000, 5.4e9 + 240, 2500)), 2.4e9, 1),
        (angle, 50 * (600 + 564), 2),
        (box((0, 0, 0), (30000, 300, 0.016)), 144000, 1),
        (box((0, 0, 0), (60000, 0.1, 0.1)), 600, 1),
    ):
        far = [" ".join(repr(float(c)) for c in p) for p in part[0]]
        if fmt == "obj":
            data = "\n".join(
                [*(f"v {p}" for p in far), *(f"f {a + 1} {b + 1} {c + 1}" for a, b, c in part[1].tolist()), ""]
            )
        elif fmt == "off":
            rows = [f"3 {a} {b} {c}" for a, b, c in part[1].tolist()]
            data = "\n".join(["OFF", f"{len(far)} {len(rows)} 0", *far, *rows, ""])
        env = read(f"far.{fmt}", data.encode() if fmt != "3mf" else file_of(part, fmt))
        assert env["data"]["kind"] == "mesh" and "warn" not in env
        assert env["data"]["volume_mm3"] == pytest.approx(right, rel=1e-6) and env["data"]["bodies"] == bodies
        assert call("check.solid", model="part").verdict == "pass"


def test_a_surface_keeps_what_the_file_holds() -> None:
    """as_kind=surface: the 24 triangles as stored, the small box still inside out, with the same warning about it. The
    surface is no valid solid, and its volume is still that of the material."""
    part = joined(PLATE, inside_out(SMALL))
    env = read("raw.off", file_of(part, "off"), as_kind="surface")
    assert env["data"]["kind"] == "surface" and env["data"]["watertight"] is False
    place = ", ".join(f"{c:.4g}" for c in TURN @ [55, 5, 5])
    words = f"1 body is inside out: 1000 mm3 at ({place}); as a solid 7000 mm3, the plain sum is 5000 mm3 (+40 %)"
    assert faulty(env) == [f"raw.off: {words}"]
    surface = call("io.read", path="raw.off", units="mm", as_kind="surface").models["out"]
    assert volume((np.asarray(surface.verts), np.asarray(surface.tris).astype(int))) == pytest.approx(5000)
    look = call("measure.summary", model="part").data
    assert look["volume_mm3"] == pytest.approx(7000) and look["bodies"] == 2 and look["valid"] is False
    env = envelope("check.fdm", model="part")  # an op that needs a solid says what it did
    assert [w["code"] for w in env["warn"]].count("W_BODIES_FAULTY") == 1


def test_colours_go_with_their_faces() -> None:
    """Two boxes of 10 x 20 x 30 mm that overlap by half, red and blue: the united solid keeps the red end and the blue end
    (600 mm2 each), and each colour the 5 mm of the long sides that only its own box covers (500 mm2)."""
    red, blue = box((0, 0, 0), (10, 20, 30)), box((5, 0, 0), (15, 20, 30))
    colours = '<base name="red" displaycolor="#FF0000"/><base name="blue" displaycolor="#0000FF"/>'
    resources = f'<basematerials id="9">{colours}</basematerials>' + "".join(
        f'<object id="{k}" type="model">{mesh_xml(part, f""" pid="9" p1="{k - 1}" """)}</object>'
        for k, part in ((1, red), (2, blue))
    )
    both = '<object id="3" type="model"><components><component objectid="1"/><component objectid="2"/></components></object>'
    env = read("two.3mf", package(resources + both, '<item objectid="3"/>'))
    assert env["data"]["volume_mm3"] == pytest.approx(9000)
    model = call("io.read", path="two.3mf").models["out"]
    area = {0: 0.0, 1: 0.0}
    for label in model.label_groups():
        area[model.names.material(label)] += model.face_props(label).area_mm2
    assert [m.name for m in model.materials] == ["red", "blue"]
    assert sum(area.values()) == pytest.approx(2 * (15 * 20 + 15 * 30 + 20 * 30))
    assert min(area.values()) >= 600 + 500 - 1e-6


L_SHAPE = joined(
    box((10, 4, 2), (18, 6, 3)), box((10, 6, 2), (12, 16, 3))
)  # two bars that touch, 16 + 20 mm2, 1 mm deep


@pytest.mark.parametrize("letter", ["flush", "sunk", "same colour", "with a hole beside it"])
def test_an_inlay_of_another_colour_stays(letter: str) -> None:
    """A white plate of 60 x 20 x 3 mm with a red letter of two bars in it, flush with the top: 3600 mm3, and the letter keeps
    its 36 mm2 on top and all of its sides, also in a file written from it. One that sticks out by 0.6 mm is one with the
    plate and keeps what is seen of it. In the colour of the plate it adds nothing. A negative part cuts the plate and
    leaves the letter."""
    at = np.array([0, 0, 0.6 if letter == "sunk" else 0])
    red = 0 if letter == "same colour" else 1
    names = ("white", "red")
    colours = '<base name="white" displaycolor="#FFFFFF"/><base name="red" displaycolor="#FF0000"/>'
    parts = [(box((0, 0, 0), (60, 20, 3)), 0), ((L_SHAPE[0] + at, L_SHAPE[1]), red)]
    if letter == "with a hole beside it":
        parts.append((box((30, 5, -1), (40, 15, 4)), 0))
    resources = f'<basematerials id="5">{colours}</basematerials>' + "".join(
        f'<object id="{k}" type="model" pid="5" pindex="{paint}">{mesh_xml(part)}</object>'
        for k, (part, paint) in enumerate(parts, 1)
    )
    group = "".join(f'<component objectid="{k}"/>' for k in range(1, len(parts) + 1))
    resources += f'<object id="9" type="model"><components>{group}</components></object>'
    config = {ORCA: orca_config(("plate", "normal_part"), ("letter", "normal_part"), ("hole", "negative_part"))}
    env = read("tag.3mf", package(resources, '<item objectid="9"/>', config if len(parts) == 3 else None))
    volume_ = {"flush": 3600, "sunk": 3621.6, "same colour": 3600, "with a hole beside it": 3300}[letter]
    assert env["data"]["volume_mm3"] == pytest.approx(volume_)
    assert env["data"]["bodies"] == (3 if letter in ("flush", "with a hole beside it") else 1)
    (msg,) = faulty(env)
    assert [w["code"] for w in env["warn"]] == ["W_BODIES_FAULTY"]
    kept = "2 bodies of another colour lie in the material of others, kept and cut out of the body around: 16 mm3 at"
    assert (kept in msg) is (env["data"]["bodies"] == 3)
    assert call("check.solid", model="part").verdict == "pass"

    def on_top(model: MeshModel, z: float) -> dict[str, float]:
        area = dict.fromkeys(names, 0.0)
        for label in model.label_groups():
            face, of = model.face_props(label), model.names.material(label)
            if face.normal is not None and face.normal[2] > 0.99 and abs(face.centroid_mm[2] - z) < 1e-3:
                area[model.materials[of].name] += face.area_mm2
        return area

    model = Workspace.find().load("part")
    wanted = {"flush": (1164, 36), "sunk": (1164, 0), "same colour": (1200, 0), "with a hole beside it": (1064, 36)}[
        letter
    ]
    assert tuple(on_top(model, 3).values()) == pytest.approx(wanted)
    if letter == "flush":
        call("io.write", model="part", path="again.3mf")
        again = envelope("io.read", path="again.3mf", save_as="again")
        assert not faulty(again) and again["data"]["bodies"] == 3
        assert tuple(on_top(Workspace.find().load("again"), 3).values()) == pytest.approx(wanted)
        plate = next(m for m in model.decompose() if m.volume_mm3() > 100)  # its pocket is as white as the rest
        assert {plate.materials[plate.names.material(label)].name for label in plate.label_groups()} == {"white"}


def test_a_material_that_is_lost_is_named() -> None:
    """The same box in white and in red: one of them is left, and the reply says which material went with the other."""
    colours = '<base name="white" displaycolor="#FFFFFF"/><base name="red" displaycolor="#FF0000"/>'
    resources = f'<basematerials id="5">{colours}</basematerials>' + "".join(
        f'<object id="{k}" type="model" pid="5" pindex="{k - 1}">{mesh_xml(CLIP)}</object>' for k in (1, 2)
    )
    resources += '<object id="9" type="model"><components><component objectid="1"/><component objectid="2"/></components></object>'
    env = read("twice.3mf", package(resources, '<item objectid="9"/>'))
    assert env["data"]["volume_mm3"] == pytest.approx(6000)
    (lost,) = [w for w in env["warn"] if w["code"] == "W_ATTRIBUTES_LOST"]
    kept = {m.name for m in Workspace.find().load("part").materials} - {"red"}
    assert (
        "no face with the material red is left" in lost["msg"]
        or "no face with the material white is left" in lost["msg"]
    )
    assert kept


@pytest.mark.parametrize("second", ["overlaps", "is a negative part"])
@pytest.mark.parametrize("paint", ["squares", "smooth"])
def test_a_picture_on_a_flat_face_survives(paint: str, second: str) -> None:
    """The top of a 30 x 30 x 10 mm plate is a board of 6 x 6 squares, red and green in turns: one colour per triangle, or
    one per corner, which fades from corner to corner as on a scan. A box covers 4 x 4 mm at the end of it, or is cut out
    there. Everything else of the picture stays: 434 mm2 of red and 450 of green, or the colours of the 48 corners that are
    left. The kernel likes to make two triangles of a flat face."""
    g = np.arange(7) * 5.0
    corners = [(x, y, 10.0) for y in g for x in g] + [(x, y, 0.0) for x, y in ((0, 0), (30, 0), (30, 30), (0, 30))]
    tris = [t for j in range(6) for k in range(7 * j, 7 * j + 6) for t in ((k, k + 1, k + 8), (k, k + 8, k + 7))]
    colours = [[(n // 2 % 6 + n // 12) % 2] * 3 for n in range(72)]  # two triangles a square, six squares a row
    if paint == "smooth":
        colours = [[(k // 7 + k % 7) % 2 for k in t] for t in tris]
    for n, rim in enumerate((range(7), range(6, 49, 7), range(48, 41, -1), range(42, -1, -7))):
        low, high = 49 + n, 49 + (n + 1) % 4
        tris += [(b, a, low) for a, b in itertools.pairwise(rim)] + [(rim[-1], low, high)]
    tris += [(49, 51, 50), (49, 52, 51)]
    colours += [[2, 2, 2]] * (len(tris) - 72)
    assert volume((np.array(corners), np.array(tris))) == pytest.approx(9000)
    rows = "".join(
        f'<triangle v1="{a}" v2="{b}" v3="{c}" pid="7" p1="{p}" p2="{q}" p3="{r}"/>'
        for (a, b, c), (p, q, r) in zip(tris, colours)
    )
    points = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in corners)
    palette = "".join(f'<m:color color="#{c}"/>' for c in ("FF0000", "00FF00", "808080"))
    resources = (
        f'<m:colorgroup xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02" id="7">{palette}'
        f'</m:colorgroup><object id="1" type="model"><mesh><vertices>{points}</vertices><triangles>{rows}</triangles>'
        f'</mesh></object><object id="2" type="model">{mesh_xml(box((26, 26, 5), (34, 34, 13)))}</object>'
        '<object id="9" type="model"><components><component objectid="1"/><component objectid="2"/></components></object>'
    )
    role = "negative_part" if second != "overlaps" else "normal_part"
    config = {ORCA: orca_config(("plate", "normal_part"), ("box", role))}
    saved("board.3mf", package(resources, '<item objectid="9"/>', config))
    model = call("io.read", path="board.3mf").models["out"]
    assert model.volume_mm3() == pytest.approx(9000 + 512 - 80 if second == "overlaps" else 9000 - 80)
    verts, t, _ = model.prop_arrays()
    corner = verts[np.asarray(t).astype(int)]
    top = corner[np.isclose(corner[:, :, 2], 10).all(axis=1)]
    if paint == "smooth":
        seen = {(round(x / 5), round(y / 5), round(r)) for x, y, _, r, *_ in top.reshape(-1, 7) if x % 5 == y % 5 == 0}
        assert seen == {(i, j, 1 - (i + j) % 2) for i in range(7) for j in range(7)} - {(6, 6, 1)}
        return
    area = np.linalg.norm(np.cross(top[:, 1, :3] - top[:, 0, :3], top[:, 2, :3] - top[:, 0, :3]), axis=1) / 2
    shade = top[:, :, 3:6].mean(axis=1)
    assert [area[np.isclose(shade, c).all(axis=1)].sum() for c in ((1, 0, 0), (0, 1, 0))] == pytest.approx([434, 450])


def test_textures_and_materials_of_a_scene_survive_the_union() -> None:
    """Two boxes that overlap, of oak and steel, with a texture that is linear in x, y and z, through a GLB file: the solid of
    6000 + 5 x 16 x 26 = 8080 mm3 has 836 mm2 of steel (its end and 5 mm of its sides) and 1784 of oak (2200 less the hole
    that the end of the steel box leaves in it), and each corner still has the texture of its place."""
    left = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="left", roles_by_normal=True)
    right = manifold3d.Manifold.cube((10, 16, 26)).translate((5, 2, 2))
    right = MeshModel.from_manifold(right, feature="right", roles_by_normal=True)
    a, b = left.to_surface(), right.to_surface()
    names = a.names.copy().merge(b.names.offset(100))
    for label in list(names):
        names.set_material([label], int(label >= 100))
    tris = np.vstack([np.asarray(a.tris), np.asarray(b.tris) + len(a.verts)])
    at = np.vstack([a.verts, b.verts])[tris.reshape(-1)]
    scene = SurfaceModel(
        verts=np.vstack([a.verts, b.verts]),
        tris=tris,
        labels=np.concatenate([a.labels, np.asarray(b.labels) + 100]),
        names=names,
        attrs={"uv": at[:, :2] / 100 + at[:, 2:] / 1000},
        materials=(
            Material("oak", base_color=(0.6, 0.4, 0.2, 1.0)),
            Material("steel", base_color=(0.5, 0.5, 0.6, 1.0)),
        ),
    )
    call("io.write", model=scene, path="scene.glb", sidecar=False)
    model = call("io.read", path="scene.glb").models["out"]
    assert model.volume_mm3() == pytest.approx(8080, rel=1e-6)
    area = {"oak": 0.0, "steel": 0.0}
    for label in model.label_groups():
        area[model.materials[model.names.material(label)].name] += model.face_props(label).area_mm2
    assert area == pytest.approx({"oak": 1784.0, "steel": 836.0}, rel=1e-5)
    verts, tris, _ = model.prop_arrays()
    corners = verts[np.asarray(tris).astype(int).reshape(-1)]
    assert corners[:, 3:5] == pytest.approx(corners[:, :2] / 100 + corners[:, 2:3] / 1000, abs=1e-6)
    assert all("tris" not in node for node in model.meta["nodes"])


@pytest.mark.parametrize("fmt", ["stl", "3mf"])
def test_names_and_tags_go_with_their_faces(fmt: str) -> None:
    """A file with a record of names, written when overlapping bodies were still kept: the tag on a face that is left stays
    on it, the one on the end inside the other box is lost, and a warning says so."""
    left = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="left", roles_by_normal=True)
    right = manifold3d.Manifold.cube((10, 16, 26)).translate((5, 2, 2))
    right = MeshModel.from_manifold(right, feature="right", roles_by_normal=True)
    a, b = left.to_surface(), right.to_surface()
    old = SurfaceModel(
        verts=np.vstack([a.verts, b.verts]),
        tris=np.vstack([np.asarray(a.tris), np.asarray(b.tris) + len(a.verts)]),
        labels=np.concatenate([a.labels, np.asarray(b.labels) + 100]),
        names=a.names.copy().merge(b.names.offset(100)),
        tags={"seat": "right.side[+x]", "hidden": "right.side[-x]", "foot": "left.bottom"},
    ).to_mesh(as_stored=True)
    call("io.write", model=old, path=f"old.{fmt}")
    env = read(f"old.{fmt}", (Path(Workspace.find().root) / f"old.{fmt}").read_bytes())
    assert env["data"]["volume_mm3"] == pytest.approx(6000 + 5 * 16 * 26) and len(faulty(env)) == 1
    model = call("io.read", path=f"old.{fmt}", units="mm" if fmt == "stl" else None).models["out"]
    assert set(model.tags) == {"seat", "foot"}
    assert [w["msg"] for w in env["warn"] if w["code"] == "W_TAG_LOST" and "hidden" in w["msg"]]
    seat = tagged(model, "seat")
    assert seat.area_mm2 == pytest.approx(16 * 26) and seat.centroid_mm == pytest.approx([15, 10, 15])
    assert set(old.names.names()) - set(model.names.names()) == {"right.side[-x]"}


# --- copies of an object -----------------------------------------------------------------------------------------------


def item(oid: int, m: np.ndarray, at: tuple[float, ...], digits: int = 17) -> str:
    """A build item that puts p at M p + at; the file holds the matrix for row vectors."""
    numbers = " ".join(f"{c:.{digits}g}" for row in [*np.asarray(m, float).T, at] for c in row)
    return f'<item objectid="{oid}" transform="{numbers}"/>'


def body_volumes(part: Part) -> list[float]:
    """The signed volume of each body of a triangle set, bodies told apart by their corners."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    verts, tris = part
    _, same = np.unique(np.round(verts, 3), axis=0, return_inverse=True)
    t = same.reshape(-1)[tris]
    ones = np.ones(2 * len(t))
    graph = coo_matrix((ones, (np.r_[t[:, 0], t[:, 1]], np.r_[t[:, 1], t[:, 2]])), shape=(len(verts),) * 2)
    of = connected_components(graph, directed=False)[1][t[:, 0]]
    return sorted(round(volume((verts, tris[of == k])), 1) for k in np.unique(of))


def stored_triangles(name: str) -> Part:
    """What a file holds, as it is."""
    units = "mm" if name.rsplit(".", 1)[-1] in ("stl", "obj", "ply", "off") else None
    surface = call("io.read", path=name, units=units, as_kind="surface").models["out"]
    return np.asarray(surface.verts), np.asarray(surface.tris).astype(int)


CLIP = box((1, 2, 3), (11, 22, 33))  # 6000, its middle at (6, 12, 18)
COPIES = {
    "clip": (np.eye(3), (0, 0, 0)),
    "clip_2": (turned((0, 0, 1), 30), (60, 0, 0)),
    "clip_125pct": (1.25 * turned((1, 2, 3), 40), (120, 0, 0)),
    "clip_125pct_2": (1.25 * turned((3, 0, 1), 100), (180, 0, 0)),
    "clip_100x100x300pct": (turned((0, 1, 1), 20) @ np.diag([1, 1, 3]), (0, 80, 0)),
    "clip_mirrored_50pct": (turned((0, 0, 1), 10) @ np.diag([0.5, -0.5, 0.5]), (0, -80, 0)),
}


@pytest.mark.parametrize("unit", ["millimeter", "inch"])
def test_scaled_and_mirrored_copies_on_a_plate(unit: str) -> None:
    """Six copies of a box of 6000: two only turned, two at 125 %, one stretched in z, one mirrored at 50 %, with matrices of
    6 digits as slicers write them. 6000 x (2 + 2 x 1.25^3 + 3 + 0.5^3) = 54187.5, in the reply, in measure.mass (with the
    centre of all of it) and as one mesh. Each name tells the scale, the original keeps its own; copies of one shape share
    their mesh; every placement is a pure turn that puts each corner where the item's matrix does."""
    mm = {"millimeter": 1.0, "inch": 25.4}[unit]
    build = "".join(item(1, m, at, digits=6) for m, at in COPIES.values())
    data = package(f'<object id="1" name="Clip" type="model">{mesh_xml(CLIP)}</object>', build, unit=unit)
    env = read("plate.3mf", data)
    assert env["data"]["kind"] == "asm" and "warn" not in env
    assert env["data"]["volume_mm3"] == pytest.approx(54187.5 * mm**3, rel=1e-4)
    scales = np.array([abs(np.linalg.det(m)) for m, _ in COPIES.values()])
    middle = np.array([m @ [6, 12, 18] + at for m, at in COPIES.values()])
    mass = call("measure.mass", model="part", density_g_cm3=1.0).data
    assert mass["volume_mm3"] == pytest.approx(54187.5 * mm**3, rel=1e-4)
    assert mass["com_mm"] == pytest.approx(mm * scales @ middle / scales.sum(), abs=0.01 * mm)
    assert read("plate.3mf", data, as_kind="mesh")["data"]["volume_mm3"] == pytest.approx(54187.5 * mm**3, rel=1e-4)
    asm = call("io.read", path="plate.3mf").models["out"]
    assert list(asm.parts) == list(COPIES)
    hashes = {name: ref.hash for name, ref in asm.parts.items()}
    assert len(set(hashes.values())) == 4
    assert hashes["clip"] == hashes["clip_2"] and hashes["clip_125pct"] == hashes["clip_125pct_2"]
    for name, (m, at) in COPIES.items():
        place, model = asm.placements[name], asm.part_model(name)
        assert np.allclose(place[:3, :3].T @ place[:3, :3], np.eye(3), atol=1e-4) and np.linalg.det(place[:3, :3]) > 0
        assert model.volume_mm3() == pytest.approx(6000 * abs(np.linalg.det(m)) * mm**3, rel=1e-4)
        corners = np.asarray(model.arrays()[0])[:, :3] @ place[:3, :3].T + place[:3, 3]
        wanted = (CLIP[0] @ m.T + at) * mm
        assert np.linalg.norm(corners[:, None] - wanted[None], axis=2).min(axis=0).max() < 1e-2 * mm


def test_scaled_copies_keep_names_tags_and_requirements() -> None:
    """A part with a tag and a requirement, written by io.write, then a second copy of it added to the plate at 200 % and
    a third one mirrored in x: every copy has the names, the tag and the requirement, on the face that had them."""
    part = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="clip", roles_by_normal=True)
    thick = Intent("wall", "min_wall", ("clip.side[+x]",), {"min_mm": 1.2})
    call("io.write", model=part.evolve(tags={"seat": "clip.side[+x]"}, intents=(thick,)), path="one.3mf")
    path = Path(Workspace.find().root) / "one.3mf"
    with zipfile.ZipFile(path) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    text = files["3D/3dmodel.model"].decode()
    oid = int(text.split('<item objectid="')[1].split('"')[0])
    more = item(oid, 2 * np.eye(3), (50, 0, 0)) + item(oid, np.diag([-1.0, 1, 1]), (-50, 0, 0))
    files["3D/3dmodel.model"] = text.replace("</build>", more + "</build>").encode()
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    env = envelope("io.read", path="one.3mf")
    assert env["ok"] and "warn" not in env, env
    asm = call("io.read", path="one.3mf").models["out"]
    one, double, mirrored = asm.parts
    assert double == f"{one}_200pct" and mirrored == f"{one}_mirrored"
    for name, x, area in ((one, 10, 600), (double, 70, 2400), (mirrored, -60, 600)):
        model = asm.part_model(name)
        assert set(model.names.names()) == set(part.names.names()) and set(model.tags) == {"seat"}
        assert [i.id for i in model.intents] == ["wall"]
        place = asm.placements[name]
        for face in (tagged(model, "seat"), tagged(model, model.intents[0].targets[0])):
            assert face.area_mm2 == pytest.approx(area)
            assert (place[:3, :3] @ face.centroid_mm + place[:3, 3])[0] == pytest.approx(x)


def test_a_copy_squeezed_flat_is_refused() -> None:
    data = package(
        f'<object id="1" type="model">{mesh_xml(CLIP)}</object>',
        '<item objectid="1"/>' + item(1, np.diag([1.0, 1.0, 0.0]), (50, 0, 0)),
    )
    env = envelope("io.read", path=saved("flat.3mf", data))
    assert env["ok"] is False and env["error"]["code"] == "E_MODEL_LOAD" and "flat" in env["error"]["msg"]


def test_a_mirrored_copy_faces_outwards_in_every_file_format() -> None:
    """A part of two bodies, 6000 and 1000, and its mirror image on a plate, the mirrored one first or last, written to six
    formats: every body in the file has a positive volume, and the file reads back as 14000 without a warning."""
    pair = joined(PLATE, SMALL)
    mirror = item(1, np.diag([-1.0, 1, 1]), (-30, 0, 0))
    for k, build in enumerate((f'<item objectid="1"/>{mirror}', f'{mirror}<item objectid="1"/>')):
        env = read(f"pair{k}.3mf", package(f'<object id="1" type="model">{mesh_xml(pair)}</object>', build))
        assert env["data"]["volume_mm3"] == pytest.approx(14000) and "warn" not in env
        for fmt in FORMATS:
            out = envelope("io.write", model="part", path=f"out{k}.{fmt}")
            assert out["ok"], out.get("error")
            assert body_volumes(stored_triangles(f"out{k}.{fmt}")) == pytest.approx([1000, 1000, 6000, 6000], rel=1e-4)
            back = envelope(
                "io.read", path=f"out{k}.{fmt}", units="mm" if fmt in ("stl", "obj", "ply", "off") else None
            )
            assert back["data"]["volume_mm3"] == pytest.approx(14000, rel=1e-5) and not faulty(back)


def test_a_stored_assembly_with_a_mirror_in_its_placement_is_written_right() -> None:
    """Earlier versions kept the mirror in the placement. Such an assembly still gives files whose bodies face outwards."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    part = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="clip")
    mirror = np.diag([-1.0, 1.0, 1.0, 1.0])
    asm = AsmModel(
        parts={k: PartRef(hash=part.version_hash(), source=k) for k in ("one", "other")},
        placements={"one": np.eye(4), "other": mirror},
    )
    asm.with_parts({"one": part, "other": part})
    for fmt in ("stl", "obj", "ply", "off", "glb"):
        call("io.write", model=asm, path=f"stored.{fmt}")
        verts, tris = stored_triangles(f"stored.{fmt}")
        assert volume((verts, tris)) == pytest.approx(12000, rel=1e-5) and verts[:, 0].min() == pytest.approx(-10)


@pytest.mark.brep
@pytest.mark.parametrize("as_kind", ["auto", "brep", "mesh"])
def test_scaled_and_mirrored_components_of_a_step_file(as_kind: str) -> None:
    """A STEP assembly of a box of 6000, one at 200 % and one mirrored: 6000 + 48000 + 6000. The transformation operator of
    such a component is no placement either."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt, gp_Trsf
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_StepModelType
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("test"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    top, clip = (
        shapes.NewShape(),
        shapes.AddShape(BRepPrimAPI_MakeBox(gp_Pnt(1, 2, 3), 10.0, 20.0, 30.0).Shape(), False),
    )
    turn = turned((1, 2, 3), 40)
    matrices = {
        "clip": (np.eye(3), (0, 0, 0)),
        "big_200pct": (2 * turn, (60, 0, 0)),
        "other_mirrored": (turn @ np.diag([1.0, -1.0, 1.0]), (-60, 0, 0)),
    }
    for name, (m, at) in matrices.items():
        trsf = gp_Trsf()
        trsf.SetValues(*(float(x) for row in np.column_stack([m, at]) for x in row))
        label = shapes.AddComponent(top, clip, TopLoc_Location(trsf))
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(name.split("_")[0]))
    shapes.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.Transfer(doc, STEPControl_StepModelType.STEPControl_AsIs)
    saved("copies.step", b"")
    writer.Write(str(Path(Workspace.find().root) / "copies.step"))
    env = envelope("io.read", path="copies.step", as_kind=as_kind, save_as="part")
    assert env["ok"], env.get("error")
    assert env["data"]["kind"] == {"auto": "asm"}.get(as_kind, as_kind) and "warn" not in env
    assert env["data"]["volume_mm3"] == pytest.approx(60000, rel=1e-6)
    mass = call("measure.mass", model="part", density_g_cm3=1.0).data
    middle = np.array([m @ [6, 12, 18] + at for m, at in matrices.values()])
    assert mass["volume_mm3"] == pytest.approx(60000, rel=1e-6)
    assert mass["com_mm"] == pytest.approx([1, 8, 1] @ middle / 10, abs=1e-6)
    if as_kind == "auto":
        asm = call("io.read", path="copies.step").models["out"]
        assert list(asm.parts) == list(matrices)
        for name, (m, at) in matrices.items():
            model, place = asm.part_model(name), asm.placements[name]
            assert np.allclose(place[:3, :3].T @ place[:3, :3], np.eye(3)) and np.linalg.det(place[:3, :3]) > 0
            check = call("check.solid", model=model)
            assert check.verdict == "pass" and check.data["valid"] is True
            faces = [np.asarray(model.face_props(i).centroid_mm) for i in range(6)]
            first = [np.asarray(asm.part_model("clip").face_props(i).centroid_mm) for i in range(6)]
            for name_of, here, there in zip(model.names.names(), faces, first):  # each name still on the same face
                assert np.allclose(place[:3, :3] @ here + place[:3, 3], m @ there + at), name_of


@pytest.mark.parametrize("kind", ["3mf", "step"])
def test_parts_that_overlap_make_one_solid(kind: str) -> None:
    """Two parts of 6000 mm3, half of each in the other. As an assembly they stay two parts; read as_kind=mesh they are one
    valid solid of 9000, with a warning; as a surface they stay as they are, with the same warning."""
    if kind == "3mf":
        build = item(1, np.eye(3), (0, 0, 0)) + item(1, np.eye(3), (5, 0, 0))
        name = saved(
            "plate.3mf",
            package(f'<object id="1" type="model">{mesh_xml(box((0, 0, 0), (10, 20, 30)))}</object>', build),
        )
    else:
        name = "plate.step"
        part = call("part.primitive", shape="box", size_mm=[10, 20, 30]).models["out"]
        moved = call("model.transform", model=part, translate_mm=[5, 0, 0]).models["out"]
        asm = call("asm.create", parts={"a": part, "b": moved}).models["out"]
        call("io.write", model=asm, path=name)
    asm = envelope("io.read", path=name)
    assert asm["data"]["kind"] == "asm" and asm["data"]["bodies"] == 2 and not faulty(asm)
    solid = envelope("io.read", path=name, as_kind="mesh", save_as="solid")
    assert solid["data"]["volume_mm3"] == pytest.approx(9000) and solid["data"]["bodies"] == 1
    assert "2 bodies overlap, united: 6000 + 6000 mm3" in faulty(solid)[0]
    assert call("check.solid", model="solid").verdict == "pass"
    surface = envelope("io.read", path=name, as_kind="surface", save_as="skin")
    assert surface["data"]["watertight"] is False and "2 bodies overlap: 6000 + 6000 mm3" in faulty(surface)[0]
    assert volume(
        tuple(np.asarray(x) for x in (Workspace.find().load("skin").verts, Workspace.find().load("skin").tris))
    ) == (pytest.approx(12000))


@pytest.mark.parametrize("fmt", ["stl", "obj", "ply", "off", "glb"])
def test_writing_keeps_a_body_for_each_part(fmt: str) -> None:
    """Parts of an assembly may overlap, as a screw and its thread do. The file has both as they are, 6000 mm3 each, and the
    writer has nothing to say about it; only reading the file as a solid unites them."""
    build = item(1, np.eye(3), (0, 0, 0)) + item(1, np.eye(3), (5, 1, 0))
    read("pair.3mf", package(f'<object id="1" type="model">{mesh_xml(box((0, 0, 0), (10, 20, 30)))}</object>', build))
    env = envelope("io.write", model="part", path=f"pair.{fmt}")
    assert env["ok"] and not faulty(env)
    assert body_volumes(stored_triangles(f"pair.{fmt}")) == pytest.approx([6000, 6000], rel=1e-4)
    back = envelope("io.read", path=f"pair.{fmt}", units=None if fmt == "glb" else "mm")
    assert back["data"]["volume_mm3"] == pytest.approx(12000 - 5 * 19 * 30, rel=1e-5) and len(faulty(back)) == 1


# --- helper bodies of a slicer project ---------------------------------------------------------------------------------

HOLDER = box((100, 100, 0), (130, 130, 20))  # 18000
ZONE = box((110, 110, 5), (120, 120, 40))  # 3500, of which 1500 in the holder
ROLES = {  # role: subtype in OrcaSlicer, volume_type in PrusaSlicer, what becomes of it, volume of the part
    "modifier": ("modifier_part", "ParameterModifier", "left out", 18000),
    "negative part": ("negative_part", "NegativeVolume", "cut out", 16500),
    "support blocker": ("support_blocker", "SupportBlocker", "left out", 18000),
    "support enforcer": ("support_enforcer", "SupportEnforcer", "left out", 18000),
}
ORCA, PRUSA = "Metadata/model_settings.config", "Metadata/Slic3r_PE_model.config"


def orca_config(*parts: tuple[str, str], oid: int = 9) -> str:
    """model_settings.config: (name, subtype) of the objects 1, 2, ... that the object `oid` is made of."""
    rows = "".join(
        f'<part id="{k}" subtype="{subtype}"><metadata key="name" value="{name}"/></part>'
        for k, (name, subtype) in enumerate(parts, 1)
    )
    return f'<config><object id="{oid}"><metadata key="name" value="holder"/>{rows}</object></config>'


def prusa_config(*parts: tuple[str, str, int, int], oid: int = 9) -> str:
    """Slic3r_PE_model.config: (name, volume_type, first and last triangle)."""
    rows = "".join(
        f'<volume firstid="{first}" lastid="{last}"><metadata type="volume" key="name" value="{name}"/>'
        f'<metadata type="volume" key="volume_type" value="{kind}"/></volume>'
        for name, kind, first, last in parts
    )
    return (
        f'<config><object id="{oid}" instances_count="1"><metadata type="object" key="name" value="holder"/>'
        f"{rows}</object></config>"
    )


def grouped(*parts: Part, kinds: tuple[str, ...] = (), build: str = '<item objectid="9"/>', **files: str) -> bytes:
    """Objects 1, 2, ... put together by the object 9."""
    kinds = kinds or ("model",) * len(parts)
    resources = "".join(
        f'<object id="{k}" type="{kind}">{mesh_xml(part)}</object>'
        for k, (part, kind) in enumerate(zip(parts, kinds), 1)
    )
    components = "".join(f'<component objectid="{k}"/>' for k in range(1, len(parts) + 1))
    resources += f'<object id="9" type="model"><components>{components}</components></object>'
    return package(resources, build, {{"orca": ORCA, "prusa": PRUSA}[k]: text for k, text in files.items()})


def in_one_mesh(*parts: Part, build: str = '<item objectid="9"/>', **files: str) -> bytes:
    """All bodies in the mesh of the object 9."""
    resources = f'<object id="9" type="model">{mesh_xml(joined(*parts))}</object>'
    return package(resources, build, {{"orca": ORCA, "prusa": PRUSA}[k]: text for k, text in files.items()})


@pytest.mark.parametrize("way", ["OrcaSlicer", "Bambu Studio", "PrusaSlicer"])
@pytest.mark.parametrize("role", ROLES)
def test_helper_bodies_of_a_project_are_no_material(role: str, way: str) -> None:
    """A holder of 18000 mm3 with a helper block that sticks out of it: a modifier, blocker or enforcer is left out, a
    negative part is cut out (16500). The reply names it with its role, io.info tells the same, the saved part weighs right
    and stands no higher than the holder, and a file written from it holds the holder alone."""
    subtype, kind, done, right = ROLES[role]
    if way == "PrusaSlicer":
        data = in_one_mesh(HOLDER, ZONE, prusa=prusa_config(("body", "ModelPart", 0, 11), ("zone", kind, 12, 23)))
    else:
        kinds = ("model", "other") if way == "Bambu Studio" else ("model", "model")
        data = grouped(HOLDER, ZONE, kinds=kinds, orca=orca_config(("body", "normal_part"), ("zone", subtype)))
    env = read("project.3mf", data)
    assert env["data"]["kind"] == "mesh" and "warn" not in env
    assert env["data"]["volume_mm3"] == pytest.approx(right) and env["data"]["bbox_max_mm"][2] == pytest.approx(20)
    assert env["data"]["helpers"] == {"cols": ["body", "role", "of", "done"], "rows": [["zone", role, "holder", done]]}
    assert f"zone ({role}) {done}" in env["summary"]
    info = envelope("io.info", path="project.3mf")
    assert info["data"]["helpers"] == env["data"]["helpers"] and f"zone ({role}) {done}" in info["summary"]
    assert call("measure.mass", model="part", density_g_cm3=1.0).data["mass_g"] == pytest.approx(right / 1000)
    assert call("check.solid", model="part").verdict == "pass"
    call("io.write", model="part", path="project.stl")
    assert volume(stored_triangles("project.stl")) == pytest.approx(right)


@pytest.mark.parametrize("way", ["OrcaSlicer", "PrusaSlicer"])
@pytest.mark.parametrize("holder", ["closed", "open"])
@pytest.mark.parametrize("as_kind", ["auto", "surface", "pointcloud"])
def test_nothing_is_left_of_a_helper_body(as_kind: str, holder: str, way: str) -> None:
    """A holder of 30 x 30 x 20 mm and a modifier that reaches 40 mm up: whatever the file is read as, the box and the points
    are those of the holder, also when a side of it is missing."""
    part = HOLDER if holder == "closed" else (HOLDER[0], HOLDER[1][2:])
    if way == "PrusaSlicer":
        ends = len(part[1])
        config = prusa_config(("body", "ModelPart", 0, ends - 1), ("zone", "ParameterModifier", ends, ends + 11))
        data = in_one_mesh(part, ZONE, prusa=config)
    else:
        data = grouped(part, ZONE, orca=orca_config(("body", "normal_part"), ("zone", "modifier_part")))
    env = read("project.3mf", data, as_kind=as_kind)
    assert env["data"]["bbox_min_mm"] == pytest.approx([100, 100, 0])
    assert env["data"]["bbox_max_mm"] == pytest.approx([130, 130, 20])
    assert "size 30 x 30 x 20" in env["summary"] and "zone (modifier) left out" in env["summary"]
    model = Workspace.find().load("part")
    points = model.points if as_kind == "pointcloud" else model.arrays()[0] if model.kind == "mesh" else model.verts
    assert len(points) == 8
    look = call("measure.summary", model="part").data
    assert look["size_mm"] == pytest.approx([30, 30, 20])


@pytest.mark.parametrize("unit", ["millimeter", "inch"])
def test_a_negative_part_in_a_file_in_inches(unit: str) -> None:
    """A holder of 30 x 30 x 20 less a hole of 10 x 10 x 15, in either unit: 16500 of it, 16387.064 mm3 each in inches."""
    config = orca_config(("body", "normal_part"), ("zone", "negative_part"))
    resources = "".join(
        f'<object id="{k}" type="model">{mesh_xml(p)}</object>' for k, p in enumerate((HOLDER, ZONE), 1)
    )
    resources += '<object id="9" type="model"><components><component objectid="1"/><component objectid="2"/></components></object>'
    env = read("hole.3mf", package(resources, '<item objectid="9"/>', {ORCA: config}, unit=unit))
    mm = {"millimeter": 1.0, "inch": 25.4}[unit]
    assert env["data"]["volume_mm3"] == pytest.approx(16500 * mm**3)
    assert env["data"]["bbox_max_mm"] == pytest.approx([130 * mm, 130 * mm, 20 * mm])


def test_an_object_that_shares_the_meshes_of_another_one() -> None:
    """A copy of an object names the meshes of the first one, 1 and 2, but its parts have ids of their own in the config file.
    Its zone is a modifier there, and a normal part in the first object: 20000 + 18000."""
    resources = "".join(
        f'<object id="{k}" type="model">{mesh_xml(p)}</object>' for k, p in enumerate((HOLDER, ZONE), 1)
    )
    group = '<components><component objectid="1"/><component objectid="2"/></components>'
    resources += "".join(f'<object id="{k}" type="model">{group}</object>' for k in (9, 10))
    first = orca_config(("body", "normal_part"), ("grip", "normal_part"))
    copy = orca_config(("body", "normal_part"), ("zone", "modifier_part"), oid=10)
    copy = copy.replace('part id="1"', 'part id="5"').replace('part id="2"', 'part id="6"')
    config = first.replace("</config>", "") + copy.replace("<config>", "")
    build = '<item objectid="9"/>' + item(10, np.eye(3), (200, 0, 0))
    env = read("copy.3mf", package(resources, build, {ORCA: config}))
    assert env["data"]["volume_mm3"] == pytest.approx(20000 + 18000)
    assert [row[:2] for row in env["data"]["helpers"]["rows"]] == [["zone", "modifier"]]


@pytest.mark.parametrize("kind", ["other", "support", "solidsupport"])
def test_objects_that_are_not_printed_are_left_out(kind: str) -> None:
    """The type of an object says it without a config file, inside a group and as an item of its own."""
    role = "helper" if kind == "other" else "support"
    env = read("typed.3mf", grouped(HOLDER, ZONE, kinds=("model", kind)))
    assert env["data"]["volume_mm3"] == pytest.approx(18000) and "warn" not in env
    assert env["data"]["helpers"]["rows"] == [["object 2", role, "object 9", "left out"]]
    resources = f'<object id="1" type="model">{mesh_xml(HOLDER)}</object>'
    resources += f'<object id="2" name="tower" type="{kind}">{mesh_xml(ZONE)}</object>'
    env = read("alone.3mf", package(resources, '<item objectid="1"/><item objectid="2"/>'))
    assert env["data"]["kind"] == "mesh" and env["data"]["volume_mm3"] == pytest.approx(18000)
    assert env["data"]["helpers"]["rows"] == [["tower", role, "the plate", "left out"]]


def test_a_second_printed_part_is_material() -> None:
    """The same block as a normal part belongs to the holder: 18000 + 3500 - 1500 = 20000."""
    data = grouped(HOLDER, ZONE, orca=orca_config(("body", "normal_part"), ("grip", "normal_part")))
    env = read("parts.3mf", data)
    assert env["data"]["volume_mm3"] == pytest.approx(20000) and env["data"]["bbox_max_mm"][2] == pytest.approx(40)
    assert "helpers" not in env["data"] and "2 bodies overlap, united" in faulty(env)[0]


def test_helpers_of_copies_and_of_several_objects() -> None:
    """A plate with the holder and its negative part twice, the second time at 200 %, and a plain box: 16500 + 8 x 16500 +
    6000 = 154500 mm3 in three parts. The negative part cuts only its own object, though it reaches into the box, and is
    named once; as one mesh the same volume comes out."""
    config = orca_config(("body", "normal_part"), ("hole", "negative_part"))
    resources = "".join(
        f'<object id="{k}" type="model">{mesh_xml(part)}</object>'
        for k, part in ((1, HOLDER), (2, ZONE), (3, box((112, 112, 22), (122, 132, 52))))
    )
    resources += '<object id="9" type="model"><components><component objectid="1"/><component objectid="2"/></components></object>'
    build = '<item objectid="9"/>' + item(9, 2 * np.eye(3), (200, 0, 0)) + '<item objectid="3"/>'
    data = package(resources, build, {ORCA: config})
    env = read("plate.3mf", data)
    assert env["data"]["kind"] == "asm" and env["data"]["bodies"] == 3 and "warn" not in env
    assert env["data"]["volume_mm3"] == pytest.approx(154500)
    assert env["data"]["helpers"]["rows"] == [["hole", "negative part", "holder", "cut out"]]
    env = read("plate.3mf", data, as_kind="mesh")
    assert env["data"]["volume_mm3"] == pytest.approx(154500)
    assert env["data"]["helpers"]["rows"] == [["hole", "negative part", "holder", "cut out"]]


@pytest.mark.parametrize("way", ["OrcaSlicer", "PrusaSlicer"])
def test_an_object_with_helpers_of_every_kind(way: str) -> None:
    """A holder of 18000 mm3 with a modifier, two negative parts (a hole of 10 x 10 x 20 and a groove of 30 x 2 x 1 that does
    not meet it) and a blocker between them: 18000 - 2000 - 60 = 15940, each helper once, in the order of the file."""
    hole, groove = box((110, 110, -5), (120, 120, 25)), box((90, 102, 19), (140, 104, 30))
    bodies = [("body", "normal_part", "ModelPart", HOLDER), ("strong", "modifier_part", "ParameterModifier", ZONE)]
    bodies += [("hole", "negative_part", "NegativeVolume", hole), ("free", "support_blocker", "SupportBlocker", ZONE)]
    bodies += [("groove", "negative_part", "NegativeVolume", groove)]
    parts = [part for *_, part in bodies]
    if way == "OrcaSlicer":
        data = grouped(*parts, orca=orca_config(*((name, subtype) for name, subtype, _, _ in bodies)))
    else:
        ranges = [(name, kind, 12 * k, 12 * k + 11) for k, (name, _, kind, _) in enumerate(bodies)]
        data = in_one_mesh(*parts, prusa=prusa_config(*ranges))
    env = read("all.3mf", data)
    assert env["data"]["volume_mm3"] == pytest.approx(15940) and "warn" not in env
    assert env["data"]["helpers"]["rows"] == [
        ["strong", "modifier", "holder", "left out"],
        ["hole", "negative part", "holder", "cut out"],
        ["free", "support blocker", "holder", "left out"],
        ["groove", "negative part", "holder", "cut out"],
    ]
    assert env["summary"].endswith("; 4 helper bodies left out or cut out (see helpers)")


def test_a_project_of_the_toolkit_reads_back() -> None:
    """What lib.slicers writes for OrcaSlicer and PrusaSlicer, with a modifier zone and a support blocker."""
    from cad_for_ai.lib.slicers.project3mf import Object3MF, Part3MF, write_orca_3mf, write_prusa_3mf

    parts = (
        Part3MF("body", *HOLDER),
        Part3MF("strong", *ZONE, subtype="modifier_part", settings={"wall_loops": "4"}),
        Part3MF("free", *box((95, 95, -1), (105, 105, 9)), subtype="support_blocker"),
    )
    root = Path(Workspace.find().root)
    root.mkdir(parents=True, exist_ok=True)
    write_orca_3mf(root / "orca.3mf", [Object3MF("holder", parts)], version="2.4.2")
    write_prusa_3mf(root / "prusa.3mf", [Object3MF("holder", parts)], version="2.9.0")
    for name in ("orca.3mf", "prusa.3mf"):
        env = envelope("io.read", path=name)
        assert env["data"]["volume_mm3"] == pytest.approx(18000) and "warn" not in env
        rows = [["strong", "modifier", "holder", "left out"], ["free", "support blocker", "holder", "left out"]]
        assert env["data"]["helpers"]["rows"] == rows
        assert "strong (modifier) left out, free (support blocker) left out" in env["summary"]


def test_a_negative_part_that_cannot_be_cut_is_named() -> None:
    """An open negative part has no inside: the holder stays whole, and the reply says that a hole is missing. One beside the
    holder takes nothing away and needs no warning; two bodies of the holder that overlap are named once."""
    config = orca_config(("body", "normal_part"), ("hole", "negative_part"))
    env = read("open.3mf", grouped(HOLDER, (ZONE[0], ZONE[1][2:]), orca=config))
    assert env["data"]["volume_mm3"] == pytest.approx(18000)
    assert env["data"]["helpers"]["rows"] == [["hole", "negative part", "holder", "not cut out"]]
    (msg,) = faulty(env)
    assert "negative part hole not cut out of holder" in msg and "material is there that is not printed" in msg
    several = orca_config(("body", "normal_part"), ("hole", "negative_part"), ("slot", "negative_part"))
    env = read(
        "gap.3mf", grouped((HOLDER[0], HOLDER[1][2:]), ZONE, ZONE, orca=several)
    )  # it is the holder that is open
    assert env["data"]["kind"] == "surface" and "negative parts hole, slot not cut out of holder" in faulty(env)[0]
    config = orca_config(("body", "normal_part"), ("grip", "normal_part"), ("hole", "negative_part"))
    env = read("beside.3mf", grouped(HOLDER, ZONE, box((0, 0, 0), (9, 9, 9)), orca=config))
    assert env["data"]["volume_mm3"] == pytest.approx(20000) and len(faulty(env)) == 1
    assert env["data"]["helpers"]["rows"] == [["hole", "negative part", "holder", "outside, nothing to cut"]]
    env = read("both.3mf", grouped(HOLDER, ZONE, box((100, 100, 0), (130, 115, 40)), orca=config))
    assert env["data"]["volume_mm3"] == pytest.approx(30 * 15 * 20 + 10 * 5 * 20) and len(faulty(env)) == 1
    assert env["data"]["helpers"]["rows"] == [["hole", "negative part", "holder", "cut out"]]


def test_a_project_with_faulty_bodies_never_passes_as_a_file() -> None:
    """Cutting a negative part out unites the bodies of its object, whatever the file is read as; still the file had two that
    overlap. One whose negative part cannot be cut is no picture of what is printed either. Without a fault it passes."""
    config = orca_config(("body", "normal_part"), ("grip", "normal_part"), ("hole", "negative_part"))
    hole = box((100, 100, 0), (130, 115, 40))
    name = saved("both.3mf", grouped(HOLDER, ZONE, hole, orca=config))
    env = envelope("check.solid", model=name)
    assert env["verdict"] == "fail" and env["data"]["valid"] is False
    assert "invalid: faulty bodies in the file" in env["summary"] and "2 bodies overlap" in faulty(env)[0]
    assert envelope("measure.summary", model=name)["data"]["valid"] is False
    config = orca_config(("body", "normal_part"), ("hole", "negative_part"))
    name = saved("open.3mf", grouped(HOLDER, (ZONE[0], ZONE[1][2:]), orca=config))
    env = envelope("check.solid", model=name)
    assert env["verdict"] == "fail" and "not cut out of holder" in faulty(env)[0]
    name = saved("fine.3mf", grouped(HOLDER, hole, orca=config))
    assert envelope("check.solid", model=name)["verdict"] == "pass"


def test_materials_survive_a_negative_part() -> None:
    """A holder of a red and a blue half with a hole in the middle: both materials keep their half of the top, 450 - 50."""
    halves = box((100, 100, 0), (115, 130, 20)), box((115, 100, 0), (130, 130, 20))
    colours = '<base name="red" displaycolor="#FF0000"/><base name="blue" displaycolor="#0000FF"/>'
    resources = f'<basematerials id="8">{colours}</basematerials>' + "".join(
        f'<object id="{k}" type="model">{mesh_xml(part, extra)}</object>'
        for k, part, extra in (
            (1, halves[0], ' pid="8" p1="0"'),
            (2, halves[1], ' pid="8" p1="1"'),
            (3, box((110, 110, -5), (120, 120, 40)), ""),
        )
    )
    group = "".join(f'<component objectid="{k}"/>' for k in (1, 2, 3))
    resources += f'<object id="9" type="model"><components>{group}</components></object>'
    config = orca_config(("left", "normal_part"), ("right", "normal_part"), ("hole", "negative_part"))
    saved("two.3mf", package(resources, '<item objectid="9"/>', {ORCA: config}))
    model = call("io.read", path="two.3mf").models["out"]
    assert model.volume_mm3() == pytest.approx(18000 - 2000)
    assert [m.name for m in model.materials] == ["red", "blue"]
    top = {0: 0.0, 1: 0.0}
    for label in model.label_groups():
        face = model.face_props(label)
        if face.normal is not None and face.normal[2] > 0.99:
            top[model.names.material(label)] += face.area_mm2
    assert top == pytest.approx({0: 400.0, 1: 400.0})


@pytest.mark.parametrize("config", ["none", "broken", "foreign", "other ranges", "no numbers"])
def test_a_config_file_that_does_not_fit_changes_nothing(config: str) -> None:
    """Without a role that can be told every body counts, as one of the object: 20000. A list of triangles that does not fit
    the mesh is no guess either; the reply says that it names a helper body."""
    text = {
        "none": None,
        "broken": "<config><object id=",
        "foreign": prusa_config(("body", "ModelPart", 0, 11), ("zone", "ParameterModifier", 12, 23), oid=4),
        "other ranges": prusa_config(("body", "ModelPart", 0, 11), ("zone", "ParameterModifier", 12, 47)),
        "no numbers": '<config><object id="9"><volume firstid="a" lastid="b"/></object></config>',
    }[config]
    env = read("project.3mf", in_one_mesh(HOLDER, ZONE, **({} if text is None else {"prusa": text})))
    assert env["data"]["volume_mm3"] == pytest.approx(20000) and "helpers" not in env["data"]
    named = [m for m in faulty(env) if "name helper bodies of holder (zone)" in m]
    assert len(named) == (config == "other ranges") and len(faulty(env)) == 1 + len(named)


def test_a_file_of_helper_bodies_only_is_an_error() -> None:
    """Also when a negative part leaves nothing of the body that it cuts."""
    config = orca_config(("zone", "modifier_part"), ("wall", "support_blocker"))
    all_gone = orca_config(("body", "normal_part"), ("zone", "negative_part"))
    for name, data in (
        ("gone.3mf", grouped(HOLDER, box((90, 90, -5), (140, 140, 40)), orca=all_gone)),
        ("group.3mf", grouped(HOLDER, ZONE, orca=config)),
        (
            "item.3mf",
            package(f'<object id="1" name="zone" type="other">{mesh_xml(ZONE)}</object>', '<item objectid="1"/>'),
        ),
    ):
        env = envelope("io.read", path=saved(name, data))
        assert env["ok"] is False and env["error"]["code"] == "E_MODEL_LOAD"
        assert f"nothing of {name} is printed" in env["error"]["msg"] and "zone (" in env["error"]["msg"]
        assert envelope("io.info", path=name)["ok"] is True
