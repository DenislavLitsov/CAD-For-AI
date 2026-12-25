"""Assembly kernel with rigid links, single and multi-coordinate joints and linear couplings.

Joint frames: `origin_mm` and `axis` are given in the assembly frame at the home pose. At joint value q the child
moves relative to its parent by M(q - home): a rotation by (q - home) deg about the line (origin_mm, axis) for
revolute joints, a translation by (q - home) mm along axis for prismatic joints, nothing for fixed ones; the motion
follows the parent, so child(pose) = D_parent(pose) M(q - home) child(home) with D_parent = parent(pose) x
parent(home)^-1 (forward kinematics from the roots of the joint tree). Couplings substitute driven joints:
q_driven = ratio x q_driver + offset (joint units), so the graph stays a tree.

Part models are not stored inside the assembly: `part_model(name)` returns a model attached in memory
(`with_parts`, as asm.create does; `evolve` copies keep them) or loads it by `<source name>@<hash>` from the
workspace the assembly was loaded from (`bind_workspace`, which Workspace.load_object calls), else from the current
workspace (E_MODEL_LOAD when neither has it).
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import Model, atomic_write_bytes, canonical_json, register_model_kind
from cad_for_ai.kernel.trace import note

__all__ = ["AsmModel", "Coupling", "Joint", "PartRef"]

_PART_RE = re.compile(r"[a-z][a-z0-9_]*")
_FIX_TREE = "every part has at most one parent joint and the joints form a tree"


def _placed_bounds(part: Any, frame: np.ndarray) -> np.ndarray:
    """Bounds of the placed geometry. Rotating a local box also rotates its empty corners."""
    rotation, offset = frame[:3, :3], frame[:3, 3]
    if np.array_equal(rotation, np.eye(3)):
        return np.asarray(part.bbox(), dtype=float) + offset
    if part.kind == "mesh":
        placed = part.manifold.transform(np.ascontiguousarray(frame[:3]))
        return np.asarray(placed.bounding_box(), dtype=float).reshape(2, 3)
    if part.kind == "brep":
        from cad_for_ai.kernel.brep import _bbox, placed_shape

        return np.asarray(_bbox(placed_shape(part.solid(), frame)))
    if part.kind == "surface":
        points = part.verts
    elif part.kind == "pointcloud":
        points = part.points
    else:
        # Keep a conservative box for other representations supplied by extensions.
        points = list(itertools.product(*zip(*part.bbox())))
    if not len(points):
        raise CadError("E_GEOM_EMPTY", "the assembly part has no points", "load a non-empty part")
    # Keep temporary storage bounded even for a large imported scan.
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for start in range(0, len(points), 65536):
        placed = np.asarray(points[start : start + 65536], dtype=float) @ rotation.T
        low = np.minimum(low, placed.min(axis=0))
        high = np.maximum(high, placed.max(axis=0))
    return np.stack((low, high)) + offset


@dataclass(frozen=True)
class Joint:
    """A joint between a parent and a child part. Dict form used by asm.create: name kind parent child origin_mm
    axis, and range_deg/home_deg (revolute) or range_mm/home_mm (prismatic)."""

    name: str
    kind: Literal["fixed", "revolute", "prismatic", "cylindrical", "ball", "planar"]
    parent: str
    child: str
    origin_mm: Vec3
    axis: Vec3 = (0.0, 0.0, 1.0)
    range: tuple[float, float] | None = None  # joint units: deg (revolute) or mm (prismatic)
    home: float = 0.0  # joint units
    x_axis: Vec3 | None = None  # optional local X of a multi-axis frame
    homes: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        kinds = ("fixed", "revolute", "prismatic", "cylindrical", "ball", "planar")
        if self.kind not in kinds:
            raise CadError(
                "E_PARAM_RANGE",
                f"joint {self.name!r}: unknown kind {self.kind!r}",
                "choose a supported joint kind",
                param="kind",
                allowed=kinds,
            )
        axis = np.asarray(self.axis, dtype=float)
        norm = float(np.linalg.norm(axis))
        if axis.shape != (3,) or not math.isfinite(norm) or not norm > 0:
            raise CadError("E_PARAM_RANGE", f"joint {self.name!r}: the axis has no length", "pass a direction")
        # A saved unit axis can have norm 1 ± a rounding error. Dividing by that
        # norm a second time changes the component bits and the revision hash.
        unit = axis if abs(norm - 1.0) <= 4 * math.ulp(1.0) else axis / norm
        object.__setattr__(self, "axis", _t3(unit))
        object.__setattr__(self, "origin_mm", _t3(self.origin_mm))
        if self.kind in ("cylindrical", "ball", "planar"):
            if self.range is not None or self.home:
                raise CadError(
                    "E_PARAM_RANGE", "a multi-axis joint has separate coordinates", "use pose keys for each coordinate"
                )
            reference = (1.0, 0.0, 0.0) if abs(unit[0]) < 0.99 else (0.0, 1.0, 0.0)
            x = np.asarray(self.x_axis if self.x_axis is not None else reference, dtype=float)
            if x.shape != (3,) or not np.isfinite(x).all():
                raise CadError("E_MODEL_INVALID", "invalid joint frame", "supply finite three-dimensional axes")
            if abs(x @ unit) > 1e-14:
                x = x - (x @ unit) * unit
            length = float(np.linalg.norm(x))
            if not length > 1e-12:
                raise CadError("E_MODEL_INVALID", "parallel joint frame axes", "choose a transverse X axis")
            if abs(length - 1.0) > 4 * math.ulp(1.0):
                x = x / length
            object.__setattr__(self, "x_axis", _t3(x))
            n = 2 if self.kind == "cylindrical" else 3
            homes = tuple(map(float, self.homes)) if self.homes else (0.0,) * n
            if len(homes) != n or not all(math.isfinite(q) for q in homes):
                raise CadError("E_MODEL_INVALID", "invalid joint coordinates", "set one finite value for each axis")
            object.__setattr__(self, "homes", homes)
        elif self.homes or self.x_axis is not None:
            raise CadError("E_MODEL_INVALID", "extra axes on a scalar joint", "use a scalar home value")
        if self.range is not None:
            lo, hi = (float(v) for v in self.range)
            if lo > hi:
                raise CadError("E_PARAM_RANGE", f"joint {self.name!r}: range min > max", "pass [min, max]")
            object.__setattr__(self, "range", (lo, hi))
        object.__setattr__(self, "home", float(self.home))

    @property
    def unit(self) -> str:
        """The joint's unit: deg (revolute), mm (prismatic), "" (fixed)."""
        return {"revolute": "deg", "prismatic": "mm"}.get(self.kind, "")

    def coordinates(self) -> tuple[Joint, ...]:
        """Scalar axes in product order, without introducing fictitious parts in the assembly."""
        if not self.homes:
            return (self,)
        assert self.x_axis is not None
        x, y, z = self.x_axis, _t3(np.cross(self.axis, self.x_axis)), self.axis
        if self.kind == "ball":
            axes = (("rx", x), ("ry", y), ("rz", z))
        elif self.kind == "planar":
            axes = (("x", x), ("y", y), ("rz", z))
        else:
            axes = (("z", z), ("rz", z))
        return tuple(
            Joint(
                f"{self.name}.{key}",
                "revolute" if key.startswith("r") else "prismatic",
                self.parent,
                self.child,
                self.origin_mm,
                direction,
                home=home,
            )
            for (key, direction), home in zip(axes, self.homes)
        )

    def displacement(self, values: Mapping[str, float]) -> np.ndarray:
        """The absolute product at q relative to the product at home. Rotation order matters."""
        if not self.homes:
            return self.motion(values[self.name] - self.home)
        moved = np.eye(4)
        home = np.eye(4)
        for axis in self.coordinates():
            moved = moved @ axis.motion(values[axis.name])
            home = home @ axis.motion(axis.home)
        return moved @ np.linalg.inv(home)

    def to_dict(self) -> dict[str, Any]:
        """The asm.create dict form."""
        out: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "parent": self.parent,
            "child": self.child,
            "origin_mm": list(self.origin_mm),
            "axis": list(self.axis),
        }
        if self.unit:
            if self.range is not None:
                out[f"range_{self.unit}"] = list(self.range)
            out[f"home_{self.unit}"] = self.home
        if self.homes:
            out["homes"] = list(self.homes)
            out["x_axis"] = list(self.x_axis or ())
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Joint:
        """Read the asm.create dict form (range_deg/home_deg or range_mm/home_mm)."""
        kind = str(d.get("kind", "fixed"))
        unit = {"revolute": "deg", "prismatic": "mm"}.get(kind, "")
        rng = d.get(f"range_{unit}") if unit else None
        if rng is None:
            rng = d.get("range")
        home = d.get(f"home_{unit}", d.get("home", 0.0)) if unit else 0.0
        return cls(
            name=str(d["name"]),
            kind=kind,  # type: ignore[arg-type]
            parent=str(d["parent"]),
            child=str(d["child"]),
            origin_mm=tuple(d.get("origin_mm", (0.0, 0.0, 0.0))),  # type: ignore[arg-type]
            axis=tuple(d.get("axis", (0.0, 0.0, 1.0))),  # type: ignore[arg-type]
            range=None if rng is None else (float(rng[0]), float(rng[1])),
            home=float(home),
            homes=tuple(d.get("homes", ())),
            x_axis=tuple(d["x_axis"]) if "x_axis" in d else None,
        )

    def motion(self, delta: float) -> np.ndarray:
        """The 4x4 motion of the child relative to the parent for a joint value `delta` away from home."""
        m = np.eye(4)
        if self.kind == "revolute":
            rot = _rotation(np.asarray(self.axis), math.radians(delta))
            o = np.asarray(self.origin_mm)
            m[:3, :3] = rot
            m[:3, 3] = o - rot @ o
        elif self.kind == "prismatic":
            m[:3, 3] = delta * np.asarray(self.axis)
        return m


