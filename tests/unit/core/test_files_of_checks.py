"""Somebody's own code that opens a file without the toolkit, inside a check (section 4.11, core.check_files).

A check keeps the files that its calls write in a place apart, so the project has the export of the user under that name,
or none. The answer of the call names the place: an op of a plugin or a design script that opens the file there finds what
the check has written. One that opens it by its name in the project is stopped, and what was asked is not judged. The
files of the project are the same all the time. Every part is a box of 10 x 10 mm, so the height that somebody finds in a
file tells which part it is."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core import check_files
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace, with_names
from cad_for_ai.plugins.loader import forget_file, load_file

HEIGHT = '''
def height(path):
    """The height of the part in a binary STL file, read with plain Python."""
    import struct
    with open(path, "rb") as file:
        data = file.read()
    rows = [struct.unpack_from("<12f", data, 84 + 50 * i) for i in range(struct.unpack_from("<I", data, 80)[0])]
    z = [row[k] for row in rows for k in (5, 8, 11)]
    return round(max(z) - min(z), 3)


def native(path):
    """The same with a reader in C++."""
    from OCP.StlAPI import StlAPI_Reader
    from OCP.TopoDS import TopoDS_Shape
    from cad_for_ai.kernel.brep import BrepModel

    shape = TopoDS_Shape()
    assert StlAPI_Reader().Read(shape, str(path)), path
    lo, hi = BrepModel.from_shape(shape, feature="f").bbox()
    return round(hi[2] - lo[2], 3)


def library(path):
    """The same with a library in Python."""
    import trimesh

    return round(float(trimesh.load(str(path)).extents[2]), 3)


def seen_by_a_program(root):
    """The files of the project, their content and their times, in one word. A program looks, whose reads nobody watches."""
    import subprocess
    import sys
    code = """
import hashlib, os, sys
found = hashlib.sha256()
for folder, folders, names in os.walk(sys.argv[1]):
    folders[:] = sorted(name for name in folders if name not in (".cadforai", "__pycache__"))
    for path in [os.path.join(folder, name) for name in sorted(names)]:
        found.update(repr((path, os.stat(path).st_mtime_ns)).encode())
        with open(path, "rb") as file:
            found.update(file.read())
print(found.hexdigest())
"""
    return subprocess.run([sys.executable, "-c", code, str(root)], capture_output=True, check=True, text=True).stdout
'''
PLUGIN = (
    '''
"""Ops of somebody who opens files without the toolkit."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import cad_for_ai as cad
from cad_for_ai.core.types import FileOut
from cad_for_ai.plugin import Ctx, Metric, ModelRef, PosLength, Result, op
from cad_for_ai.runner import jobs

SAID = {"height_mm": Metric("mm", "height of the part in the file")}
SHOP = "out/shop.stl"
'''
    + HEIGHT
    + '''

def toolkit(path) -> float:
    return round(cad.call("measure.volume", model=str(path), cache=False).unwrap().data["volume_mm3"] / 100, 3)


def program(path) -> float:
    code = f"import sys; sys.path.insert(0, {os.path.dirname(__file__)!r}); import fakeshop_height as f; print(f.height({str(path)!r}))"
    return float(subprocess.run([sys.executable, "-c", code], capture_output=True, check=True, text=True).stdout)


def copied(path) -> float:
    with tempfile.TemporaryDirectory() as folder:
        return height(shutil.copy2(path, folder))


def asked(path) -> float:
    return height(path) if os.path.exists(path) else 9.0


def measured(path) -> float:
    return round(path.stat().st_size / 100, 2)


def listed(path) -> float:
    return sum(height(file) for file in path.parent.glob("*.stl")) or 9.0


def below(path) -> float:
    return sum(height(file) for file in (path.parent / "sub").glob("*.stl")) or 9.0


def entries(path) -> float:
    with os.scandir(path.parent) as files:
        return round(sum(file.stat().st_size for file in files if file.name.endswith(".stl")) / 100, 2)


def newest(path) -> float:
    with os.scandir(path.parent) as files:
        return height(max((file for file in files if file.name.endswith(".stl")), key=lambda file: file.stat().st_mtime))


def moved(path) -> float:
    os.replace(path, f"{path}.old")
    return height(f"{path}.old")


def hidden(path) -> float:
    try:
        return height(path)
    except BaseException:
        raise ValueError("this is not a file")


def deleted(path) -> float:
    os.remove(path)
    return 9.0


