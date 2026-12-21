"""Assembly input validation and independent joint coordinates."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import DIR_TOKENS
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint


def free_joints(asm: AsmModel) -> dict[str, Joint]:
    driven = {c.driven for c in asm.couplings}
    return {j.name: j for j in asm.coordinate_joints() if j.unit and j.name not in driven}


def _fields(record: dict, path: str, required: set[str], optional: set[str]) -> None:
    missing = sorted(required - record.keys())
    if missing:
        raise CadError("E_PARAM_MISSING", f"{path} lacks {missing}", "supply the missing fields", param=path)
    extra = sorted(record.keys() - required - optional)
    if extra:
        raise CadError("E_PARAM_UNKNOWN", f"{path} has unknown fields {extra}", "drop those fields", param=path)


def _name(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CadError("E_PARAM_TYPE", f"{path} needs a name", "use a non-empty string", param=path)
    return value


def _vector(value: Any, size: int, path: str) -> list:
    if not isinstance(value, (tuple, list)) or len(value) != size:
        raise CadError("E_PARAM_TYPE", f"{path} needs {size} values", f"give a list of {size} numbers", param=path)
    return list(value)


def _number(value: Any, path: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise CadError("E_PARAM_TYPE", f"{path} must be finite", "use a number", param=path)
    return float(value)


def joint_from_input(ctx: Ctx, record: dict, index: int) -> Joint:
    path = f"joints[{index}]"
    kind = record.get("kind", "fixed")
    if kind not in ("fixed", "revolute", "prismatic", "cylindrical", "ball", "planar"):
        raise CadError(
            "E_PARAM_RANGE",
            f"{path} has unknown kind {kind!r}",
            "use fixed, revolute, prismatic, cylindrical, ball or planar",
            param=path,
        )
    unit = {"revolute": "deg", "prismatic": "mm"}.get(kind, "")
    home, limits = f"home_{unit}", f"range_{unit}"
    fields = {"kind", "origin_mm", "axis"} | ({home, limits} if unit else set())
    _fields(record, path, {"name", "parent", "child"}, fields)
    d = dict(record)
    for key in ("name", "parent", "child"):
        _name(d[key], f"{path}.{key}")
    if "origin_mm" in d:
        origin = _vector(d["origin_mm"], 3, path + ".origin_mm")
        d["origin_mm"] = [ctx.convert(x, "mm", f"{path}.origin_mm[{k}]") for k, x in enumerate(origin)]
    if "axis" in d:
        axis = d["axis"]
        if axis in DIR_TOKENS:
            d["axis"] = (np.eye(3)["xyz".index(axis[1])] * (1 if axis[0] == "+" else -1)).tolist()
        else:
            d["axis"] = [_number(v, path + ".axis") for v in _vector(axis, 3, path + ".axis")]
    if home in d:
        d[home] = ctx.convert(d[home], unit, f"{path}.{home}")
    if limits in d:
        pair = _vector(d[limits], 2, f"{path}.{limits}")
        d[limits] = [ctx.convert(x, unit, f"{path}.{limits}[{k}]") for k, x in enumerate(pair)]
    return Joint.from_dict(d)


def coupling_from_input(ctx: Ctx, record: dict, index: int, joints: dict[str, Joint]) -> Coupling:
    path = f"couplings[{index}]"
    _fields(record, path, {"driver", "driven", "ratio"}, {"offset"})
    driver, driven = (_name(record[k], f"{path}.{k}") for k in ("driver", "driven"))
    for name in (driver, driven):
        if name not in joints or not joints[name].unit:
            raise CadError(
                "E_MODEL_INVALID",
                f"{path} needs a moving joint, got {name!r}",
                "use a revolute or prismatic joint",
                param=path,
            )
    offset = ctx.convert(record.get("offset", 0), joints[driven].unit, f"{path}.offset")
    return Coupling(driver, driven, _number(record["ratio"], path + ".ratio"), offset)


def rigid_placement(name: str, rows: list[list[float]]) -> np.ndarray:
    """Reject singular matrices, scale, shear and reflections before the kernel inverts a placement."""
    if len(rows) in (3, 4) and all(len(row) == 4 for row in rows):
        m = np.asarray(rows, dtype=float)
        r = m[:3, :3]
        if (
            np.isfinite(m).all()
            and (len(rows) == 3 or np.allclose(m[3], [0, 0, 0, 1], atol=1e-10, rtol=0))
            and np.allclose(r.T @ r, np.eye(3), atol=1e-7, rtol=0)
            and np.linalg.det(r) > 0
        ):
            return m
    raise CadError(
        "E_MODEL_INVALID",
        f"{name!r} has a non-rigid placement",
        "use a 4x4 rotation and translation matrix",
        param="placements",
    )


def rebase(assembly: AsmModel, placed: dict[str, np.ndarray], values: dict[str, float]) -> AsmModel:
    """Move each joint frame with its parent and take the current joint reading as its new zero of motion."""
    joints = []
    for joint in assembly.joints:
        parent = joint.parent
        delta = placed[parent] @ np.linalg.inv(assembly.placements[parent])
        axis = delta[:3, :3] @ joint.axis
        origin = delta[:3, :3] @ joint.origin_mm + delta[:3, 3]
        if joint.homes:
            x = delta[:3, :3] @ joint.x_axis
            joints.append(
                replace(
                    joint,
                    axis=tuple(axis),
                    origin_mm=tuple(origin),
                    x_axis=tuple(x),
                    homes=tuple(values[c.name] for c in joint.coordinates()),
                )
            )
        else:
            joints.append(replace(joint, axis=tuple(axis), origin_mm=tuple(origin), home=values[joint.name]))
    return assembly.evolve(placements=placed, joints=tuple(joints), provenance=None)