@dataclass(frozen=True)
class Coupling:
    """A coupled joint pair: driven = ratio x driver + offset in joint units (gear pair: -z1/z2; rack and pinion:
    mm per deg = pi m z / 360)."""

    driver: str
    driven: str
    ratio: float
    offset: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """{"driver", "driven", "ratio", "offset"}."""
        return {"driver": self.driver, "driven": self.driven, "ratio": self.ratio, "offset": self.offset}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Coupling:
        """Inverse of to_dict."""
        # Preserve numeric literals in old content-addressed assemblies. An
        # integer and its float equivalent have different canonical JSON.
        ratio, offset = d["ratio"], d.get("offset", 0.0)
        return cls(
            str(d["driver"]),
            str(d["driven"]),
            ratio if type(ratio) is int else float(ratio),
            offset if type(offset) is int else float(offset),
        )


@dataclass(frozen=True)
class PartRef:
    """A part of an assembly by content address."""

    hash: str  # content address of the part model; gc keeps it while the asm is kept
    source: str  # "lid@v3", for display
    material: str | None = None  # ProfileRef ("material:al6061")

    def to_dict(self) -> dict[str, Any]:
        """{"hash", "source", "material"} (material omitted when None)."""
        out: dict[str, Any] = {"hash": self.hash, "source": self.source}
        if self.material is not None:
            out["material"] = self.material
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> PartRef:
        """Inverse of to_dict."""
        return cls(str(d["hash"]), str(d.get("source", "")), d.get("material"))


