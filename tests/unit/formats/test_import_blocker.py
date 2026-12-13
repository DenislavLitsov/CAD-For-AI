"""Regression R-io-0001 (appendix A: 3MF import needed an optional XML library): the STL and 3MF code paths never
import trimesh, and 3MF reads without lxml. A fresh interpreter blocks both with a meta-path finder, then writes and
reads STL and 3MF files through the format modules and through io.write / io.read."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import importlib.abc, json, sys

class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in ("trimesh", "lxml"):
            raise ImportError(f"blocked import of {name}")
        return None

sys.meta_path.insert(0, Block())
from pathlib import Path
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.lib.formats import meshfmt, threemf
from cad_for_ai.testing import call, fixture_model

box, _ = fixture_model("box")
out = {}
for fmt, write, read in (("stl", meshfmt.write_stl, meshfmt.read_stl), ("3mf", threemf.write_3mf, threemf.read_3mf)):
    target = Path(f"lib.{fmt}")
    write(box, target, ctx=Ctx(op="io.write"))
    model = read(target, ctx=Ctx(op="io.read"))
    out[f"lib_{fmt}"] = [model.kind, model.volume_mm3(), model.meta["restored"]]
for fmt in ("stl", "3mf"):
    call("io.write", model="fixture:box", path=f"out/box.{fmt}")
    res = call("io.read", path=f"out/box.{fmt}")
    out[f"op_{fmt}"] = [res.data["kind"], res.data["volume_mm3"], res.data["restored"]]
out["imported"] = sorted(m for m in sys.modules if m.split(".")[0] in ("trimesh", "lxml"))
print(json.dumps(out))
"""


def test_stl_and_3mf_never_import_trimesh_or_lxml(tmp_path: Path) -> None:
    """With trimesh and lxml unimportable, STL and 3MF write and read (box V = 10 x 20 x 30 = 6000 mm3, names
    restored from the sidecar / the embedded record) and neither module gets imported."""
    env = dict(os.environ)
    env["CADFORAI_WORKSPACE"] = (tmp_path / "ws").as_posix()
    env["CADFORAI_MAX_WORKERS"] = "2"
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["imported"] == []
    for key, how in (("lib_stl", "sidecar"), ("lib_3mf", "embedded"), ("op_stl", "sidecar"), ("op_3mf", "embedded")):
        kind, volume, restored = out[key]
        assert kind == "mesh" and abs(volume - 6000.0) <= 1e-6 and restored == how, key
