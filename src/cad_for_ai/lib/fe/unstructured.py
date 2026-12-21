"""Run optional native meshing on geometry written by the kernel, with a bounded lifetime."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.tetra import MAX_CELLS, _large

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel


def _missing() -> CadError:
    return CadError(
        "E_DEP_MISSING",
        "a non-prismatic volume needs the optional Netgen mesher",
        'install the tetra extra with pip install "cad-for-ai[tetra]" in the same environment',
    )


def mesh_solid(ctx: Ctx, source: Any, mesh: MeshModel, size: float) -> tuple[np.ndarray, np.ndarray]:
    if importlib.util.find_spec("netgen") is None:
        raise _missing()
    root = ctx.tmpdir()
    if source.kind == "brep":
        import build123d as bd

        from cad_for_ai.kernel.brep import unwrap_shape

        body = bd.Compound.cast(unwrap_shape(source.solid()))
        bd.export_step(body, root / "solid.step")
    else:
        import trimesh

        vertices, triangles, _ = mesh.arrays()
        # The ASCII reader also retains double precision at the boundary.
        trimesh.Trimesh(vertices, triangles, process=False).export(root / "solid.stl", file_type="stl_ascii")
    command = [sys.executable, "-I", str(Path(__file__).with_name("_volume_worker.py")), str(size), str(MAX_CELLS)]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "NGS_NUM_THREADS": "1"}
    with subprocess.Popen(
        command,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    ) as child:
        start = time.monotonic()
        try:
            while child.poll() is None:
                ctx.check_cancel()
                if time.monotonic() - start > 120:
                    raise CadError(
                        "E_TIMEOUT", "volume meshing exceeded 120 seconds", "simplify the part or increase size_mm"
                    )
                try:
                    child.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    if child.returncode == 2:
        raise _missing()
    if child.returncode == 4:
        raise _large()
    if child.returncode or not (root / "volume.npz").is_file():
        raise CadError(
            "E_GEOM_OP_FAILED",
            "Netgen could not fill the solid with quadratic tetrahedra",
            "check.solid can identify surface issues. Try a coarser size_mm or a B-rep input.",
        )
    with np.load(root / "volume.npz", allow_pickle=False) as data:
        return data["xyz"], data["cells"]