@dataclass(frozen=True, eq=False, kw_only=True)
class AsmModel(Model):
    """An assembly: named parts, home placements, a joint tree and couplings."""

    kind = "asm"
    parts: Mapping[str, PartRef]  # part name [a-z][a-z0-9_]* -> part
    placements: Mapping[str, np.ndarray] = field(
        default_factory=lambda: MappingProxyType({})
    )  # part -> 4x4 at home pose (identity when absent)
    joints: tuple[Joint, ...] = ()
    couplings: tuple[Coupling, ...] = ()  # the joint graph stays a tree; driven joints are substituted

    def __post_init__(self) -> None:
        super().__post_init__()
        parts = {str(k): (v if isinstance(v, PartRef) else PartRef.from_dict(v)) for k, v in dict(self.parts).items()}
        bad = [k for k in parts if not _PART_RE.fullmatch(k)]
        if bad:
            raise CadError("E_MODEL_INVALID", f"part names must match [a-z][a-z0-9_]*: {bad[:3]}", "rename the parts")
        placements: dict[str, np.ndarray] = {}
        for name in parts:
            m = np.asarray(dict(self.placements).get(name, np.eye(4)), dtype=float)
            if m.shape == (3, 4):
                m = np.vstack([m, [0.0, 0.0, 0.0, 1.0]])
            if m.shape != (4, 4):
                raise CadError("E_MODEL_INVALID", f"placement of {name!r} is not 4x4", "pass a 4x4 matrix")
            m = m.copy()
            m.setflags(write=False)
            placements[name] = m
        extra = sorted(set(dict(self.placements)) - set(parts))
        if extra:
            raise CadError("E_MODEL_INVALID", f"placements for unknown parts {extra}", "place only listed parts")
        joints = tuple(j if isinstance(j, Joint) else Joint.from_dict(j) for j in self.joints)
        couplings = tuple(c if isinstance(c, Coupling) else Coupling.from_dict(c) for c in self.couplings)
        object.__setattr__(self, "parts", MappingProxyType(parts))
        object.__setattr__(self, "placements", MappingProxyType(placements))
        object.__setattr__(self, "joints", joints)
        object.__setattr__(self, "couplings", couplings)
        object.__setattr__(self, "_c", {"models": {}})
        self._check_tree()

    def _check_tree(self) -> None:
        names = [j.name for j in self.joints]
        dup = sorted({n for n in names if names.count(n) > 1})
        problems = []
        if dup:
            problems.append(f"duplicate joint names {dup}")
        coordinates = self.coordinate_joints()
        if len({c.name for c in coordinates}) != len(coordinates) or any(
            j.homes and j.name in {c.name for c in coordinates} for j in self.joints
        ):
            problems.append("joint coordinate names must be unique")
        children: dict[str, str] = {}
        for j in self.joints:
            for part in (j.parent, j.child):
                if part not in self.parts:
                    problems.append(f"joint {j.name!r} names unknown part {part!r}")
            if j.child in children:
                problems.append(f"part {j.child!r} has two parent joints ({children[j.child]}, {j.name})")
            children[j.child] = j.name
            if j.parent == j.child:
                problems.append(f"joint {j.name!r} joins {j.child!r} to itself")
        by_name = {j.name: j for j in coordinates}
        driven: dict[str, str] = {}
        for c in self.couplings:
            for jn in (c.driver, c.driven):
                if jn not in by_name:
                    problems.append(f"coupling names unknown joint {jn!r}")
            if c.driven in driven:
                problems.append(f"joint {c.driven!r} is driven twice")
            driven[c.driven] = c.driver
        if problems:
            raise CadError("E_MODEL_INVALID", "; ".join(problems), _FIX_TREE)
        # cycles in the joint tree and in the couplings
        parent_of = {j.child: j.parent for j in self.joints}
        for part in self.parts:
            seen = {part}
            p = part
            while p in parent_of:
                p = parent_of[p]
                if p in seen:
                    raise CadError("E_MODEL_INVALID", f"the joints form a loop through {p!r}", _FIX_TREE)
                seen.add(p)
        for start in driven:
            seen = {start}
            j = start
            while j in driven:
                j = driven[j]
                if j in seen:
                    raise CadError("E_MODEL_INVALID", f"couplings form a loop through {j!r}", "break the loop")
                seen.add(j)

    # --- kinematics ----------------------------------------------------------------------------------------------

    def coordinate_joints(self) -> tuple[Joint, ...]:
        """Ordered angular and linear pose keys, including each axis of a compound joint."""
        return tuple(axis for joint in self.joints for axis in joint.coordinates())

    def joint_values(self, values: Mapping[str, float | str] | None = None) -> dict[str, float]:
        """Every joint's value in its unit: given values (numbers or unit strings, checked against the joint's
        kind), homes elsewhere, couplings substituted."""
        values = dict(values or {})
        by_name = {j.name: j for j in self.coordinate_joints()}
        unknown = sorted(k for k in values if k not in by_name)
        if unknown:
            import difflib

            raise CadError(
                "E_PARAM_UNKNOWN",
                f"no joint {unknown[0]!r} in this assembly",
                "use the joint names listed in allowed",
                param="pose",
                allowed=sorted(by_name),
                did_you_mean=difflib.get_close_matches(unknown[0], sorted(by_name), n=3, cutoff=0.6),
            )
        driven = {c.driven: c for c in self.couplings}
        given: dict[str, float] = {}
        for name, raw in values.items():
            j = by_name[name]
            if name in driven:
                raise CadError(
                    "E_PARAM_CONFLICT",
                    f"joint {name!r} is driven by {driven[name].driver!r} through a coupling",
                    f"set {driven[name].driver!r} instead",
                    param="pose",
                )
            if j.kind == "fixed":
                raise CadError("E_PARAM_RANGE", f"joint {name!r} is fixed and takes no value", "drop it", param="pose")
            q = _joint_value(raw, j)
            given[name] = q
        out: dict[str, float] = {}

        def value(name: str) -> float:
            if name in out:
                return out[name]
            j = by_name[name]
            c = driven.get(name)
            q = c.ratio * value(c.driver) + c.offset if c else given.get(name, j.home)
            if not math.isfinite(q):
                raise CadError(
                    "E_PARAM_RANGE", f"joint {name!r} has a non-finite value", "use finite values", param="pose"
                )
            if j.range is not None and not (j.range[0] - 1e-9 <= q <= j.range[1] + 1e-9):
                raise CadError(
                    "E_PARAM_RANGE",
                    f"joint {name!r} value {q:g} {j.unit} lies outside its range {list(j.range)}",
                    "pass a value within allowed",
                    param="pose",
                    allowed=list(j.range),
                )
            out[name] = q
            return q

        for j in by_name.values():
            value(j.name)
        return out

    def pose(self, values: Mapping[str, float | str]) -> dict[str, np.ndarray]:
        """Part -> 4x4 placement at a pose: forward kinematics on the joint tree; unit strings checked against each
        joint's kind (E_UNIT_DIMENSION); couplings applied; a value given for a driven joint -> E_PARAM_CONFLICT."""
        q = self.joint_values(values)
        parent_joint = {j.child: j for j in self.joints}
        out: dict[str, np.ndarray] = {}

        def place(part: str) -> np.ndarray:
            got = out.get(part)
            if got is not None:
                return got
            home = np.asarray(self.placements[part])
            j = parent_joint.get(part)
            if j is None:
                m = home.copy()
            else:
                parent_now = place(j.parent)
                disp = parent_now @ np.linalg.inv(np.asarray(self.placements[j.parent]))
                m = disp @ j.displacement(q) @ home
            out[part] = m
            return m

        for part in self.parts:
            place(part)
        return {k: out[k] for k in sorted(out)}

    # --- parts ---------------------------------------------------------------------------------------------------

    def with_parts(self, models: Mapping[str, Model]) -> AsmModel:
        """Attach the part models in memory (asm.create does); returns self. Attached models stay attached in every
        copy evolve() makes while the part keeps its PartRef."""
        unknown = sorted(set(models) - set(self.parts))
        if unknown:
            raise CadError("E_REF_NOT_FOUND", f"no parts {unknown}", "attach models of listed parts only")
        self._c["models"].update(models)
        return self

    def evolve(self, **changes: Any) -> AsmModel:
        """A changed copy that keeps the attached part models (with_parts) of the parts whose PartRef is unchanged,
        so kernel.carry and other copies can still place and select the parts, and the bound workspace."""
        out: AsmModel = dataclasses.replace(self, **changes)
        for name, model in self._c["models"].items():
            if out.parts.get(name) == self.parts.get(name):
                out._c["models"][name] = model
        if self._c.get("workspace") is not None:
            out._c["workspace"] = self._c["workspace"]
        note(out, (self, None))
        return out

    def bind_workspace(self, workspace: Any) -> AsmModel:
        """Remember the Workspace this assembly was loaded from (Workspace.load_object calls it), so part_model
        loads the parts there even outside a call or from another workspace's result; returns self."""
        self._c["workspace"] = workspace
        return self

    def part_model(self, name: str) -> Model:
        """The model of part `name`: attached in memory, else loaded by "<source name>@<hash>" from the workspace
        the assembly was loaded from, else from the current workspace (E_MODEL_LOAD when neither has it)."""
        if name not in self.parts:
            import difflib

            raise CadError(
                "E_REF_NOT_FOUND",
                f"no part {name!r} in this assembly",
                "use a part listed in allowed",
                allowed=sorted(self.parts),
                did_you_mean=difflib.get_close_matches(name, sorted(self.parts), n=3, cutoff=0.6),
            )
        got = self._c["models"].get(name)
        if got is not None:
            return got
        ref = self.parts[name]
        base = ref.source.split("@", 1)[0] or name
        try:
            ws = self._c.get("workspace")
            if ws is None:
                from cad_for_ai.core.workspace import Workspace

                ws = Workspace.find()
            model = ws.load(f"{base}@{ref.hash}")
        except (NotImplementedError, CadError) as exc:
            if isinstance(exc, CadError) and exc.code not in ("E_REF_NOT_FOUND", "E_REF_STALE", "E_MODEL_LOAD"):
                raise
            raise CadError(
                "E_MODEL_LOAD",
                f"part {name!r} ({ref.source}) is not attached and the workspace cannot load {base}@{ref.hash[:8]}",
                "attach the part models with with_parts, or save the part models in this workspace",
            ) from exc
        self._c["models"][name] = model
        return model

    # --- storage -------------------------------------------------------------------------------------------------

    def _record(self) -> dict[str, Any]:
        return {
            "parts": {k: self.parts[k].to_dict() for k in sorted(self.parts)},
            "placements": {k: np.asarray(self.placements[k]).tolist() for k in sorted(self.placements)},
            "joints": [j.to_dict() for j in self.joints],
            "couplings": [c.to_dict() for c in self.couplings],
        }

    def version_hash(self) -> str:
        """sha256 over the canonical JSON (parts by hash) + names + tags + intents + meta."""
        h = self._c.get("hash")
        if h is None:
            h = self.hash_with(canonical_json(self._record()))
            self._c["hash"] = h
        return h

    def bbox(self, values: Mapping[str, float | str] | None = None) -> tuple[Vec3, Vec3]:
        """World bounds in mm of the parts at home or at the supplied joint values."""
        placed = self.pose(values or {})
        if not placed:
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        boxes = np.stack([_placed_bounds(self.part_model(name), frame) for name, frame in placed.items()])
        return _t3(boxes[:, 0].min(axis=0)), _t3(boxes[:, 1].max(axis=0))

    def save(self, stem: Path) -> list[Path]:
        """<stem>.json + <stem>.meta.json, atomic."""
        stem = Path(stem)
        data = json.dumps(self._record(), sort_keys=True, indent=1, ensure_ascii=True).encode("ascii")
        path = atomic_write_bytes(stem.with_name(stem.name + ".json"), data)
        return [path, self.write_meta(stem)]

    @classmethod
    def load(cls, stem: Path) -> AsmModel:
        """Read an assembly written by save()."""
        from cad_for_ai.kernel.sketch import _read_json

        stem = Path(stem)
        record = cls.read_meta(stem)
        data = _read_json(stem.with_name(stem.name + ".json"))
        return cls(
            parts={k: PartRef.from_dict(v) for k, v in data.get("parts", {}).items()},
            placements={k: np.asarray(v, dtype=float) for k, v in data.get("placements", {}).items()},
            joints=tuple(Joint.from_dict(j) for j in data.get("joints", [])),
            couplings=tuple(Coupling.from_dict(c) for c in data.get("couplings", [])),
            **cls.base_fields(record),
        )


def _joint_value(raw: float | str, joint: Joint) -> float:
    """A joint value in the joint's unit: numbers as given, strings converted (E_UNIT_DIMENSION for another
    dimension)."""
    if isinstance(raw, bool):
        raise CadError("E_PARAM_TYPE", f"joint {joint.name!r} needs a number", "pass a number", param="pose")
    if isinstance(raw, (int, float)):
        return float(raw)
    from cad_for_ai.core.units import convert

    value, _note = convert(str(raw), joint.unit)
    return float(value)


def _rotation(axis: np.ndarray, angle: float) -> np.ndarray:
    """Rodrigues rotation matrix about a unit axis."""
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    t = 1.0 - c
    return np.array(
        [
            [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
        ]
    )


def _t3(v: Any) -> Vec3:
    a, b, c = (float(x) + 0.0 for x in np.asarray(v, dtype=float))
    return (a, b, c)


register_model_kind("asm", AsmModel, ext="json")