def longer(path) -> float:
    """Make the part in the file three times as high."""
    import struct

    with open(path, "r+b") as file:
        data = bytearray(file.read())
        for i in range((len(data) - 84) // 50):
            for k in (5, 8, 11):
                at = 84 + 50 * i + 4 * k
                struct.pack_into("<f", data, at, 3 * struct.unpack_from("<f", data, at)[0])
        file.seek(0)
        file.write(data)
    return height(path)


@op("x.fakeshop.look", version="1.0.0", returns=SAID)
def look(ctx: Ctx, model: ModelRef, export: str = "ctx", where: str = "name", how: str = "height", pause: float = 0.0) -> dict:
    """Export a part for the shop and look at the file.

    Args:
        model: the part.
        export: how the op calls io.write.
        where: what it takes for the file: its name in the project, the path in the answer, one beside it, or what the
            workspace says.
        how: the function that opens the file.
        pause: seconds that go by after the export.
    """
    ws = ctx.workspace
    asked = {"model": model, "path": SHOP}
    said = []
    if export == "call":
        said = [cad.call("io.write", **asked).unwrap()]
    elif export == "map":
        said = ctx.map(lambda ref: ctx.call("io.write", model=ref, path=SHOP), [model], threads=2)
    elif export == "thread":
        own = threading.Thread(target=lambda: said.append(ctx.call("io.write", **asked)))
        own.start()
        own.join()
    elif export == "job":
        started = cad.call("io.write", **asked, job=True)
        assert started.ok, started.error
        # a pool worker runs the call itself
        said = [jobs.wait(started.id, 120, workspace=ws.root) if started.id.startswith("j:") else started]
        assert said[0].ok, said[0].error
    elif export == "script":
        code = f"assert cad.call('io.write', model={model!r}, path={SHOP!r}).ok"
        source = f"import cad_for_ai as cad\\n\\ndef build():\\n    {code}\\n    return cad.load({model!r})\\n"
        ctx.call("model.script", source=source)
    else:
        said = [ctx.call("io.write", **asked)]
    time.sleep(pause)
    if where == "answer":
        path = ws.root / said[0].files["out"]
    elif where == "beside":  # a second export, looked for in the folder of the first one
        ctx.call("io.write", model=model, path="out/second.stl")
        path = (ws.root / said[0].files["out"]).with_name("second.stl")
    elif where == "name":
        path = ws.root / "out" / "shop.stl"
    else:
        path = getattr(ws, where)(SHOP)
    return {"height_mm": globals()[how](path)}


@op("x.fakeshop.twice", version="1.0.0", returns=SAID)
def twice(ctx: Ctx, first: ModelRef, then: ModelRef, beside: bool = False) -> dict:
    """Export two parts under one name and open the path that the first answer tells.

    Args:
        first: a part.
        then: a part.
        beside: put the second file beside the first one, and open it by its name in the project.
    """
    told = ctx.call("io.write", model=first, path=SHOP).files["out"]
    ctx.call("io.write", model=then, path=told.replace("shop", "second") if beside else SHOP)
    return {"height_mm": height(ctx.workspace.root / ("out/second.stl" if beside else told))}


@op("x.fakeshop.stock", version="1.0.0", returns=SAID, cacheable=False)
def stock(ctx: Ctx, path: FileOut) -> Result:
    """Copy a part of the supplier, with the time of its file, and a note about it.

    Args:
        path: the file.
    """
    target = ctx.workspace.root / path
    shutil.copy2(ctx.workspace.root / "supplier.stl", target)
    return Result(data={"height_mm": height(target)}, files={"out": ctx.workspace.rel(target)})


@op("x.fakeshop.pack", version="1.0.0", returns={"found": Metric("count", "files that the op finds")})
def pack(ctx: Ctx, model: ModelRef, how: str = "folder") -> dict:
    """Export a part twice and count the files that the op finds then.

    Args:
        model: the part.
        how: folder: exports beside the last one; rglob or walk: notes in the whole project.
    """
    root = ctx.workspace.root
    told = [ctx.call("io.write", model=model, path=f"pack/{n}.stl").files["out"] for n in range(2)]
    if how == "folder":
        return {"found": len([*(root / told[-1]).parent.glob("*.stl")])}
    found = [*root.rglob("*")] if how == "rglob" else [name for _, _, names in os.walk(root) for name in names]
    return {"found": len([file for file in found if str(file).endswith(".md")])}


@op("x.fakeshop.tidy", version="1.0.0", returns=SAID, cacheable=False)
def tidy(ctx: Ctx, model: ModelRef, how: str) -> dict:
    """Export a part after tidying up.

    Args:
        model: the part.
        how: what the op does with the files that lie there.
    """
    root = ctx.workspace.root
    old = root / SHOP
    if how == "delete":
        old.unlink(missing_ok=True)
    elif how == "rename":
        os.replace(old, f"{old}.bak")
    elif how == "move":
        shutil.move(old, root.parent / "old.stl")
    elif how == "delete the folder":
        shutil.rmtree(old.parent, ignore_errors=True)
    elif how == "rename the folder":
        os.rename(old.parent, root / "old")
    elif how == "delete the record":
        os.remove(f"{old}.cadforai.json")
    elif how == "hide it":
        try:
            old.unlink()
        except Exception:
            pass
    elif how == "own files":
        (root / "new.stl").write_bytes(b"1")
        os.replace(root / "new.stl", root / "newer.stl")
        os.remove(root / "newer.stl")
        os.remove(shutil.copy2(old, root / "copy.stl"))  # with the time of the old file
        subprocess.run([sys.executable, "-c", "open('made.stl', 'wb').close()"], cwd=root, check=True)
        shutil.move(root / "made.stl", root.parent / "made.stl")
    elif how == "other files":
        os.remove(root / "out" / "shop.log")
        shutil.rmtree(root / "cache")
        os.remove(root.parent / "beside.stl")
    elif how == "leave one":
        (root / "work.stl").write_bytes(b"1")
    elif how == "take that one":
        os.remove(root / "work.stl")
    return {"height_mm": height(root / ctx.call("io.write", model=model, path=SHOP).files["out"])}


@op("x.fakeshop.keep", version="1.0.0", returns=SAID)
def keep(ctx: Ctx, model: ModelRef) -> Result:
    """Keep the export of a part in the output folder of the toolkit.

    Args:
        model: the part.
    """
    path = ctx.out_path("shop", "stl")
    ctx.call("io.write", model=model, path=str(path))
    return Result(data={"height_mm": height(path)}, files={"out": ctx.workspace.rel(path)})


@op("x.fakeshop.send", version="1.0.0", returns=SAID, runs_in="main", cacheable=False)
def send(ctx: Ctx, model: ModelRef, how: str, by_name: bool = False) -> dict:
    """Make a part twice as large and export it, both in another process.

    Args:
        model: the part.
        how: submit, or a job that the op waits for.
        by_name: open the file by its name in the project, or hand that to the other process as well (look).
    """
    if how == "look":
        return {"height_mm": 5.0 if ctx.submit("x.fakeshop.look", model=model).result().ok else 9.0}
    for name, asked in (("model.transform", {"scale": 2.0}), ("io.write", {"path": SHOP})):
        if how == "submit":
            env = ctx.submit(name, model=model, **asked).result()
        else:
            env = cad.call(name, model=model, **asked, job=True)
            env = jobs.wait(env.id, 120, workspace=ctx.workspace.root)
        assert env.ok, env.error
    if by_name:
        return {"height_mm": height(ctx.workspace.root / SHOP)}
    found = [ctx.call("measure.bbox", model=which).data["size_mm"][2] for which in (model, SHOP)]
    assert found[0] == found[1], found
    return {"height_mm": found[0]}


@op("x.fakeshop.open", version="1.0.0", returns=SAID, cacheable=False)
def open_(ctx: Ctx, name: str) -> dict:
    """The height of the part in a file of the project.

    Args:
        name: the file, or a text with the height alone.
    """
    path = ctx.workspace.root / name
    return {"height_mm": float(path.read_text()) if path.suffix == ".txt" else height(path)}


@op("x.fakeshop.drop", version="1.0.0", returns=SAID, cacheable=False)
def drop(ctx: Ctx, name: str) -> dict:
    """Delete a file.

    Args:
        name: the file.
    """
    os.remove(ctx.workspace.root / name)
    return {"height_mm": 0}


@op("x.fakeshop.ask", version="1.0.0", returns=SAID)
def ask(ctx: Ctx, name: str) -> dict:
    """The same for a file that the workspace finds.

    Args:
        name: the file.
    """
    path = ctx.workspace.path_in(name)
    return {"height_mm": float(path.read_text()) if path.suffix == ".txt" else height(path)}


@op("x.fakeshop.busy", version="1.0.0", returns=SAID)
def busy(ctx: Ctx, model: ModelRef) -> dict:
    """Export a part and do something else in the project.

    Args:
        model: the part.
    """
    import importlib.metadata

    root = ctx.workspace.root
    files = ctx.map(lambda n: ctx.call("io.write", model=model, path=f"new{n}.stl").files["out"], range(8), threads=4)
    importlib.metadata.version("numpy")  # it looks into every folder that Python imports from, as an import does
    import fakeshop_late

    assert fakeshop_late.LATE and sorted(os.listdir(root / "notes")) == ["a.txt", "b.txt"]
    assert not (root / "notes" / "c.txt").exists() and os.path.getsize(root / "notes" / "a.txt") == 1
    assert ctx.workspace.path_in("notes/b.txt").read_text() == (root / "notes" / "b.txt").read_text() == "b"
    assert os.path.realpath(root / "new1.stl").endswith("new1.stl")
    return {"height_mm": max(height(root / file) for file in files)}


@op("x.fakeshop.careful", version="1.0.0", returns=SAID)
def careful(ctx: Ctx, model: ModelRef, asks: str) -> dict:
    """Look at the export of a part, and take 9 mm when that fails.

    Args:
        model: the part.
        asks: who opens the file by its name: itself, another op, or a script.
    """
    source = f"import cad_for_ai as cad\\n\\ndef build():\\n    open({SHOP!r}, 'rb').close()\\n    return cad.load({model!r})\\n"
    ctx.call("io.write", model=model, path=SHOP)
    try:
        if asks == "itself":
            return {"height_mm": height(ctx.workspace.root / SHOP)}
        if asks == "another op":
            return {"height_mm": ctx.call("x.fakeshop.look", model=model).data["height_mm"]}
        ctx.call("model.script", source=source)
        return {"height_mm": 5.0}
    except Exception:
        return {"height_mm": 9.0}


@op("x.fakeshop.watch", version="1.0.0", returns={"states": Metric("count", "states of the project that were seen")})
def watch(ctx: Ctx, model: ModelRef) -> dict:
    """Look at the project before, between and after two exports.

    Args:
        model: the part.
    """
    seen = {seen_by_a_program(ctx.workspace.root)}
    for name in (SHOP, "new/shop.stl"):
        height(ctx.workspace.root / ctx.call("io.write", model=model, path=name).files["out"])
        seen.add(seen_by_a_program(ctx.workspace.root))
    return {"states": len(seen)}


@op("x.fakeshop.second", version="1.0.0", returns=SAID, cacheable=False)
def second(ctx: Ctx, model: ModelRef, how: str) -> Result:
    """Export a part, make a second file beside it by itself, and measure that by its name.

    Args:
        model: the part.
        how: what makes the second file.
    """
    first = ctx.workspace.root / ctx.call("io.write", model=model, path="out/work.stl", sidecar=False).files["out"]
    new = first.with_name("final.stl")
    copy = "import shutil, sys; shutil.copyfile(*sys.argv[1:])"
    if how == "rename":
        os.replace(first, new)
    elif how == "write":
        new.write_bytes(first.read_bytes())
    elif how == "copy another one":
        shutil.copyfile(first.with_name("base.stl"), new)
    elif how == "copy with an old time":
        os.utime(first, (1e9, 1e9))
        shutil.copy2(first, new)
    elif how == "thread":
        own = threading.Thread(target=shutil.copyfile, args=(first, new))
        own.start()
        own.join()
    elif how != "program, seen by the next step":
        subprocess.run([sys.executable, "-c", copy, str(first), str(new)], check=True)
    found = ctx.call("measure.volume", model="out/final.stl").data["volume_mm3"] / 100 if "next" not in how else 0
    if "next" in how:
        subprocess.run([sys.executable, "-c", copy, str(first), str(new)], check=True)
    told = {} if "next" in how else {"out": ctx.workspace.rel(new)}  # that one says nothing about the file
    return Result(data={"height_mm": round(found, 3)}, files=told)


@op("x.fakeshop.limit", version="1.0.0", returns=SAID)
def limit(ctx: Ctx, file: str) -> dict:
    """The height that a text beside a file asks for, 1 mm without one.

    Args:
        file: an export.
    """
    wanted = (ctx.workspace.root / file).with_suffix(".txt")
    return {"height_mm": float(wanted.read_text()) if wanted.exists() else 1.0}


@op("x.fakeshop.named", version="1.0.0", returns={"name": Metric("str", "the new name")})
def named(ctx: Ctx, file: str, front: str = "", end: str = "") -> dict:
    """Make a name from that of a file.

    Args:
        file: the file.
        front: what comes before its name.
        end: what comes behind it.
    """
    return {"name": f"{front}{file}{end}"}


@op("x.fakeshop.stack", version="1.0.0", returns=SAID)
def stack(ctx: Ctx, height_mm: PosLength, path: FileOut, how: str) -> Result:
    """Add a height to a list with one height in each line, and say how high all are together.

    Args:
        height_mm: the height.
        path: the list.
        how: update, append, or new: a list with this height alone.
    """
    target = ctx.workspace.root / path
    old = target.read_text().split() if how == "update" and target.exists() else []
    if how == "new" and target.exists():
        target.unlink()
    if how == "append":
        with target.open("a") as file:
            file.write(f"{height_mm}\\n")
    else:
        target.write_text("\\n".join([*old, str(height_mm)]) + "\\n")
    return Result(data={"height_mm": sum(map(float, target.read_text().split()))}, files={"out": path})


@op("x.fakeshop.moment", version="1.0.0", returns=SAID, cacheable=False)
def moment(ctx: Ctx, model: ModelRef, how: str) -> dict:
    """Export a part into a folder that is there for the moment only.

    Args:
        model: the part.
        how: who makes and deletes the folder.
    """
    root = ctx.workspace.root

    def look(folder) -> float:
        name = os.path.join(os.path.basename(folder), "a.stl")
        file = root / ctx.call("io.write", model=model, path=name).files["out"]
        if how == "a copy in it":
            file = shutil.copyfile(file, os.path.join(folder, "b.stl"))
        return height(file)

    if how == "one file":
        os.makedirs(root / "parts")
        file = root / ctx.call("io.write", model=model, path="parts/a.stl", sidecar=False).files["out"]
        found = height(file)
        file.unlink()
        assert os.listdir(root / "parts") == []
        os.rmdir(root / "parts")
        return {"height_mm": found}
    if how == "rmtree":
        folder = tempfile.mkdtemp(dir=root)
        try:
            return {"height_mm": look(folder)}
        finally:
            shutil.rmtree(folder)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        return {"height_mm": look(folder)}


@op("x.fakeshop.again", version="1.0.0", returns=SAID, cacheable=False)
def again(ctx: Ctx, model: ModelRef) -> dict:
    """Export a part, and write the one that lies beside it once more as it is.

    Args:
        model: the part to export.
    """
    base = (ctx.workspace.root / ctx.call("io.write", model=model, path="out/work.stl").files["out"]).with_name("base.stl")
    data = base.read_bytes()
    base.write_bytes(data)
    return {"height_mm": height(base)}


@op("x.fakeshop.kernel", version="1.0.0", returns=SAID, cacheable=False)
def kernel(ctx: Ctx, model: ModelRef | None = None) -> dict:
    """Write a working file with the CAD kernel, read it and delete it.

    Args:
        model: a part to export first, into the folder of that file.
    """
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.StlAPI import StlAPI_Writer

    shape = BRepPrimAPI_MakeBox(10.0, 10.0, 5.0).Shape()
    BRepMesh_IncrementalMesh(shape, 0.1)
    if model is not None:
        ctx.call("io.write", model=model, path="release/v1/lid.stl")
    path, writer = ctx.workspace.root / ("work.stl" if model is None else "release/v1/work.stl"), StlAPI_Writer()
    writer.ASCIIMode = False
    assert writer.Write(shape, str(path))
    found = height(path)
    path.unlink()
    return {"height_mm": found}


@op("x.fakeshop.hand", version="1.0.0", returns=SAID, cacheable=False)
def hand(ctx: Ctx, model: ModelRef, path: FileOut) -> Result:
    """Hand the name of a file on to io.write.

    Args:
        model: the part.
        path: the file.
    """
    told = ctx.call("io.write", model=model, path=path).files["out"]
    return Result(data={"height_mm": height(ctx.workspace.root / told)}, files={"out": told})



@op("x.fakeshop.release", version="1.0.0", returns=SAID, cacheable=False)
def release(ctx: Ctx, model: ModelRef, how: str = "write") -> dict:
    """Export a part and write a text of its own into that folder, by its name in the project.

    Args:
        model: the part.
        how: write; read: write the text first, and read it beside the export and by its name; delete: no text.
    """
    text = ctx.workspace.root / "release" / "v1" / "note.txt"
    if how == "read":
        text.write_text("8")
    path = ctx.workspace.root / ctx.call("io.write", model=model, path="release/v1/lid.stl").files["out"]
    if how == "read":
        assert path.with_name("note.txt").read_text() == text.read_text() == "8"
    elif how == "write":
        text.write_text("8")
    else:
        text.unlink(missing_ok=True)
    return {"height_mm": height(path)}


@op("x.fakeshop.order", version="1.0.0", returns=SAID)
def order(ctx: Ctx, height_mm: PosLength) -> dict:
    """Let another op write a number into size.txt, and say nothing about that file.

    Args:
        height_mm: the number.
    """
    ctx.call("x.fakeshop.source", height_mm=height_mm, text="HEIGHT", path="size.txt")
    return {"height_mm": height_mm}


@op("x.fakeshop.source", version="1.0.0", returns=SAID)
def source(ctx: Ctx, height_mm: PosLength, text: str, path: FileOut) -> Result:
    """Write a text with a height in it.

    Args:
        height_mm: the height.
        text: the text, with HEIGHT where it goes.
        path: the file.
    """
    target = ctx.workspace.path_in(path)  # its folder has to be there
    target.write_text(text.replace("HEIGHT", f"{height_mm:g}"), encoding="utf-8")
    return Result(data={"height_mm": height_mm}, files={"out": ctx.workspace.rel(target)})
'''
)


@pytest.fixture
def plugin(tmp_path: Path) -> Iterator[None]:
    path = tmp_path / "plug" / "fakeshop.py"
    path.parent.mkdir()
    path.write_text(PLUGIN, encoding="utf-8")
    (path.parent / "fakeshop_height.py").write_text(HEIGHT, encoding="utf-8")
    header = {"name": "x.fakeshop.kit", "version": "0.1.0", "summary": "Height in the export"}
    look = {"look": {"op": "x.fakeshop.look", "with": {"model": "lid"}}}
    returns = {"high_mm": {"from": "$look.data.height_mm"}}
    kit = path.with_name("kit.cadforai.json")
    kit.write_text(json.dumps({"cadforai": 1, "op": header, "inputs": {}, "steps": look, "returns": returns}))
    for file in (path, kit):
        record = load_file(file)
        assert record.status == "ok", record.error
    yield
    forget_file(kit)
    forget_file(path)


@pytest.fixture
def here(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every step of a recipe runs in this process."""
    from cad_for_ai.core import execute

    monkeypatch.setattr(execute, "_wants_pool", lambda *_: False)


@pytest.fixture
def pool() -> Iterator[None]:
    from cad_for_ai.runner.pool import shutdown_pool

    yield
    shutdown_pool()


def _box(z_mm: float, name: str = "lid") -> None:
    env = cad.call("mesh.primitive", shape="box", size_mm=[10, 10, z_mm], feature="b", save_as=name)
    assert env.ok, env.error


def _export(path: str) -> None:
    env = cad.call("io.write", model="lid", path=path)
    assert env.ok, env.error


def _case(ws: Workspace, op: str, params: dict[str, Any], *asserts: str) -> None:
    case = {"id": "R-1", "op": op, "with": params, "assert": list(asserts)}
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), encoding="utf-8")


def _tree(ws: Workspace) -> dict[str, Any]:
    """Every file and folder of the project with its content and its time, without the toolkit's own and the cases."""
    paths = [path for path in ws.root.rglob("*") if ".cadforai" not in path.parts and path.name[:7] != "checks."]
    return {
        path.relative_to(ws.root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns) if path.is_file() else None
        for path in paths
    }


def _row(env: Any) -> list[Any]:
    assert env.ok, env.error
    return [*env.data["cases"]["rows"][0], None][:5]


def _not_judged(row: list[Any], name: str = "out/shop.stl", who: str = "") -> None:
    """The reason names the file as the code knows it, the place of the one that the check has written, and the code."""
    assert row[1:4] == ["error", None, None], row
    assert row[4].startswith(f"E_FILE_APART: {name}: ") and " .cadforai/out/check-" in row[4], row
    assert f"; {who}" in row[4], row


OLD = {"another export": True, "no file": False}  # what the project has under the name of the export
BY_NAME = [
    *[("ctx", how, old) for how in ("height", "library", "asked", "listed") for old in OLD],
    *[("ctx", how, "another export") for how in ("measured", "entries", "copied", "moved", "deleted", "longer")],
    *[(export, "height", "another export") for export in ("call", "map", "thread", "job", "script")],
    pytest.param("ctx", "native", "another export", marks=pytest.mark.brep),
]


@pytest.mark.parametrize(("export", "how", "old"), BY_NAME)
def test_an_op_that_opens_its_export_by_its_name(plugin: None, ws: Workspace, export: str, how: str, old: str) -> None:
    """The op exports the lid as out/shop.stl and opens that name by itself. The project has the export of an earlier lid,
    5 mm high, or no such file. Neither tells anything about the lid of today, so the case is not judged, whether the lid
    is too thin now or not, and the op cannot change or delete the user's file either."""
    if OLD[old]:
        _box(5)
        _export("out/shop.stl")
    before = _tree(ws)
    _case(ws, "x.fakeshop.look", {"model": "lid", "export": export, "how": how}, "height_mm >= 4")
    for z_mm in (2, 7):
        _box(z_mm)
        _not_judged(_row(cad.call("check.regress")), who="x.fakeshop.look")
        assert _tree(ws) == before


def test_an_op_that_looks_for_a_second_export_beside_the_first(plugin: None, ws: Workspace) -> None:
    """An op makes two exports in one folder and derives the path of the second from the answer about the first. In a
    check each of them has a folder of its own, so there is no such file."""
    _box(2)
    asked = {"model": "lid", "where": "beside", "how": "asked"}
    _case(ws, "x.fakeshop.look", asked, "height_mm >= 4")
    row = _row(cad.call("check.regress"))
    _not_judged(row, "out/second.stl", "x.fakeshop.look looked for it beside another file of the check")
    assert cad.call("x.fakeshop.look", **asked).data["height_mm"] == 2


def test_a_list_of_the_folder_that_the_answer_names(plugin: None, ws: Workspace) -> None:
    """An op exports two files into one folder of the project and counts what lies there. In a check each of them has a
    folder of its own, so the op would count one."""
    _box(2)
    _case(ws, "x.fakeshop.pack", {"model": "lid"}, "found == 1")
    _not_judged(_row(cad.call("check.regress")), "pack/0.stl", "x.fakeshop.pack")
    assert cad.call("x.fakeshop.pack", model="lid").data["found"] == 2


@pytest.mark.parametrize("who", ["rglob", "walk", "script"])
def test_a_search_of_the_project_after_an_export(plugin: None, here: None, ws: Workspace, who: str) -> None:
    """An op or a script that has exported two files looks through the project for something else. On its way it comes to
    the folders of the check, of which each holds one of the files. Nobody stops it: the names in the project are the
    same as in the user's own run."""
    (ws.root / "notes.md").write_text("mine")
    _box(5)
    for n in range(2):
        _export(f"pack/{n}.stl")
    source = """
import cad_for_ai as cad
from pathlib import Path

def build():
    for n in range(2):
        cad.call("io.write", model="lid", path=f"pack/{n}.stl").unwrap()
    assert [file.name for file in Path().rglob("*.md")] == ["notes.md"]
    return cad.load("lid")
"""
    if who == "script":
        _case(ws, "model.script", {"source": source}, "ok")
    else:
        _case(ws, "x.fakeshop.pack", {"model": "lid", "how": who}, "found == 1")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row


REMOVED = {
    "delete": "out/shop.stl",
    "rename": "out/shop.stl",
    "move": "out/shop.stl",
    "delete the folder": "out/shop.stl",
    "rename the folder": "out/shop.stl",
    "delete the record": "out/shop.stl.cadforai.json",
    "hide it": "out/shop.stl",
}


def _with_other_files(ws: Workspace) -> dict[str, Any]:
    """The project of somebody with an export of 5 mm and files of other kinds."""
    _box(5)
    _export("out/shop.stl")
    (ws.root / "cache").mkdir()
    for name in ("out/shop.log", "cache/a.tmp", "../beside.stl"):
        (ws.root / name).write_text("mine")
    return _tree(ws)


@pytest.mark.parametrize("how", REMOVED)
def test_an_op_that_deletes_the_old_export(plugin: None, ws: Workspace, how: str) -> None:
    """An op deletes the export of the user before it writes a new one, or moves it away. In a check the new one does not
    take its place, so the op is stopped before anything is gone. The reason tells what to do about it."""
    _with_other_files(ws)
    if how == "delete":  # an archive from another time zone can hold a file of tomorrow
        os.utime(ws.root / "out" / "shop.stl", (time.time() + 8 * 3600,) * 2)
    before = _tree(ws)
    _case(ws, "x.fakeshop.tidy", {"model": "lid", "how": how}, "height_mm >= 4")
    row = _row(cad.call("check.regress"))
    assert _tree(ws) == before
    assert row[1:4] == ["error", None, None], row
    assert (
        row[4].startswith(f"E_FILE_APART: {REMOVED[how]}: x.fakeshop.tidy ") and "no file of the project" in row[4]
    ), row
    env = cad.call("x.fakeshop.tidy", model="lid", how=how)
    assert env.ok and env.data["height_mm"] == 5, env.error
    env = cad.call("report.regress", from_result=env.id, asserts=["height_mm >= 4"], title="high enough")
    assert not env.ok and env.error.code == "E_FILE_APART", env
    assert env.error.fix == "leave the deletion out: an export replaces the file by itself"


@pytest.mark.parametrize("who", ["op", "script"])
def test_an_export_of_the_moment_in_which_a_check_begins(
    plugin: None, ws: Workspace, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    """A recipe exports a part, and the check is the next call. The clock of the drive goes in steps, so the file has the
    very time at which the case begins. It is the user's all the same. A file of the next step is one of the check."""
    _box(5)
    _export("out/shop.stl")
    made = (ws.root / "out" / "shop.stl").stat().st_mtime_ns
    real, asked = check_files._file_time, []

    def clock(ws: Workspace) -> int:
        asked.append(ws)
        return made if len(asked) < 4 else real(ws)

    monkeypatch.setattr(check_files, "_file_time", clock)
    before = _tree(ws)
    if who == "op":
        _case(ws, "x.fakeshop.tidy", {"model": "lid", "how": "delete"}, "height_mm >= 4")
    else:
        source = """
import os
import cad_for_ai as cad

def build():
    os.remove("out/shop.stl")
    return cad.load("lid")
"""
        _case(ws, "model.script", {"source": source}, "ok")
    row = _row(cad.call("check.regress"))
    assert _tree(ws) == before
    assert row[1] == "error" and row[4].startswith("E_FILE_APART: out/shop.stl: "), row
    assert not [*ws.state.glob(".clock-*")]
    if who == "op":
        assert len(asked) == 4  # own code has waited for the next step
        asked.clear()
        _case(ws, "x.fakeshop.tidy", {"model": "lid", "how": "own files"}, "height_mm == 5")
        assert _row(cad.call("check.regress"))[1] == "pass"


@pytest.mark.parametrize("moves", [True, False])
def test_own_code_waits_for_the_next_step_of_the_clock(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, moves: bool
) -> None:
    """Windows gives new files the time of its last tick, and some drives keep even seconds only. A drive that gives every
    file the same time is not waited for longer than that."""
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    monkeypatch.setattr(check_files, "_file_time", lambda _: 7 if moves and len(waits) == 2 else 5)
    with with_names({ws._folder_key: {}}):
        assert ws.private is not None
        ws.private[check_files.BEGAN] = check_files.begins(ws)
        check_files.own_begins(ws)
        assert ws.private[check_files.OWN]
    assert waits == [0.001, 0.002] if moves else 3 <= sum(waits) < 3.1


def test_a_design_script_waits_as_well(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """It runs in a process of its own (pipeline.script_worker)."""
    from cad_for_ai.pipeline import script_worker
    from cad_for_ai.pipeline.script_reads import ScriptReads

    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    monkeypatch.setattr(check_files, "_file_time", lambda _: 5 + len(waits) // 2)
    job = {"names": {ws._folder_key: {check_files.BEGAN: "5"}}, "around": ["check.regress 0", "model.script 0"]}
    with script_worker._surroundings(job, ScriptReads(ws.root, ws.root, ws.root)):
        assert waits == [0.001, 0.002]


def test_a_file_with_the_exact_time(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Touch and some other programs give a file the exact time, up to one step of the clock later than a new file has. An
    export of the user with such a time stays, and own code may delete what it has made with one."""
    step = 10_000_000
    now = [time.time_ns() // step * step + 7_000_000]
    file = ws.root / "lid.stl"
    file.write_bytes(b"1")
    os.utime(file, ns=(now[0], now[0]))
    monkeypatch.setattr(time, "time_ns", lambda: now[0])
    monkeypatch.setattr(time, "sleep", lambda s: now.append(now.pop() + round(s * 1e9)))
    monkeypatch.setattr(check_files, "_file_time", lambda _: now[0] // step * step)
    with with_names({ws._folder_key: {}}):
        assert ws.private is not None
        ws.private[check_files.BEGAN] = check_files.begins(ws)
        check_files.own_begins(ws)
        assert check_files._file_time(ws) > int(ws.private[check_files.BEGAN])  # of what the code makes from now on
        with pytest.raises(CadError, match="no file of the project"):
            check_files.keep(ws, file, who="the op")
        time.sleep(0.004)
        os.utime(file, ns=(now[0], now[0]))
        check_files.keep(ws, file, who="the op")


def test_which_clock_counts(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """A network drive can be behind or ahead: its clock counts. Where it takes no file, that of the computer does. A file
    that could not be deleted at once, because another program had it open, goes with the next cleaning."""
    now = time.time_ns()
    monkeypatch.setattr(time, "time_ns", lambda: now)
    assert check_files._file_time(SimpleNamespace(state=ws.root / "missing")) == now  # type: ignore[arg-type]
    for behind_ms, counts in ((-60_000, False), (-1, False), (0, True), (19, True), (21, False), (60_000, False)):
        made = now - behind_ms * 1_000_000
        monkeypatch.setattr(check_files, "_file_time", lambda _, made=made: made)
        assert int(check_files.begins(ws)) == (now if counts else made), behind_ms
    (ws.ensure() / ".clock-1").touch()
    os.utime(ws.state / ".clock-1", (1e9, 1e9))
    check_files.clear(ws, 3600)
    assert not [*ws.state.glob(".clock-*")]


def test_a_script_that_deletes_the_old_export(ws: Workspace) -> None:
    """The same with a design script, and with one that makes and deletes files of its own."""
    text = """
import os, shutil
import cad_for_ai as cad

def build(own=False):
    if own:
        os.remove(shutil.copy2("lid.stl", "copy.stl"))
    else:
        os.remove("lid.stl")
    cad.call("io.write", model="lid", path="lid.stl").unwrap()
    return cad.load("lid")
"""
    _box(5)
    _export("lid.stl")
    before = _tree(ws)
    for own in (True, False):
        step = {"op": "model.script", "with": {"source": text, "params": {"own": own}}}
        _case(ws, "design.run", {"steps": {"look": step}}, "verdict != 'fail'")
        row = _row(cad.call("check.regress"))
        assert _tree(ws) == before
        assert row[1] == ("pass" if own else "error"), row
    assert row[4].startswith("E_FILE_APART: lid.stl: the script ") and "no file of the project" in row[4], row


def test_an_op_that_deletes_other_files(plugin: None, here: None, ws: Workspace) -> None:
    """An op may delete the files that it has made itself in this check, whatever time they have and also those that a
    program or a step before it has made, files that no export makes, and files outside of the project."""
    before = _with_other_files(ws)
    steps: dict[str, Any] = {}
    for how in ("own files", "leave one", "take that one", "other files"):
        steps[how.replace(" ", "_")] = {
            "op": "x.fakeshop.tidy",
            "with": {"model": "lid", "how": how},
            "needs": [*steps],
        }
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    assert {*before} - {*_tree(ws)} == {"out/shop.log", "cache", "cache/a.tmp"}
    assert not (ws.root.parent / "beside.stl").exists() and (ws.root.parent / "made.stl").exists()


RIGHT = [
    *[("ctx", where, "height", "no file") for where in ("answer", "path_in")],
    ("ctx", "answer", "listed", "no file"),
    *[(export, "answer", "height", "another export") for export in ("ctx", "call", "map", "thread", "job")],
    *[(export, "path_in", "height", "another export") for export in ("ctx", "script")],
    ("ctx", "file_path", "height", "another export"),
    *[("ctx", "answer", how, "another export") for how in ("library", "asked", "listed", "newest", "copied", "moved")],
    ("ctx", "answer", "program", "another export"),
    ("ctx", "name", "toolkit", "another export"),  # an op of the toolkit finds it under its name
    pytest.param("ctx", "answer", "native", "another export", marks=pytest.mark.brep),
]


@pytest.mark.parametrize(("export", "where", "how", "old"), RIGHT)
def test_an_op_that_opens_the_path_it_is_told(
    plugin: None, ws: Workspace, export: str, where: str, how: str, old: str
) -> None:
    """The op takes the path from the answer of the export, or asks the workspace. The case fails with a lid of 2 mm and
    passes with one of 7 mm. Called by the user the op finds the same, there also under the name of the file."""
    if OLD[old]:
        _box(5)
        _export("out/shop.stl")
    asked = {"model": "lid", "export": export, "where": where, "how": how}
    _case(ws, "x.fakeshop.look", asked, "height_mm >= 4")
    before = _tree(ws)
    for z_mm, said in ((2, "fail"), (7, "pass")):
        _box(z_mm)
        assert _row(cad.call("check.regress"))[1:4] == [said, z_mm, 4]
        assert _tree(ws) == before
    for own in (asked, {**asked, "where": "name"}):
        env = cad.call("x.fakeshop.look", **own)
        assert env.ok and env.data["height_mm"] == 7, env.error
    assert (ws.root / "out" / "shop.stl").is_file() == (how != "moved")


@pytest.mark.parametrize("old", OLD)
def test_a_requirement_and_a_rule_that_are_not_judged(plugin: None, ws: Workspace, old: str) -> None:
    """The same op as a requirement of the lid and in a pack of rules, where the rule only warns. Both say that they were
    not judged, and why; a result about it cannot be locked in."""
    _box(5)
    if OLD[old]:
        _export("out/shop.stl")
    wanted = {"op": "x.fakeshop.look", "with": {"model": "lid"}, "assert": ["height_mm >= 4"]}
    env = cad.call("model.intent", model="lid", kind="assert", targets=[], params=wanted, id="high", save_as="wanted")
    assert env.ok, env.error
    folder = ws.root / "cadforai_profiles" / "rules"
    folder.mkdir(parents=True)
    pack = {"rules": "shop", "checks": [{"id": "high", "op": wanted["op"], "assert": wanted["assert"], "sev": "warn"}]}
    (folder / "shop.json").write_text(json.dumps(pack))
    before = _tree(ws)
    env = cad.call("check.intent", model="wanted")
    assert env.verdict == "fail" and env.data["intents"]["rows"][0][2:5] == ["error", "E_FILE_APART", None], env.data
    whys = [env.full["checks"][0]["why"]]
    env = cad.call("check.rules", model="lid", pack="shop")
    assert env.verdict == "fail" and env.data["rules"]["rows"] == [["high", "error", "E_FILE_APART", "ok"]], env.data
    whys.append(env.full["checks"][0]["why"])
    assert _tree(ws) == before
    env = cad.call("x.fakeshop.look", model="lid")
    assert env.ok and env.data["height_mm"] == 5
    env = cad.call("report.regress", from_result=env.id, asserts=["height_mm >= 4"], title="high enough")
    assert not env.ok and env.error.code == "E_FILE_APART" and "files.out" in env.error.fix, env.error
    assert not (ws.root / "checks.cadforai.json").exists()
    for why in (*whys, env.error.msg):
        assert " out/shop.stl: " in why and " .cadforai/out/check-" in why, why


SCRIPT = (
    HEIGHT
    + """
import os
import cad_for_ai as cad

def build(file="lid.stl"):
    lid = cad.load("lid")
    if WRITES:
        file = cad.call("io.write", model="lid", path="lid.stl").unwrap().files["out"]
    found = LOOK
    assert found > 4, f"only {found:g} mm"
    return lid
"""
)
# How a script finds the file -> the text, whether the script exports it itself, what the project has under that name
IN_A_SCRIPT = {
    "its own export": ("height('lid.stl')", True, "another export"),
    "its own export, no old one": ("height('lid.stl')", True, "no file"),
    "of a step": ("height('lid.stl')", False, "another export"),
    "of a step, no old one": ("height('lid.stl')", False, "no file"),
    "full path": ("height(os.path.join(os.environ['CADFORAI_WORKSPACE'], 'lid.stl'))", False, "another export"),
    "library": ("library('lid.stl')", False, "no file"),
    "asks for it": ("height('lid.stl') if os.path.isfile('lid.stl') else 9", True, "no file"),
    "asks for its size": ("os.stat('lid.stl').st_size / 100", False, "another export"),
    "lists the folder": (
        "sum(height(name) for name in os.listdir('.') if name.endswith('.stl')) or 9",
        True,
        "no file",
    ),
    "deletes it": ("os.remove('lid.stl') or 9", False, "another export"),
}


def _script_steps(look: str, writes: bool, **params: Any) -> dict[str, Any]:
    """A script that exports the lid itself, or one that finds the export of the step before."""
    source = SCRIPT.replace("LOOK", look).replace("WRITES", str(writes))
    step = {"op": "model.script", "with": {"source": source, "params": params}, "save": "copy"}
    if writes:
        return {"look": step}
    export = {"op": "io.write", "with": {"model": "lid", "path": "lid.stl"}}
    return {"export": export, "look": {**step, "needs": ["export"]}}


@pytest.mark.parametrize(
    ("look", "writes", "old"),
    [
        *IN_A_SCRIPT.values(),
        pytest.param("native('lid.stl')", True, "another export", marks=pytest.mark.brep),
    ],
    ids=[*IN_A_SCRIPT, "reader in C++"],
)
def test_a_script_that_opens_an_export_by_its_name(ws: Workspace, look: str, writes: bool, old: str) -> None:
    """The same with a design script, which looks for its own export or for that of the step before. With what it finds in
    the project, or takes instead, the lid of 2 mm would pass."""
    if OLD[old]:
        _box(5)
        _export("lid.stl")
    _case(ws, "design.run", {"steps": _script_steps(look, writes)}, "verdict != 'fail'")
    before = _tree(ws)
    _box(2)
    _not_judged(_row(cad.call("check.regress")), "lid.stl", "the script")
    assert _tree(ws) == before


@pytest.mark.parametrize(("writes", "old"), [(True, "another export"), (False, "another export"), (False, "no file")])
def test_a_script_that_opens_the_path_it_is_told(ws: Workspace, writes: bool, old: str) -> None:
    """The answer of the export has the path. A step hands it on to the script as a parameter."""
    if OLD[old]:
        _box(5)
        _export("lid.stl")
    params = {} if writes else {"file": "$export.files.out"}
    steps = _script_steps("height(file)" if OLD[old] else "library(file)", writes, **params)
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    before = _tree(ws)
    for z_mm, said in ((2, "fail"), (7, "pass")):
        _box(z_mm)
        row = _row(cad.call("check.regress"))
        assert row[1] == said and ("only 2 mm" in str(row[4])) == (said == "fail"), row
        assert _tree(ws) == before
    _box(7)
    env = cad.call("design.run", steps=steps)
    assert env.ok and env.verdict != "fail", env.data


WATCHING = (
    HEIGHT
    + """
import cad_for_ai as cad

def build():
    seen = {seen_by_a_program(".")}
    for name in ("lid.stl", "new/lid.stl"):
        height(cad.call("io.write", model="lid", path=name).unwrap().files["out"])
        seen.add(seen_by_a_program("."))
    assert len(seen) == 1, "the project has changed"
    return cad.load("lid")
"""
)


@pytest.mark.parametrize("who", ["op", "script"])
def test_the_project_stays_the_same_while_a_check_runs(plugin: None, ws: Workspace, who: str) -> None:
    """Own code looks at the project before, between and after its exports, and somebody else does so all the time: the
    content, the times and the number of the files are the same in every moment."""
    _box(5)
    for name in ("lid.stl", "out/shop.stl"):
        _export(name)
    _box(2)
    if who == "op":
        _case(ws, "x.fakeshop.watch", {"model": "lid"}, "states == 1")
    else:
        _case(ws, "design.run", {"steps": {"watch": {"op": "model.script", "with": {"source": WATCHING}}}}, "ok")
    before, seen, over = _tree(ws), [], threading.Event()

    def look() -> None:
        while not over.is_set():
            now = _tree(ws)
            if now != before:
                seen.append(now)
            time.sleep(0.002)

    watcher = threading.Thread(target=look)
    watcher.start()
    try:
        row = _row(cad.call("check.regress"))
    finally:
        over.set()
        watcher.join()
    assert row[1] == "pass", row
    assert not seen and _tree(ws) == before


_LOOK = {"op": "x.fakeshop.look", "with": {"model": "lid"}}
_RECIPE = {"cadforai": 1, "name": "r", "vars": {"k": 1}, "steps": {"look": _LOOK}}
_BAD = {"op": "measure.volume", "with": {"model": "fixture:cube"}, "assert": ["volume_mm3 == 1"]}
# Who runs the op that opens the file by its name -> op, parameters, assertions that are true of an answer without it
AROUND: dict[str, tuple[str, dict[str, Any], list[str]]] = {
    "nobody": (
        "x.fakeshop.look",
        {"model": "lid"},
        ["ok == False", "error.code != 'E_GEOM_EMPTY'", "verdict != 'fail'", "len(findings) == 0"],
    ),
    "a recipe": (
        "design.run",
        {"pipeline": {**_RECIPE, "steps": {"bad": _BAD, "look": _LOOK}}},
        ["ok", "verdict == 'fail'", "len(failed) == 2"],
    ),
    "a recipe whose step hides the reason": (  # as trimesh does, which says that there is no such file
        "design.run",
        {"steps": {"look": {"op": "x.fakeshop.look", "with": {"model": "lid", "how": "hidden"}}}},
        ["verdict == 'fail'"],
    ),
    "a recipe in a recipe": (
        "design.run",
        {"steps": {"in": {"op": "design.run", "with": {"pipeline": _RECIPE}}}},
        ["verdict == 'fail'"],
    ),
    "an op made of steps": ("x.fakeshop.kit", {}, ["ok", "verdict == 'fail'"]),
    "a sweep": (
        "design.sweep",
        {"pipeline": _RECIPE, "grid": {"k": [1, 2]}, "metrics": ["look.height_mm"]},
        ["evaluations == 2"],
    ),
    **{
        f"an op that goes on without {asks}": (
            "x.fakeshop.careful",
            {"model": "lid", "asks": asks},
            ["height_mm >= 4"],
        )
        for asks in ("itself", "another op", "a script")
    },
    "a requirement": ("check.intent", {"model": "wanted"}, ["verdict == 'fail'", "failed == 1"]),
}


@pytest.mark.parametrize(
    ("around", "workers"),
    [
        *[(around, False) for around in AROUND],
        *[(around, True) for around in AROUND if AROUND[around][0][:6] == "design"],
    ],
)
def test_what_is_not_judged_never_passes(
    plugin: None, pool: None, ws: Workspace, around: str, workers: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The op that opens its export by its name lies somewhere inside, in this process or in workers. What is around it
    answers all the same, and an assertion can be true of that answer: that a part is refused, that something has failed,
    or a size that the code takes when it cannot read the file. None of them is judged."""
    if not workers:
        from cad_for_ai.core import execute

        monkeypatch.setattr(execute, "_wants_pool", lambda *_: False)
    _box(5)
    if around == "a requirement":
        wanted = {**_LOOK, "assert": ["height_mm >= 4"]}
        env = cad.call("model.intent", model="lid", kind="assert", targets=[], params=wanted, save_as="wanted")
        assert env.ok, env.error
    _export("out/shop.stl")
    op, params, asserts = AROUND[around]
    for text in asserts:
        _case(ws, op, params, text)
        _not_judged(_row(cad.call("check.regress")))


@pytest.mark.parametrize("workers", [False, True], ids=["here", "in workers"])
def test_what_the_code_reads_before_the_export(
    plugin: None, pool: None, ws: Workspace, workers: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recipe exports the lid. A step before that opens the file by its name and finds the one of the project, 5 mm
    high, as in the user's own run. A step after it gets the path from the answer of the export, or asks the workspace,
    and its stored answer is not used for another lid."""
    if not workers:
        from cad_for_ai.core import execute

        monkeypatch.setattr(execute, "_wants_pool", lambda *_: False)
    _box(5)
    _export("out/lid.stl")
    given = "steps.export.files.out"
    steps = {
        "old": {"op": "x.fakeshop.open", "with": {"name": "out/lid.stl"}},
        "export": {"op": "io.write", "with": {"model": "lid", "path": "out/lid.stl"}, "needs": ["old"]},
        "new": {"op": "x.fakeshop.open", "with": {"name": "$export.files.out"}},
        "too": {"op": "x.fakeshop.open", "with": {"name": f"={given}"}, "when": f"{given} == 'out/lid.stl'"},
        "again": {"op": "measure.volume", "with": {"model": "out/lid.stl"}, "needs": ["export"]},
        "asks": {"op": "x.fakeshop.ask", "with": {"name": "out/lid.stl"}, "needs": ["export"]},
    }
    heights = {key: f"${key}.data.height_mm" for key in ("old", "new", "too", "asks")}
    outputs = {"mm3": "$again.data.volume_mm3", **heights}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": outputs}
    before = _tree(ws)
    for z_mm in (2, 7):
        _box(z_mm)
        wanted = ["outputs.old == 5", *[f"outputs.{key} == {z_mm}" for key in ("new", "too", "asks")]]
        wanted += [f"abs(outputs.mm3 - {100 * z_mm}) < 0.01", "verdict != 'fail'"]
        _case(ws, "design.run", {"pipeline": recipe}, *wanted)
        for _ in range(2):
            env = cad.call("check.regress")
            assert env.verdict == "pass", env.data
            assert _tree(ws) == before


def test_a_file_that_keeps_its_time(plugin: None, here: None, ws: Workspace) -> None:
    """An op copies a file of the supplier with its time. The file looks the same at every run of the case, and the next
    step finds it each time in place of the older one of the project."""
    _box(5)
    _export("part.stl")
    _box(2)
    _export("supplier.stl")
    steps = {
        "copy": {"op": "x.fakeshop.stock", "with": {"path": "part.stl"}},
        "size": {"op": "measure.volume", "with": {"model": "part.stl"}, "needs": ["copy"]},
    }
    _measured(ws, steps, size=200)


def test_a_file_that_a_step_has_deleted(plugin: None, here: None, ws: Workspace) -> None:
    """A step deletes the export of the step before, at the path that the answer tells. The next one finds no file there,
    under the name and under that path, and not the older one of the project."""
    _box(5)
    _export("out/lid.stl")
    for model in ("out/lid.stl", "$export.files.out"):
        steps = {
            "export": {"op": "io.write", "with": {"model": "lid", "path": "out/lid.stl"}},
            "drop": {"op": "x.fakeshop.drop", "with": {"name": "$export.files.out"}},
            "size": {"op": "measure.volume", "with": {"model": model}, "needs": ["drop"]},
        }
        _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
        row = _row(cad.call("check.regress"))
        assert row[1] == "fail" and row[4] == "step size: E_REF_NOT_FOUND: no file out/lid.stl", row


@pytest.mark.parametrize("how", ["longer", "deleted"])
def test_a_file_that_is_changed_after_the_export(plugin: None, ws: Workspace, how: str) -> None:
    """An op exports the lid and makes the part in the file three times as high, or deletes the file. The next step of the
    recipe measures the file by its name and finds what the op has left, as in the user's own run."""
    _box(5)
    _export("out/shop.stl")
    steps = {
        "change": {"op": "x.fakeshop.look", "with": {"model": "lid", "where": "answer", "how": how}},
        "size": {"op": "measure.volume", "with": {"model": "out/shop.stl"}, "needs": ["change"]},
    }
    _box(2)
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"mm3": "$size.data.volume_mm3"}}
    _case(ws, "design.run", {"pipeline": recipe}, "abs(outputs.mm3 - 600) < 0.01")
    before = _tree(ws)
    for _ in range(2):
        row = _row(cad.call("check.regress"))
        if how == "longer":
            assert row[1] == "pass", row
        else:
            assert row[1] == "error" and "no file out/shop.stl" in row[4], row
        assert _tree(ws) == before


def _measured(ws: Workspace, steps: dict[str, Any], **mm3: float) -> None:
    """Run a recipe as a case, twice. The steps named here find so many mm3."""
    outputs = {step: f"${step}.data.volume_mm3" for step in mm3}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": outputs}
    wanted = [f"abs(outputs.{step} - {volume}) < 0.01" for step, volume in mm3.items()]
    _case(ws, "design.run", {"pipeline": recipe}, *wanted)
    before = _tree(ws)
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert _tree(ws) == before


def test_two_exports_under_one_name(plugin: None, here: None, ws: Workspace) -> None:
    """Two steps, or two calls of an op, export another part under the same name. The path that the first answer told
    leads to the second part then, as in the user's own run, and after a step of somebody's own to the third."""
    _box(3)
    _export("supplier.stl")
    _box(5, "blank")
    _box(2)
    told = {"op": "measure.volume", "with": {"model": "$first.files.out"}}
    steps = {
        "first": {"op": "io.write", "with": {"model": "blank", "path": "out/part.stl"}},
        "then": {"op": "io.write", "with": {"model": "lid", "path": "out/part.stl"}, "needs": ["first"]},
        "two": {**told, "needs": ["then"]},
        "last": {"op": "x.fakeshop.stock", "with": {"path": "out/part.stl"}, "needs": ["two"]},
        "three": {**told, "needs": ["last"]},
    }
    _measured(ws, steps, two=200, three=300)
    _case(ws, "x.fakeshop.twice", {"first": "blank", "then": "lid"}, "height_mm >= 4")
    assert _row(cad.call("check.regress"))[1:4] == ["fail", 2, 4]


def test_a_stored_answer_about_a_name_that_is_written_twice(plugin: None, here: None, ws: Workspace) -> None:
    """Two steps write a number into one file, and an op opens the path that the first answer told. The answer of the
    second step is stored: an earlier case has run it alone, where its file got another place."""
    for heights in ((2,), (5, 2), (2, 5)):
        steps: dict[str, Any] = {}
        for z_mm in heights:
            asked = {"height_mm": z_mm, "text": "HEIGHT", "path": "size.txt"}
            steps[f"write{z_mm}"] = {"op": "x.fakeshop.source", "with": asked, "needs": [*steps]}
        told = {"name": f"$write{heights[0]}.files.out"}
        steps["open"] = {"op": "x.fakeshop.open", "with": told, "needs": [*steps]}
        recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"found": "$open.data.height_mm"}}
        _case(ws, "design.run", {"pipeline": recipe}, f"outputs.found == {heights[-1]}")
        for _ in range(2):
            env = cad.call("check.regress")
            assert env.verdict == "pass", env.data


SECOND = ["rename", "write", "copy with an old time", "thread", "program", "program, seen by the next step"]


@pytest.mark.parametrize("old", OLD)
@pytest.mark.parametrize("how", SECOND)
def test_an_op_that_makes_a_file_beside_its_export(plugin: None, here: None, ws: Workspace, how: str, old: str) -> None:
    """An op exports the lid of 2 mm and makes a second file beside it, at a path that it derives from the answer. Its own
    next call and the next step find that file under its name, and not the one of 5 mm that the project has there."""
    if OLD[old]:
        _box(5)
        _export("out/final.stl")
    _box(2)
    steps = {
        "make": {"op": "x.fakeshop.second", "with": {"model": "lid", "how": how}},
        "size": {"op": "measure.volume", "with": {"model": "out/final.stl"}, "needs": ["make"]},
    }
    if "next" not in how:
        steps["make"]["assert"] = ["height_mm == 2"]  # type: ignore[assignment]
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"mm3": "$size.data.volume_mm3"}}
    _case(ws, "design.run", {"pipeline": recipe}, "abs(outputs.mm3 - 200) < 0.01", "verdict != 'fail'")
    before = _tree(ws)
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert _tree(ws) == before


def test_a_file_that_a_program_makes_for_an_op_in_a_worker(plugin: None, pool: None, ws: Workspace) -> None:
    """An op runs in a process of its own, as usual. A program that it starts puts the lid of 2 mm beside its export, and
    the op says nothing about that file. The next step finds it, and not the one of 5 mm that the project has there."""
    _box(5)
    _export("out/final.stl")
    _box(2)
    make = {"op": "x.fakeshop.second", "with": {"model": "lid", "how": "program, seen by the next step"}}
    size = {"op": "measure.volume", "with": {"model": "out/final.stl"}, "needs": ["make"]}
    _measured(ws, {"make": make, "size": size}, size=200)


def test_a_script_that_makes_a_file_beside_its_export(here: None, ws: Workspace) -> None:
    """The same with a design script."""
    _box(5)
    _export("out/final.stl")
    _box(2)
    source = """
import os, pathlib
import cad_for_ai as cad

def build():
    first = pathlib.Path(cad.call("io.write", model="lid", path="out/work.stl").unwrap().files["out"])
    os.replace(first, first.with_name("final.stl"))
    assert cad.call("measure.bbox", model="out/final.stl").data["size_mm"][2] == 2
    return cad.load("lid")
"""
    make = {"op": "model.script", "with": {"source": source}, "save": "copy"}
    size = {"op": "measure.volume", "with": {"model": "out/final.stl"}, "needs": ["make"]}
    _measured(ws, {"make": make, "size": size}, size=200)


READS_BESIDE = """
import pathlib
import cad_for_ai as cad

def build(file=""):
    wanted = pathlib.Path(file).with_suffix(".txt")
    z_mm = float(wanted.read_text()) if wanted.exists() else 1
    return cad.load(f"fixture:box:x_mm=10,y_mm=10,z_mm={z_mm:g}")
"""


@pytest.mark.parametrize("who", ["op", "script"])
def test_what_the_project_has_beside_an_export(plugin: None, here: None, ws: Workspace, who: str) -> None:
    """An op or a script gets the path of an export and looks beside it for a text with a height. In a check it finds that
    of the project: first none, then 4 mm, then 6 mm. A stored answer about the earlier text is not used again."""
    _box(2)
    export = {"op": "io.write", "with": {"model": "lid", "path": "plate/lid.stl"}}
    if who == "op":
        look: dict[str, Any] = {"op": "x.fakeshop.limit", "with": {"file": "$export.files.out"}}
        found = "$look.data.height_mm"
    else:
        asked = {"source": READS_BESIDE, "params": {"file": "$export.files.out"}}
        look, found = {"op": "model.script", "with": asked, "save": "body"}, "$size.data.volume_mm3"
    steps = {"export": export, "look": look}
    if who == "script":
        steps["size"] = {"op": "measure.volume", "with": {"model": "body"}, "needs": ["look"]}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"found": found}}
    (ws.root / "plate").mkdir()
    for z_mm in (1, 4, 6):
        if z_mm > 1:
            (ws.root / "plate" / "lid.txt").write_text(str(z_mm))
        before = _tree(ws)
        _case(
            ws,
            "design.run",
            {"pipeline": recipe},
            f"abs(outputs.found - {z_mm * (100 if who == 'script' else 1)}) < 0.01",
        )
        for _ in range(2):
            env = cad.call("check.regress")
            assert env.verdict == "pass", env.data
            assert _tree(ws) == before


def test_the_names_of_a_part_beside_an_export(plugin: None, here: None, ws: Workspace) -> None:
    """An op writes a part of the project, which it finds beside its export, once more as it is. The next step measures a
    face of 10 x 5 mm by its name. The names of the faces lie in a second file, which comes along."""
    _box(5)
    _export("out/base.stl")
    _box(2)
    face = {
        "op": "measure.area",
        "with": {"target": "out/base.stl::b.side[+x]"},
        "assert": ["abs(area_mm2 - 50) < 0.01"],
    }
    steps = {"again": {"op": "x.fakeshop.again", "with": {"model": "lid"}}, "face": {**face, "needs": ["again"]}}
    _case(ws, "design.run", {"steps": steps}, "verdict == 'pass'")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row


def test_a_file_that_an_op_only_copies(plugin: None, here: None, ws: Workspace) -> None:
    """An op copies a part of the project, 5 mm high, that it finds beside its export. The copy is a file of the check. The
    part is not: the next step opens it by its name in the project."""
    _box(5)
    _export("out/base.stl")
    _box(2)
    steps = {
        "make": {"op": "x.fakeshop.second", "with": {"model": "lid", "how": "copy another one"}},
        "open": {"op": "x.fakeshop.open", "with": {"name": "out/base.stl"}, "assert": ["height_mm == 5"]},
        "size": {"op": "measure.volume", "with": {"model": "out/final.stl"}, "needs": ["make"]},
    }
    steps["open"]["needs"] = ["make"]
    _measured(ws, steps, size=500)


@pytest.mark.parametrize("who", ["op", "script", "scandir", "subfolder"])
def test_a_list_that_would_lack_files_of_the_project(plugin: None, ws: Workspace, who: str) -> None:
    """An op or a script adds up all parts in the folder of its export. The project has another part of 5 mm there, which
    does not lie where the check keeps the export of 2 mm: neither a sum of 2 nor one of 7 can be told, so the case is not
    judged. The reason names the part that is missing."""
    other = "out/sub/other.stl" if who == "subfolder" else "out/other.stl"
    _box(5)
    _export(other)
    _box(2)
    if who == "script":
        source = """
import pathlib
import cad_for_ai as cad

def build():
    file = pathlib.Path(cad.call("io.write", model="lid", path="out/shop.stl").unwrap().files["out"])
    assert len([*file.parent.glob("*.stl")]) == 1
    return cad.load("lid")
"""
        _case(ws, "model.script", {"source": source}, "ok")
    else:
        how = {"op": "listed", "scandir": "newest", "subfolder": "below"}[who]
        _case(ws, "x.fakeshop.look", {"model": "lid", "where": "answer", "how": how}, "height_mm > 0")
    row = _row(cad.call("check.regress"))
    assert row[1] == "error" and row[4].startswith(f"E_FILE_APART: {other}: "), row
    assert ("the script" if who == "script" else "x.fakeshop.look") + " listed " in row[4], row


def test_a_list_that_lacks_a_later_file(here: None, ws: Workspace) -> None:
    """A script counts the parts in the folder of an export, and its answer is stored. Then the user puts another part
    there. In the user's own run the script would count two now, so the next check does not repeat the answer."""
    _box(2)
    source = """
import pathlib
import cad_for_ai as cad

def build(file):
    assert len([*pathlib.Path(file).parent.glob("*.stl")]) == 1
    return cad.load("lid")
"""
    count = {"op": "model.script", "with": {"source": source, "params": {"file": "$export.files.out"}}}
    export = {"op": "io.write", "with": {"model": "lid", "path": "out/shop.stl"}}
    _case(ws, "design.run", {"steps": {"export": export, "count": count}}, "verdict != 'fail'")
    for _ in range(2):
        row = _row(cad.call("check.regress"))
        assert row[1] == "pass", row
    (ws.root / "out").mkdir()
    (ws.root / "out" / "other.stl").write_bytes(b"solid other")
    row = _row(cad.call("check.regress"))
    assert row[1] == "error" and "E_FILE_APART: out/other.stl: " in row[4], row


def test_a_list_that_lacks_a_new_folder(plugin: None, here: None, ws: Workspace) -> None:
    """An op exports into a folder that the project does not have yet and looks through the project for all parts. It would
    never come to the new folder."""
    _box(2)
    _case(ws, "x.fakeshop.pack", {"model": "lid", "how": "rglob"}, "found == 0")
    _not_judged(_row(cad.call("check.regress")), "pack/0.stl", "x.fakeshop.pack")


def test_a_list_that_an_op_goes_on_with(plugin: None, here: None, ws: Workspace) -> None:
    """An op adds a height of 2 mm to the list whose file it declares. The project has a list of 5 and 5 mm, so the sum is
    12 mm at every run, also for a second case with the same call, and the list of the project stays as it is. When the
    user adds 4 mm to the list, a stored answer is not used again. Without a list the op starts one, at every run."""
    path = ws.root / "heights.txt"
    for text, sums in (("5\n5\n", (12, 12, 2)), ("5\n5\n4\n", (16, 16, 2)), (None, (2, 2, 2))):
        path.write_text(text) if text else path.unlink()
        cases = [
            {"id": f"R-{n}", "op": "x.fakeshop.stack", "with": {"height_mm": 2, "path": path.name, "how": how}}
            for n, how in enumerate(("update", "append", "new"))
        ]
        for case, total in zip(cases, sums):
            case["assert"] = [f"height_mm == {total}"]
        again = [{**case, "id": f"{case['id']}-again"} for case in cases]
        (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [*cases, *again]}))
        for cache in (True, True, False):
            env = cad.call("check.regress", cache=cache)
            assert env.verdict == "pass", (text, env.data)
            assert (path.read_text() if path.exists() else None) == text


@pytest.mark.parametrize("who", ["with", "a copy in it", "rmtree", "one file", "script"])
def test_a_folder_for_the_moment(plugin: None, ws: Workspace, who: str) -> None:
    """An op or a script exports into a temporary folder of the project, opens the path from the answer and deletes the
    folder. Nothing of it stays in the project."""
    _box(5)
    if who == "script":
        source = """
import pathlib, tempfile
import cad_for_ai as cad

def build():
    with tempfile.TemporaryDirectory(dir=".") as folder:
        file = f"{pathlib.Path(folder).name}/a.stl"
        assert pathlib.Path(cad.call("io.write", model="lid", path=file).unwrap().files["out"]).stat().st_size == 684
    return cad.load("lid")
"""
        _case(ws, "model.script", {"source": source}, "ok")
    else:
        _case(ws, "x.fakeshop.moment", {"model": "lid", "how": who}, "height_mm == 5")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    assert _tree(ws) == {}


@pytest.mark.brep
def test_a_working_file_of_the_kernel(plugin: None, ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """An op deletes a file that the CAD kernel has written for it. The time of a new file can lie before the time that the
    clock showed when the case began: up to 16 ms on Windows, more on another computer's drive (here a minute)."""
    real = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real() + 60_000_000_000)
    _case(ws, "x.fakeshop.kernel", {}, "height_mm == 5")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row


def test_a_file_of_the_kernel_in_a_folder_that_the_export_makes(plugin: None, ws: Workspace) -> None:
    """An op exports into a folder that a fresh copy of a project lacks, and the CAD kernel writes a second file there, by
    its name. The kernel makes no folder. In the user's own run the export has made it, so it is there in a check."""
    _box(5)
    _case(ws, "x.fakeshop.kernel", {"model": "lid"}, "height_mm == 5")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row


@pytest.mark.parametrize("who", ["op", "script"])
def test_a_text_in_a_folder_that_the_export_makes(plugin: None, ws: Workspace, who: str) -> None:
    """A fresh copy of a project lacks the folders that exports have made. An op or a script exports into such a folder and
    writes a text of its own there, by its name. In the user's own run the folder is there then, so it is in a check: with
    the text, and without the export."""
    _box(5)
    if who == "op":
        _case(ws, "x.fakeshop.release", {"model": "lid"}, "height_mm == 5")
    else:
        source = """
import cad_for_ai as cad

def build():
    cad.call("io.write", model="lid", path="release/v1/lid.stl").unwrap()
    with open("release/v1/note.txt", "w") as file:
        file.write("8")
    return cad.load("lid")
"""
        _case(ws, "model.script", {"source": source}, "ok")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    assert {name: found and found[0] for name, found in _tree(ws).items()} == {
        "release": None,
        "release/v1": None,
        "release/v1/note.txt": b"8",
    }


@pytest.mark.parametrize("who", ["op", "script"])
def test_a_text_that_is_not_there_in_a_new_folder(plugin: None, ws: Workspace, who: str) -> None:
    """An op or a script exports into a new folder and deletes an old note there, if there is one. There is none, so
    nothing changes in the project, not even a folder."""
    _box(5)
    if who == "op":
        _case(ws, "x.fakeshop.release", {"model": "lid", "how": "delete"}, "height_mm == 5")
    else:
        source = """
import pathlib
import cad_for_ai as cad

def build():
    cad.call("io.write", model="lid", path="release/v1/lid.stl").unwrap()
    pathlib.Path("release/v1/note.txt").unlink(missing_ok=True)
    return cad.load("lid")
"""
        _case(ws, "model.script", {"source": source}, "ok")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    assert _tree(ws) == {}


def test_a_text_that_an_op_finds_beside_its_export(plugin: None, here: None, ws: Workspace) -> None:
    """An op writes a text into the project by itself, exports beside it and looks for the text at the path that it derives
    from the answer, then by its name. The next step opens it by its name as well: it is no file of the check."""
    _box(5)
    (ws.root / "release" / "v1").mkdir(parents=True)
    steps = {
        "look": {"op": "x.fakeshop.release", "with": {"model": "lid", "how": "read"}},
        "open": {
            "op": "x.fakeshop.open",
            "with": {"name": "release/v1/note.txt"},
            "assert": ["height_mm == 8"],
            "needs": ["look"],
        },
    }
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row


@pytest.mark.parametrize("seconds", [60, -60])
def test_a_drive_with_a_clock_of_its_own(
    plugin: None, here: None, ws: Workspace, monkeypatch: pytest.MonkeyPatch, seconds: int
) -> None:
    """The files of a project on a network drive get their times from the computer there, whose clock can be a minute behind
    or ahead. What a program has just made beside an export is new all the same, and what an earlier run of the case has
    left there is not."""
    real = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real() + seconds * 1_000_000_000)
    _box(5)
    _export("out/final.stl")
    _box(2)
    make = {"op": "x.fakeshop.second", "with": {"model": "lid", "how": "program"}, "assert": ["height_mm == 2"]}
    _case(ws, "design.run", {"steps": {"make": make}}, "verdict != 'fail'")
    for _ in range(2):
        row = _row(cad.call("check.regress"))
        assert row[1] == "pass", row
    export = {"op": "io.write", "with": {"model": "lid", "path": "plate/lid.stl"}}
    look = {"op": "x.fakeshop.limit", "with": {"file": "$export.files.out"}}
    recipe = {"cadforai": 1, "name": "r", "steps": {"export": export, "look": look}, "outputs": {"mm": "$look.data"}}
    (ws.root / "plate").mkdir()
    for z_mm in (4, 6):
        (ws.root / "plate" / "lid.txt").write_text(str(z_mm))
        _case(ws, "design.run", {"pipeline": recipe}, f"outputs.mm.height_mm == {z_mm}")
        row = _row(cad.call("check.regress"))
        assert row[1] == "pass", row


@pytest.mark.skipif(os.name != "nt", reason="only Windows lets nobody read a file that another program has locked")
@pytest.mark.parametrize("who", ["op", "script"])
def test_a_file_beside_an_export_that_nobody_can_read(plugin: None, here: None, ws: Workspace, who: str) -> None:
    """Another program has locked the text that lies beside the export in the project. Without it the op and the script take
    1 mm, so the case is not judged."""
    import msvcrt

    _box(2)
    (ws.root / "plate").mkdir()
    (ws.root / "plate" / "lid.txt").write_text("4")
    asked = {"source": READS_BESIDE, "params": {"file": "$export.files.out"}}
    looks = {
        "op": {"op": "x.fakeshop.limit", "with": {"file": "$export.files.out"}},
        "script": {"op": "model.script", "with": asked},
    }
    export = {"op": "io.write", "with": {"model": "lid", "path": "plate/lid.stl"}}
    _case(ws, "design.run", {"steps": {"export": export, "look": looks[who]}}, "verdict != 'fail'")
    with open(ws.root / "plate" / "lid.txt", "r+b") as file:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        row = _row(cad.call("check.regress"))
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    assert row[1] == "error" and "E_FILE_APART: plate/lid.txt: " in row[4], row


def test_cases_that_begin_with_the_same_step(plugin: None, here: None, ws: Workspace) -> None:
    """Two cases write a blank of 5 mm into the same file, which is a stored answer the second time. One reads it, the other
    writes 2 mm over it. Requirements run at the same time, so each case keeps files of its own."""

    def write(z_mm: float, *needs: str) -> dict[str, Any]:
        asked = {"height_mm": z_mm, "text": "HEIGHT", "path": "size.txt"}
        return {"op": "x.fakeshop.source", "with": asked, "needs": [*needs]}

    def read(step: str, *needs: str) -> dict[str, Any]:
        return {"op": "x.fakeshop.open", "with": {"name": f"${step}.files.out"}, "needs": [*needs]}

    one = {"blank": write(5), "found": read("blank")}
    two = {"blank": write(5), "lid": write(2, "blank"), "found": read("blank", "lid")}
    cases = []
    for n, (steps, z_mm) in enumerate(((one, 5), (two, 2))):
        recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"found": "$found.data.height_mm"}}
        wanted = {"id": f"R-{n}", "op": "design.run", "assert": [f"outputs.found == {z_mm}"]}
        cases.append({**wanted, "with": {"pipeline": recipe}})
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}))
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert sorted(path.read_text() for path in (ws.state / "out").rglob("size.txt")) == ["2", "5"]


def test_cases_that_begin_with_an_op_that_lets_another_one_write(plugin: None, here: None, ws: Workspace) -> None:
    """The op says nothing about the file that its inner call has written, 5 mm. The first case writes 2 mm over it. The
    second one begins with the same call and finds 5 mm, also when the answer of that call is stored."""
    over = {"height_mm": 2, "text": "HEIGHT", "path": "size.txt"}
    made = {"op": "x.fakeshop.order", "with": {"height_mm": 5}}
    two = {"blank": made, "lid": {"op": "x.fakeshop.source", "with": over, "needs": ["blank"]}}
    cases = []
    for n, (steps, z_mm) in enumerate(((two, 2), ({"blank": made}, 5))):
        found = {"op": "x.fakeshop.ask", "with": {"name": "size.txt"}, "needs": [*steps]}
        recipe = {"steps": {**steps, "found": {**found, "assert": [f"height_mm == {z_mm}"]}}}
        cases.append({"id": f"R-{n}", "op": "design.run", "with": recipe, "assert": ["verdict == 'pass'"]})
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}))
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data


def test_one_recipe_as_a_case_and_as_a_requirement(plugin: None, here: None, ws: Workspace) -> None:
    """report.card runs the requirements and the stored cases at the same time. A recipe that is both writes to two places,
    so that neither run finds a file of the other. Locking in a case and running it later is one and the same."""
    text = {"height_mm": 5, "text": "HEIGHT", "path": "size.txt"}
    steps = {
        "write": {"op": "x.fakeshop.source", "with": text},
        "read": {"op": "x.fakeshop.open", "with": {"name": "$write.files.out"}, "assert": ["height_mm == 5"]},
    }
    env = cad.call("design.run", steps=steps)
    env = cad.call("report.regress", from_result=env.id, asserts=["verdict == 'pass'"], title="high enough")
    assert env.ok and env.data["holds"] is True, env.error
    assert cad.call("check.regress").verdict == "pass"

    def places() -> int:
        return len([*(ws.state / "out").rglob("size.txt")])

    assert places() == 1
    _box(5)
    wanted = {"op": "design.run", "with": {"steps": steps}, "assert": ["verdict == 'pass'"]}
    env = cad.call("model.intent", model="lid", kind="assert", targets=[], params=wanted, save_as="wanted")
    assert env.ok, env.error
    assert cad.call("check.intent", model="wanted").verdict == "pass" and places() == 2


def test_a_requirement_inside_a_case(plugin: None, here: None, ws: Workspace) -> None:
    """A recipe exports the lid of 2 mm and then checks the blank, whose requirement exports the blank of 5 mm under the
    same name. The next step still finds the lid, by the name and at the path that the export has told."""
    _box(2)
    _box(5, "blank")
    wanted = {"op": "io.write", "with": {"path": "out/part.stl"}, "assert": ["tris == 12"]}
    env = cad.call("model.intent", model="blank", kind="assert", targets=[], params=wanted, save_as="blank")
    assert env.ok, env.error
    steps = {
        "export": {"op": "io.write", "with": {"model": "lid", "path": "out/part.stl"}},
        "check": {"op": "check.intent", "with": {"model": "blank"}, "needs": ["export"]},
        "named": {"op": "measure.volume", "with": {"model": "out/part.stl"}, "needs": ["check"]},
        "told": {"op": "measure.volume", "with": {"model": "$export.files.out"}, "needs": ["check"]},
    }
    _measured(ws, steps, named=200, told=200)


def test_a_name_that_is_read_before_it_is_written(plugin: None, here: None, ws: Workspace) -> None:
    """A recipe names a file after the answer of an export. The first step that reads it finds that of the project, 5 mm
    high, at every run and also for the second of two equal cases: an earlier run has left one of 2 mm in that place."""
    _box(5)
    _export("out/lid.stl.3mf")
    _box(2)
    size = {"op": "measure.volume", "with": {"model": BESIDE}}
    steps = {
        "export": {"op": "io.write", "with": {"model": "lid", "path": "out/lid.stl"}},
        "name": NAME,
        "old": size,
        "beside": {"op": "io.write", "with": {"model": "lid", "path": BESIDE}, "needs": ["old"]},
        "new": {**size, "needs": ["beside"]},
    }
    outputs = {step: f"${step}.data.volume_mm3" for step in ("old", "new")}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": outputs}
    case = {"op": "design.run", "with": {"pipeline": recipe}, "assert": ["outputs.old == 500", "outputs.new == 200"]}
    cases = [{**case, "id": f"R-{n}"} for n in range(2)]
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}))
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data


@pytest.mark.parametrize(
    "look", ["len([*pathlib.Path('out').glob('*.stl')]) <= 1", "pathlib.Path('out/new.stl').stat().st_size == 684"]
)
def test_a_script_in_two_cases(here: None, ws: Workspace, look: str) -> None:
    """A script counts the parts in a folder, or opens one by its name. Alone it finds what the project has. After a step
    that exports a part of that name it has to find another one, so it is not judged there. That is the same when the user,
    or a case before it, has run the script alone."""
    _box(2)
    _export("out/new.stl")
    if "glob" in look:
        os.rename(ws.root / "out" / "new.stl", ws.root / "out" / "old.stl")
    source = (
        f"import pathlib\nimport cad_for_ai as cad\n\ndef build():\n    assert {look}\n    return cad.load('lid')\n"
    )
    script = {"op": "model.script", "with": {"source": source}}
    export = {"op": "io.write", "with": {"model": "lid", "path": "out/new.stl"}}
    alone = {"id": "alone", "op": "design.run", "with": {"steps": {"look": script}}, "assert": ["verdict != 'fail'"]}
    after = {**alone, "id": "after", "with": {"steps": {"export": export, "look": {**script, "needs": ["export"]}}}}
    assert cad.call("model.script", source=source).ok
    for cases in ([after], [alone, after]):
        (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}))
        rows = {row[0]: row for row in cad.call("check.regress").data["cases"]["rows"]}
        _not_judged(rows["after"], "out/new.stl", "the script")
        assert rows.get("alone", ["", "pass"])[1] == "pass", rows


def test_an_export_of_the_user_in_the_output_folder(ws: Workspace) -> None:
    """The user has put an export into the folder that the toolkit names in its answers, under a name of their own. A check
    leaves it alone like any other file, and another case finds the one of the user."""
    name = ".cadforai/out/lid.stl"
    _box(5)
    _export(name)
    before = (ws.root / name).read_bytes()
    _box(2)
    size = {"op": "measure.volume", "with": {"model": name}, "assert": ["abs(volume_mm3 - 500) < 0.01"]}
    export = {"id": "export", "op": "io.write", "with": {"model": "lid", "path": name}, "assert": [f"path == '{name}'"]}
    cases = [{**size, "id": "first"}, export, {**size, "id": "then"}]
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}))
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert (ws.root / name).read_bytes() == before


# A recipe cannot put texts together, but an op can: this step makes out/lid.stl.3mf from the answer of an export.
NAME = {"op": "x.fakeshop.named", "with": {"file": "$export.files.out", "end": ".3mf"}}
BESIDE = "$name.data.name"


def test_a_file_that_is_named_after_an_export(plugin: None, here: None, ws: Workspace) -> None:
    """An op makes the name of a file from the answer of the export before it. The steps after it find that file, by its
    name and by the same rule, and an op or a script that opens the name is stopped, at the first run as well. A case that
    does not write the file finds the one of the project, 5 mm high, whatever another case has written."""
    _box(5)
    _export("out/lid.stl.3mf")
    _export("out/second.stl")
    _box(2)
    export = {"op": "io.write", "with": {"model": "lid", "path": "out/lid.stl"}}
    named = {"op": "measure.volume", "with": {"model": "out/lid.stl.3mf"}, "needs": ["export"]}
    told = {**named, "with": {"model": BESIDE}}
    first = {"export": export, "name": NAME}
    _measured(ws, {**first, "named": named, "told": told}, named=500, told=500)
    beside = {"op": "io.write", "with": {"model": "lid", "path": BESIDE}, "needs": ["old"]}
    after = {step: {**size, "needs": ["beside"]} for step, size in (("named", named), ("told", told))}
    _measured(ws, {**first, "old": named, "beside": beside, **after}, old=500, named=200, told=200)
    _measured(ws, {**first, "named": named, "told": told}, named=500, told=500)
    _case(ws, "x.fakeshop.twice", {"first": "lid", "then": "lid", "beside": True}, "height_mm >= 4")
    _not_judged(_row(cad.call("check.regress")), "out/second.stl", "x.fakeshop.twice")
    look = "height(cad.call('io.write', model='lid', path=file[:-4] + '2.stl').unwrap() and 'lid2.stl')"
    _case(ws, "design.run", {"steps": _script_steps(look, True)}, "verdict != 'fail'")
    _not_judged(_row(cad.call("check.regress")), "lid2.stl", "the script")


def test_an_export_to_the_output_folder(plugin: None, ws: Workspace) -> None:
    """ctx.out_path gives an op a place below .cadforai/out, which is no file of the user: the export goes there in a
    check too, and the op opens the path that it has chosen."""
    _case(ws, "x.fakeshop.keep", {"model": "lid"}, "height_mm >= 4")
    for z_mm, said in ((2, "fail"), (5, "pass")):
        _box(z_mm)
        assert _row(cad.call("check.regress"))[1:4] == [said, z_mm, 4]
    env = cad.call("x.fakeshop.keep", model="lid")
    env = cad.call("report.regress", from_result=env.id, asserts=["height_mm >= 4"], title="high enough")
    assert env.ok and env.data["holds"] is True, env.error


GENERATED = {
    "script": (
        "gen/part.py",
        "import cad_for_ai as cad\n\ndef build():\n    return cad.load('fixture:box:x_mm=10,y_mm=10,z_mm=HEIGHT')\n",
        {"op": "model.script", "with": {"script": "gen/part.py"}},
    ),
    "recipe": (
        "gen/part.cadforai.json",
        '{"cadforai": 1, "name": "part", "steps": {"box": {"op": "mesh.primitive", "save": "body", "with": '
        + '{"shape": "box", "size_mm": [10, 10, HEIGHT]}}}}',
        {"op": "design.run", "with": {"pipeline": "gen/part.cadforai.json"}},
    ),
}


@pytest.mark.parametrize("kind", GENERATED)
def test_a_step_that_reads_a_generated_source(plugin: None, ws: Workspace, kind: str) -> None:
    """A step writes a design script or a recipe, and the next one builds the part from it. The project has the source
    for a part of 5 mm; the case is about one of 2 mm."""
    path, text, build = GENERATED[kind]
    outputs = {"mm3": "$size.data.volume_mm3"}

    def recipe(z_mm: float) -> dict[str, Any]:
        write = {"op": "x.fakeshop.source", "with": {"height_mm": z_mm, "text": text, "path": path}}
        made = {**build, "needs": ["write"], **({"save": "body"} if kind == "script" else {})}
        size = {"op": "measure.volume", "with": {"model": "body"}, "needs": ["build"]}
        return {"cadforai": 1, "name": "r", "steps": {"write": write, "build": made, "size": size}, "outputs": outputs}

    (ws.root / "gen").mkdir()
    env = cad.call("design.run", pipeline=recipe(5))
    assert env.ok and env.data["outputs"]["mm3"] == pytest.approx(500), (env.error, env.data)
    before = _tree(ws)
    _case(ws, "design.run", {"pipeline": recipe(2)}, "abs(outputs.mm3 - 200) < 0.01")
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert _tree(ws) == before


def test_a_generated_script_finds_what_lies_beside_it(plugin: None, ws: Workspace) -> None:
    """A step writes a design script into a folder of the project. The script imports a module that lies there, and takes
    9 mm when it finds no sizes beside itself. It runs under its name in the project, so it finds both. A warning shows
    the line of the script that gave it, without a look at the file. When a step has written the sizes as well, the
    script is stopped: its name leads to those of the project."""
    text = """import json, pathlib, warnings
import cad_for_ai as cad
from helpers import WIDTH_MM

def build():
    warnings.warn("a thin part")
    sizes = pathlib.Path(__file__).parent / "sizes.json"
    z_mm = json.loads(sizes.read_text())["z_mm"] if sizes.exists() else 9
    return cad.load(f"fixture:box:x_mm={WIDTH_MM},y_mm=HEIGHT,z_mm={z_mm}")
"""
    (ws.root / "gen").mkdir()
    (ws.root / "gen" / "helpers.py").write_text("WIDTH_MM = 10\n")
    (ws.root / "gen" / "sizes.json").write_text('{"z_mm": 5}')
    steps = {
        "write": {"op": "x.fakeshop.source", "with": {"height_mm": 4, "text": text, "path": "gen/part.py"}},
        "build": {"op": "model.script", "with": {"script": "gen/part.py"}, "save": "body", "needs": ["write"]},
        "size": {"op": "measure.volume", "with": {"model": "body"}, "needs": ["build"]},
    }
    _measured(ws, steps, size=200)
    (ws.root / "gen" / "sizes.json").write_text('{"z_mm": 6}')
    _measured(ws, steps, size=240)
    sizes = {"height_mm": 7, "text": '{"z_mm": HEIGHT}', "path": "gen/sizes.json"}
    steps["write"]["needs"] = ["sizes"]
    steps["sizes"] = {"op": "x.fakeshop.source", "with": sizes}
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    _not_judged(_row(cad.call("check.regress")), "gen/sizes.json", "the script")


BLEND = '{"kind": "material", "id": "blend", "inherits": "pla", "density_g_cm3": HEIGHT}'
THICK = (
    '{"rules": "thick", "checks": [{"id": "a", "op": "measure.bbox", "assert": "size_mm[2] >= HEIGHT", "sev": "fail"}]}'
)
# What a step writes -> the file, the step after it, and what that one finds
SHARED = {
    "material": (
        "cadforai_profiles/material/blend.json",
        BLEND,
        {"op": "measure.mass", "with": {"model": "lid", "material": "material:blend"}},
        "abs(outputs.found.mass_g - 7) < 0.001",
    ),
    "rules": (
        "cadforai_profiles/rules/thick.json",
        THICK,
        {"op": "check.rules", "with": {"model": "lid", "pack": "thick"}},
        "outputs.found.failed == 0",
    ),
}


@pytest.mark.parametrize("kind", SHARED)
def test_a_step_that_reads_a_generated_profile(plugin: None, here: None, ws: Workspace, kind: str) -> None:
    """A step writes a material with a density of 7, or a rule pack that asks for a height of 7 mm, and the next one uses
    it for a cube of 10 mm. The project has a material of 2 and rules for 12 mm under these names."""
    path, text, use, wanted = SHARED[kind]
    old = ws.root / path
    old.parent.mkdir(parents=True)
    old.write_text(text.replace("HEIGHT", {"material": "2", "rules": "12"}[kind]))
    _box(10)
    write = {"op": "x.fakeshop.source", "with": {"height_mm": 7, "text": text, "path": path}}
    steps = {"write": write, "use": {**use, "needs": ["write"]}}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"found": "$use.data"}}
    _case(ws, "design.run", {"pipeline": recipe}, wanted)
    before = _tree(ws)
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert _tree(ws) == before
    env = cad.call(use["op"], **use["with"])  # by the user, who finds the file of the project
    assert (env.data["mass_g"] if kind == "material" else env.data["failed"]) == {"material": 2, "rules": 1}[kind]


@pytest.fixture
def linked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspace:
    """A project whose folder is a link, so every file has a second full path."""
    link = tmp_path / "link"
    (tmp_path / "real").mkdir()
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(tmp_path / "real"), str(link))
    else:
        link.symlink_to(tmp_path / "real")
    monkeypatch.setenv("CADFORAI_WORKSPACE", link.as_posix())
    return Workspace.find(explicit=link)


def test_a_project_that_is_opened_through_a_link(plugin: None, here: None, linked: Workspace) -> None:
    """The old export of the user is protected there as well, and the next step finds the material that a step has
    written."""
    ws = linked
    path, text, use, wanted = SHARED["material"]
    (ws.root / path).parent.mkdir(parents=True)
    (ws.root / path).write_text(text.replace("HEIGHT", "2"))
    before = _with_other_files(ws)
    _case(ws, "x.fakeshop.tidy", {"model": "lid", "how": "delete"}, "height_mm >= 4")
    row = _row(cad.call("check.regress"))
    assert row[1] == "error" and "would delete or move it" in row[4], row
    write = {"op": "x.fakeshop.source", "with": {"height_mm": 7, "text": text, "path": path}}
    steps = {"write": write, "use": {**use, "needs": ["write"]}}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"found": "$use.data"}}
    _box(10)
    _case(ws, "design.run", {"pipeline": recipe}, wanted)
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    assert _tree(ws) == before


def test_a_place_that_is_handed_on_through_a_link(
    plugin: None, here: None, linked: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An op hands the place that a check has given its file on to io.write, and a recipe names a file after the answer of
    an export. The toolkit looks for the files in the folder of the check, and not in one far above the project."""
    from cad_for_ai.core import check_files

    real = check_files._folder

    def folder(ws: Workspace, left: str) -> Path:
        found = real(ws, left)
        assert found.parent.name == "out" and found.parent.parent.name == ".cadforai", found
        return found

    monkeypatch.setattr(check_files, "_folder", folder)
    _box(2)
    _case(linked, "x.fakeshop.hand", {"model": "lid", "path": "out/lid.stl"}, "height_mm == 2")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    steps = {
        "export": {"op": "io.write", "with": {"model": "lid", "path": "out/lid.stl"}},
        "name": NAME,
        "beside": {"op": "io.write", "with": {"model": "lid", "path": BESIDE}},
        "size": {"op": "measure.volume", "with": {"model": "out/lid.stl.3mf"}, "needs": ["beside"]},
    }
    _measured(linked, steps, size=200)


@pytest.mark.skipif(os.name != "nt", reason="only Windows writes a long path in this form")
def test_the_long_form_of_a_path(plugin: None, here: None, ws: Workspace) -> None:
    """Code that has to do with long paths on Windows writes them with two backslashes, a question mark and one more in
    front. They lead to the same files: a step finds what the check has written, an op opens the path from the answer, and
    the export of the user is protected."""
    _box(5)
    _export("out/shop.stl")
    _box(2)
    before = _tree(ws)

    def long(name: str) -> str:
        return "\\\\?\\" + str(ws.root / name)

    export = {"op": "io.write", "with": {"model": "lid", "path": "out/shop.stl"}}
    named = {"op": "measure.volume", "with": {"model": long("out\\shop.stl")}, "needs": ["export"]}
    _measured(ws, {"export": export, "named": named}, named=200)
    steps = {
        "export": export,
        "name": {
            "op": "x.fakeshop.named",
            "with": {"file": "$export.files.out", "front": f"//?/{ws.root.as_posix()}/"},
        },
        "told": {"op": "x.fakeshop.open", "with": {"name": BESIDE}, "assert": ["height_mm == 2"]},
    }
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    _case(ws, "x.fakeshop.drop", {"name": long("out\\shop.stl")}, "ok")
    row = _row(cad.call("check.regress"))
    assert row[1] == "error" and "would delete or move it" in row[4], row
    assert _tree(ws) == before


@pytest.mark.parametrize("path", ["cadforai.json", "cadforai_plugins/more.py", "tools/more.py"])
def test_a_step_that_writes_settings_or_plugins(plugin: None, here: None, ws: Workspace, path: str) -> None:
    """The toolkit reads its settings and the plugins from the project alone, so the steps after one that writes them
    would work with the old ones."""
    settings = json.dumps({"cadforai": 1, "plugins": {"dirs": ["cadforai_plugins", "tools"]}})
    (ws.root / "cadforai.json").write_text(settings)
    write = {"op": "x.fakeshop.source", "with": {"height_mm": 1, "text": "HEIGHT", "path": path}}
    _case(ws, "design.run", {"steps": {"write": write}}, "verdict == 'fail'")
    row = _row(cad.call("check.regress"))
    assert row[1] == "error" and row[4].startswith(f"E_FILE_APART: {path}: a check changes no file"), row
    assert row[4].endswith("(leave that step out of the case)"), row
    assert (ws.root / "cadforai.json").read_text() == settings and not (ws.root / "tools").exists()


@pytest.mark.parametrize("old", OLD)
def test_a_script_that_imports_a_generated_module(plugin: None, ws: Workspace, old: str) -> None:
    """Python looks for a module by itself: a script that imports one which a step has written finds the module of the
    project, or none. It is stopped as when it opens the file."""
    if OLD[old]:
        (ws.root / "sizes.py").write_text("Z_MM = 5\n")
    text = {"height_mm": 2, "text": "Z_MM = HEIGHT\n", "path": "sizes.py"}
    source = "import sizes\nimport cad_for_ai as cad\n\ndef build():\n    return cad.load('fixture:cube')\n"
    steps = {
        "sizes": {"op": "x.fakeshop.source", "with": text},
        "build": {"op": "model.script", "with": {"source": source}, "needs": ["sizes"]},
    }
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    _not_judged(_row(cad.call("check.regress")), "sizes.py", "the script")


FAKE_OPENSCAD = """
import pathlib, re, shutil, sys
out, source = pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[-1])
while found := re.search("include <(.*?)>", source.read_text()):
    source = source.parent / found[1]
if out.suffix == ".stl":
    shutil.copy(source.parent / re.search('import[(]"(.*?)"', source.read_text())[1], out)
"""


@pytest.mark.parametrize("which", ["nothing", "import", "include", "source"])
def test_an_openscad_source_that_names_a_file_of_the_check(
    plugin: None, ws: Workspace, which: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OpenSCAD opens the files that a source includes and imports by itself, beside the source. all.scad includes
    gen/lid.scad, which imports out/lid.stl. A check in which a step has written one of the three is stopped; when nothing
    of them is new, the source is rendered. (A small program stands in for OpenSCAD: it copies the import.)"""
    from cad_for_ai.core import execute
    from cad_for_ai.lib.formats.scad import OpenScad

    monkeypatch.setattr(execute, "_wants_pool", lambda *_: False)
    argv = OpenScad.argv
    monkeypatch.setattr(OpenScad, "argv", lambda self, job, work: ["-c", FAKE_OPENSCAD, *argv(self, job, work)])
    settings = {"cadforai": 1, "tools": {"openscad": {"exe": sys.executable}}}
    (ws.root / "cadforai.json").write_text(json.dumps(settings), encoding="utf-8")
    (ws.root / "gen").mkdir()
    texts = {"all.scad": "include <gen/lid.scad>\n", "gen/lid.scad": 'import("../out/lid.stl");\n'}
    for name, text in texts.items():
        (ws.root / name).write_text(text)
    _box(5)
    _export("out/lid.stl")
    wrote = {"nothing": "other.stl", "import": "out/lid.stl", "include": "gen/lid.scad", "source": "all.scad"}[which]
    write: dict[str, Any] = {"op": "io.write", "with": {"model": "lid", "path": wrote}}
    if wrote in texts:
        write = {"op": "x.fakeshop.source", "with": {"height_mm": 1, "text": texts[wrote], "path": wrote}}
    size = {"op": "measure.volume", "with": {"model": "all.scad"}, "needs": ["write"]}
    outputs = {"mm3": "$size.data.volume_mm3"}
    recipe = {"cadforai": 1, "name": "r", "steps": {"write": write, "size": size}, "outputs": outputs}
    _case(ws, "design.run", {"pipeline": recipe}, "abs(outputs.mm3 - 500) < 0.01")
    before = _tree(ws)
    _box(2)
    row = _row(cad.call("check.regress"))
    if which == "nothing":
        assert row[1] == "pass", row
    else:
        _not_judged(row, wrote, "OpenSCAD looks there for gen/lid.scad" if which == "source" else "measure.volume")
    assert _tree(ws) == before
    env = cad.call("design.run", pipeline=recipe)  # by the user, whose steps write into the project
    assert env.ok and env.data["outputs"]["mm3"] == pytest.approx(200 if which == "import" else 500), env.data


def test_a_model_file_that_names_a_file_of_the_check(plugin: None, ws: Workspace) -> None:
    """The toolkit knows which files a model file names. The project has a part in OBJ format whose colours lie in a
    second file, and a step has written that one."""
    corners = "v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 10\n"
    (ws.root / "part.obj").write_text(f"mtllib part.mtl\n{corners}usemtl red\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n")
    (ws.root / "part.mtl").write_text("newmtl red\nKd 1 0 0\n")
    text = {"height_mm": 1, "text": "newmtl red\nKd 0 HEIGHT 0\n", "path": "part.mtl"}
    steps = {
        "paint": {"op": "x.fakeshop.source", "with": text},
        "size": {"op": "measure.volume", "with": {"model": "part.obj"}, "needs": ["paint"]},
    }
    for path, wanted in (("other.mtl", "pass"), ("part.mtl", "error")):
        text["path"] = path
        _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
        row = _row(cad.call("check.regress"))
        assert row[1] == wanted, row
    _not_judged(row, "part.mtl")


def test_the_rest_of_the_project_is_free(plugin: None, ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """An op that has exported eight files into the project folder at the same time goes on with other files there, and
    Python itself looks into the folder when it loads a module. Nothing of that is stopped. The functions that tell
    about files are those of Python again when the check is over."""
    from cad_for_ai.pipeline.script_reads import _QUESTIONS

    (ws.root / "notes").mkdir()
    for name in ("a", "b"):
        (ws.root / "notes" / f"{name}.txt").write_text(name)
    (ws.root / "fakeshop_late.py").write_text("LATE = True\n")
    monkeypatch.syspath_prepend(ws.root)
    _box(5)
    _case(ws, "x.fakeshop.busy", {"model": "lid"}, "height_mm == 5")
    functions = [getattr(owner, name) for owner, name, _ in _QUESTIONS]
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    assert [getattr(owner, name) for owner, name, _ in _QUESTIONS] == functions
    sys.modules.pop("fakeshop_late")


def test_ops_that_use_one_name_at_the_same_time(plugin: None, ws: Workspace) -> None:
    """Six requirements of an assembly ask the op for six parts at once. All of them export under the same name and look at
    the file a moment later: each finds its own part. Meanwhile the user calls an op that opens this name: nobody stops
    the user, who finds the file of the project."""
    asked = {}
    for z_mm in range(2, 8):
        _box(z_mm, f"part{z_mm}")
        asked[f"high{z_mm}"] = {
            "op": "x.fakeshop.look",
            "with": {"model": f"part{z_mm}", "where": "answer", "pause": 0.3},
            "assert": [f"height_mm == {z_mm}"],
        }
    model = "part2"
    for name, params in asked.items():
        env = cad.call("model.intent", model=model, kind="assert", targets=[], params=params, id=name, save_as="all")
        assert env.ok, env.error
        model = "all"
    _box(5)
    _export("out/shop.stl")
    before, said = _tree(ws), []
    check = threading.Thread(target=lambda: said.append(cad.call("check.intent", model="all")))
    check.start()
    found = []
    while check.is_alive() or not found:
        env = cad.call("x.fakeshop.open", name="out/shop.stl")
        found.append(env.data["height_mm"] if env.ok else env.error)
    check.join()
    assert said[0].verdict == "pass" and len(said[0].data["intents"]["rows"]) == 6, said[0].data
    assert {*found} == {5}, found
    assert _tree(ws) == before


@pytest.mark.parametrize("asks", [False, True], ids=["told by the step", "asks the workspace"])
def test_an_answer_about_a_file_is_used_again(ws: Workspace, asks: bool) -> None:
    """A script that opens the export of the step before is not run again while the part is the same, and it is as soon as
    the part has changed. That holds as well when the script asks the workspace for the file, under a name that it puts
    together."""
    steps = _script_steps("height(file)", False, file="$export.files.out")
    if asks:
        steps = _script_steps("height(Workspace.find().path_in('lid' + '.stl'))", False)
        source = (
            steps["look"]["with"]["source"].replace("lid.stl", "none").replace('load("lid")', 'load("fixture:cube")')
        )
        steps["look"]["with"]["source"] = f"from cad_for_ai.core.workspace import Workspace\n{source}"
    _box(5)
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")

    def runs() -> int:
        stored = [json.loads(path.read_text(encoding="utf-8")) for path in (ws.state / "results").glob("*.json")]
        return sum(full["op"].startswith("model.script@") for full in stored)

    for z_mm, wanted in ((5, 1), (5, 1), (7, 2), (7, 2)):
        _box(z_mm)
        assert cad.call("check.regress").verdict == "pass"
        assert runs() == wanted
    _box(2)
    row = _row(cad.call("check.regress"))
    assert row[1] == "fail" and "only 2 mm" in row[4], row


def test_a_stored_answer_of_the_user_about_a_file_opened_by_its_name(ws: Workspace) -> None:
    """The user has run a recipe whose script opens the export of the step before by its name, and the lid is still the
    same. The stored answer would do now and never again after a change: the check says at once that it cannot judge."""
    _box(5)
    steps = _script_steps("height('lid.stl')", False)
    env = cad.call("design.run", steps=steps)
    assert env.ok and env.verdict != "fail", env.data
    _case(ws, "design.run", {"steps": steps}, "verdict != 'fail'")
    _not_judged(_row(cad.call("check.regress")), "lid.stl", "the script")
    env = cad.call("report.regress", from_result=env.id, asserts=["verdict != 'fail'"], title="thick enough")
    assert not env.ok and env.error.code == "E_FILE_APART", env.error


@pytest.mark.parametrize("how", ["submit", "job"])
def test_an_op_that_hands_its_calls_to_a_worker(plugin: None, pool: None, ws: Workspace, how: str) -> None:
    """An op makes the lid of 2 mm twice as large and exports it, by ctx.submit or in jobs that it waits for. Its next
    calls find the larger lid and the new file under their names, as in the user's own run, and the op is stopped when it
    opens the file of 5 mm that the project has there."""
    _box(5)
    _export("out/shop.stl")
    _box(2)
    before = _tree(ws)
    _case(ws, "x.fakeshop.send", {"model": "lid", "how": how}, "height_mm == 4")
    row = _row(cad.call("check.regress"))
    assert row[1] == "pass", row
    _case(ws, "x.fakeshop.send", {"model": "lid", "how": how, "by_name": True}, "height_mm >= 4")
    _not_judged(_row(cad.call("check.regress")), who="x.fakeshop.send")
    assert _tree(ws) == before
    assert cad.call("measure.bbox", model="lid").data["size_mm"][2] == 2
    env = cad.call("x.fakeshop.send", model="lid", how=how)
    assert env.ok and env.data["height_mm"] == 4, env.error


def test_an_op_that_was_stopped_in_a_worker(plugin: None, pool: None, ws: Workspace) -> None:
    """An op hands another one to a worker by ctx.submit. That one is stopped there, and the first goes on without it."""
    _box(2)
    _case(ws, "x.fakeshop.send", {"model": "lid", "how": "look"}, "height_mm >= 4")
    _not_judged(_row(cad.call("check.regress")), who="x.fakeshop.look")


@pytest.mark.parametrize("export", ["ctx", "job", "script"])
def test_the_steps_after_an_op_find_the_newest_file(plugin: None, ws: Workspace, export: str) -> None:
    """Between the export and the step that measures the file there is one whose answer is stored: it has nothing to do with
    the lid, and it does not bring the earlier file back. An export that an op has made is found as well, also when a job
    or a script has written it."""
    note = {"op": "x.fakeshop.source", "with": {"height_mm": 1, "text": "HEIGHT", "path": "note.txt"}}
    steps = {
        "export": {"op": "io.write", "with": {"model": "lid", "path": "lid.stl"}},
        "note": {**note, "needs": ["export"]},
        "size": {"op": "measure.volume", "with": {"model": "lid.stl"}, "needs": ["note"]},
        "look": {"op": "x.fakeshop.look", "with": {"model": "lid", "export": export, "where": "path_in"}},
        "shop": {"op": "measure.volume", "with": {"model": "out/shop.stl"}, "needs": ["look"]},
    }
    outputs = {"lid": "$size.data.volume_mm3", "shop": "$shop.data.volume_mm3"}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": outputs}
    for z_mm in (5, 2, 7):
        _box(z_mm)
        wanted = [f"abs(outputs.{key} - {100 * z_mm}) < 0.01" for key in outputs]
        _case(ws, "design.run", {"pipeline": recipe}, *wanted)
        env = cad.call("check.regress")
        assert env.verdict == "pass", env.data
        assert _tree(ws) == {}
