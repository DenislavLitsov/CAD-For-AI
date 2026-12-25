"""Entity names (sections 2.6 and 4.10.2): "feature.role[key]~k" face names, the per-version name table,
byte-wise sorted edge names, and fingerprint re-matching for models without history.

Re-matching cost, with L = the bounding-box diagonal of the new version: type mismatch -> infinite;
c_area = |A1 - A2| / max(A1, A2); c_pos = |C1 - C2| / L; c_dir = 1 - |d1 . d2| for axes, (1 - d1 . d2) / 2 for
plane normals, 0 without a direction; c_rad = |r1 - r2| / max(r1, r2), 0 without a radius;
cost = 0.4 c_pos + 0.3 c_area + 0.2 c_dir + 0.1 c_rad; confidence = 1 - cost; pairs with confidence >= 0.9 inherit
the name (scipy linear_sum_assignment over finite costs), others get new names. Never rebind silently.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3

__all__ = [
    "REMATCH_WEIGHTS",
    "Fingerprint",
    "Name",
    "NameTable",
    "edge_name",
    "fingerprint_cost",
    "is_name",
    "piece_base",
    "rematch",
    "sort_names",
]

# Weights of the re-matching cost (section 2.6).
REMATCH_WEIGHTS: Mapping[str, float] = MappingProxyType({"pos": 0.4, "area": 0.3, "dir": 0.2, "rad": 0.1})

_UNTURNED = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
_WORD_RE = re.compile(r"[a-z][a-z0-9_]*")
_FIX_NAME = "write names as feature.role[key]~k: feature and role match [a-z][a-z0-9_]*, k >= 1"


def _syntax(s: str, col: int, what: str) -> CadError:
    """E_REF_SYNTAX with the 1-based column of the problem."""
    return CadError("E_REF_SYNTAX", f"bad entity name {s!r}: {what} at column {col}", _FIX_NAME)


@dataclass(frozen=True, order=True)
class Name:
    """A face name: feature and role match [a-z][a-z0-9_]*; key may hold brackets ("plate.side[e]^plate.side[n]");
    split is the ~k piece number (from 1, by area-weighted centroid x, then y, then z, when an edit makes, adds or
    removes a piece; edits that leave the pieces alone and moves, turns and mirrors keep the numbers)."""

    feature: str
    role: str
    key: str | None = None
    split: int | None = None

    def __post_init__(self) -> None:
        problems = []
        if not _WORD_RE.fullmatch(self.feature):
            problems.append(f"feature {self.feature!r} does not match [a-z][a-z0-9_]*")
        if not _WORD_RE.fullmatch(self.role):
            problems.append(f"role {self.role!r} does not match [a-z][a-z0-9_]*")
        if self.key is not None and (self.key == "" or not _balanced(self.key)):
            problems.append(f"key {self.key!r} must be non-empty text with balanced brackets")
        if self.split is not None and (isinstance(self.split, bool) or int(self.split) != self.split or self.split < 1):
            problems.append(f"split {self.split!r} must be an integer >= 1")
        if problems:
            raise CadError("E_REF_SYNTAX", "bad entity name: " + "; ".join(problems), _FIX_NAME)

    def __str__(self) -> str:
        """The text form, e.g. "plate.side[n]~2"."""
        text = f"{self.feature}.{self.role}"
        if self.key is not None:
            text += f"[{self.key}]"
        if self.split is not None:
            text += f"~{self.split}"
        return text

    @property
    def base(self) -> Name:
        """The same name without the ~k piece number."""
        return Name(self.feature, self.role, self.key) if self.split is not None else self

    @staticmethod
    def parse(s: str) -> Name:
        """Parse "feature.role[key]~k"; E_REF_SYNTAX with the column."""
        if not isinstance(s, str):
            raise CadError("E_REF_SYNTAX", f"bad entity name {s!r}: not a string", _FIX_NAME)
        m = _WORD_RE.match(s)
        if m is None:
            raise _syntax(s, 1, "expected a feature id [a-z][a-z0-9_]*")
        feature = m.group(0)
        i = m.end()
        if i >= len(s) or s[i] != ".":
            raise _syntax(s, i + 1, "expected '.' after the feature")
        i += 1
        m = _WORD_RE.match(s, i)
        if m is None:
            raise _syntax(s, i + 1, "expected a role [a-z][a-z0-9_]*")
        role = m.group(0)
        i = m.end()
        key: str | None = None
        if i < len(s) and s[i] == "[":
            depth = 0
            start = i + 1
            j = i
            while j < len(s):
                if s[j] == "[":
                    depth += 1
                elif s[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= len(s):
                raise _syntax(s, i + 1, "unbalanced '['")
            key = s[start:j]
            if key == "":
                raise _syntax(s, j + 1, "empty key")
            i = j + 1
        split: int | None = None
        if i < len(s) and s[i] == "~":
            j = i + 1
            while j < len(s) and s[j].isdigit() and s[j].isascii():
                j += 1
            if j == i + 1:
                raise _syntax(s, i + 2, "expected the piece number after '~'")
            split = int(s[i + 1 : j])
            if split < 1:
                raise _syntax(s, i + 2, "piece numbers start at 1")
            i = j
        if i != len(s):
            raise _syntax(s, i + 1, f"unexpected {s[i]!r}")
        return Name(feature, role, key, split)


def _balanced(text: str) -> bool:
    depth = 0
    for ch in text:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def piece_base(name: str) -> str:
    """A face name without its ~k piece number."""
    base, sep, k = name.rpartition("~")
    return base if sep and k.isdigit() and not base.endswith("~") else name


def is_name(s: str) -> bool:
    """True when `s` parses as a face name (Name.parse would succeed)."""
    try:
        Name.parse(s)
    except CadError:
        return False
    return True


def _byte_key(s: str) -> bytes:
    return s.encode("utf-8")


def sort_names(names: Iterable[str]) -> list[str]:
    """Names sorted byte-wise (the order of edge and vertex operands, of NameTable.names() and of every listing)."""
    return sorted(names, key=_byte_key)


def edge_name(faces: Sequence[str], *, free: bool = False, k: int | None = None) -> str:
    """Byte-wise sorted face names joined with "^" (+ "^free", + "~~k"); seams repeat the face (2.6).

    Two faces name an edge, three a vertex; a free edge (one adjacent face) is "<face>^free"; `k` (from 1) numbers
    several entities that share the same faces, by midpoint x, then y, then z (the caller orders them by
    NameTable.place)."""
    if isinstance(faces, str):
        raise TypeError("edge_name takes a sequence of face names, not one string")
    parts = [str(f) for f in faces]
    if not parts:
        raise ValueError("edge_name needs at least one face name")
    if any(p == "" for p in parts):
        raise ValueError("edge_name: empty face name")
    text = "^".join(sort_names(parts))
    if free:
        text += "^free"
    if k is not None:
        if isinstance(k, bool) or int(k) != k or k < 1:
            raise ValueError(f"edge_name: k must be an integer >= 1, not {k!r}")
        text += f"~~{int(k)}"
    return text


class NameTable:
    """Entity names <-> kernel ids for one model version. mesh/surface: uint32 label ids (0 = unnamed);
    brep: face index in TopExp map order. Edge and vertex names are derived from adjacent faces (2.6).
    NameTable() is an empty table.

    Several ids may share one name (labels merged by a boolean, or the faces of a split name before ~k numbering);
    an id has at most one name. Free edges (sheet shells, open surfaces) keep their own names in a separate edge
    map (add_edge / edge_name / edge_ids). Build the table before constructing a model: models never change it.

    Edges and vertices that share their faces are numbered by position every time they are listed. `turn` is the
    turn or mirror (3x3, row by row; None: none) the model went through since its last edit: `place` reads positions
    as they were before it, so that a turned model keeps its a^b~~k names.
    """

    __slots__ = ("_by_id", "_edges", "_materials", "turn")

    def __init__(
        self,
        entries: Mapping[int, str] | Iterable[tuple[int, str]] | None = None,
        *,
        materials: Mapping[int, int] | None = None,
        edges: Mapping[int, str] | None = None,
        turn: Sequence[float] | None = None,
    ) -> None:
        self._by_id: dict[int, str] = {}
        self._materials: dict[int, int] = {}
        self._edges: dict[int, str] = {}
        self.turn: tuple[float, ...] | None = None if turn is None else tuple(float(c) for c in turn)
        if self.turn is not None and len(self.turn) != 9:
            raise ValueError(f"turn is a 3x3 matrix, not {len(self.turn)} numbers")
        items = entries.items() if isinstance(entries, Mapping) else (entries or ())
        for id_, name in items:
            self._by_id[_check_id(id_)] = _check_name(name)
        for id_, mat in (materials or {}).items():
            self._materials[_check_id(id_)] = _check_material(mat)
        for id_, name in (edges or {}).items():
            self._edges[_check_id(id_)] = _check_edge_name(name)

    # --- faces -------------------------------------------------------------------------------------------------

    def names(self) -> list[str]:
        """Every face name in the table, sorted byte-wise."""
        return sort_names(set(self._by_id.values()))

    def ids(self, name: str) -> list[int]:
        """Kernel ids of an exact name, or of every ~k piece of a bare name (sorted)."""
        name = str(name)
        prefix = name + "~"
        out = []
        for id_, n in self._by_id.items():
            if n == name or (n.startswith(prefix) and n[len(prefix) :].isdigit()):
                out.append(id_)
        return sorted(out)

    def name(self, id: int) -> str | None:
        """The name of a kernel id, or None when unnamed."""
        return self._by_id.get(int(id))

    def add(self, name: Name | str, ids: Iterable[int], *, material: int | None = None) -> None:
        """Name the given kernel ids (an id that had another name is renamed); mesh/surface assets may attach a
        material index per label."""
        text = _check_name(name)
        mat = None if material is None else _check_material(material)
        for id_ in ids:
            i = _check_id(id_)
            self._by_id[i] = text
            if mat is not None:
                self._materials[i] = mat

    def material(self, id: int) -> int | None:
        """mesh/surface assets: the material index of a label."""
        return self._materials.get(int(id))

    def set_material(self, ids: Iterable[int], material: int | None) -> None:
        """Attach (or with None remove) a material index for the given labels."""
        for id_ in ids:
            i = _check_id(id_)
            if material is None:
                self._materials.pop(i, None)
            else:
                self._materials[i] = _check_material(material)

    def next_label(self) -> int:
        """mesh only: the next free label id (labels start at 1; 0 means unnamed)."""
        used = list(self._by_id) + list(self._materials)
        return max(used, default=0) + 1

    def offset(self, delta: int) -> NameTable:
        """mesh only: a copy with every label id shifted by `delta` (before merging two meshes)."""
        delta = int(delta)
        return NameTable(
            {i + delta: n for i, n in self._by_id.items()},
            materials={i + delta: m for i, m in self._materials.items()},
            edges=dict(self._edges),
            turn=self.turn,
        )

    def remap(self, mapping: Mapping[int, int]) -> NameTable:
        """A copy whose ids are replaced through `mapping` (ids not in it are kept; ids mapped to 0 are dropped)."""
        out = NameTable(turn=self.turn)
        for i, n in self._by_id.items():
            j = int(mapping.get(i, i))
            if j:
                out._by_id[j] = n
        for i, m in self._materials.items():
            j = int(mapping.get(i, i))
            if j:
                out._materials[j] = m
        out._edges = dict(self._edges)
        return out

    def subset(self, ids: Iterable[int]) -> NameTable:
        """A copy restricted to the given ids (faces and materials); edge names are kept."""
        keep = {int(i) for i in ids}
        return NameTable(
            {i: n for i, n in self._by_id.items() if i in keep},
            materials={i: m for i, m in self._materials.items() if i in keep},
            edges=dict(self._edges),
            turn=self.turn,
        )

    def merge(self, other: NameTable) -> NameTable:
        """A table holding both. Colliding ids must be offset first: an id named differently in the two tables
        raises ValueError. A name present in both keeps the ids of both."""
        out = self.copy()
        for i, n in other._by_id.items():
            mine = out._by_id.get(i)
            if mine is not None and mine != n:
                raise ValueError(f"label id {i} is {mine!r} here and {n!r} in the other table: offset it first")
            out._by_id[i] = n
        for i, m in other._materials.items():
            mine_m = out._materials.get(i)
            if mine_m is not None and mine_m != m:
                raise ValueError(f"label id {i} has material {mine_m} here and {m} in the other table")
            out._materials[i] = m
        for i, n in other._edges.items():
            mine_e = out._edges.get(i)
            if mine_e is not None and mine_e != n:
                raise ValueError(f"edge id {i} is {mine_e!r} here and {n!r} in the other table")
            out._edges[i] = n
        return out

    def copy(self) -> NameTable:
        """An independent copy."""
        return NameTable(dict(self._by_id), materials=dict(self._materials), edges=dict(self._edges), turn=self.turn)

    def items(self) -> list[tuple[int, str]]:
        """(id, name) pairs sorted by id."""
        return sorted(self._by_id.items())

    def materials(self) -> dict[int, int]:
        """label -> material index."""
        return dict(sorted(self._materials.items()))

    def features(self) -> list[str]:
        """The distinct feature ids of the face names (sorted): Ctx feature numbering reads them."""
        return sorted({n.split(".", 1)[0] for n in self._by_id.values()})

    # --- free edges ----------------------------------------------------------------------------------------------

    def add_edge(self, name: str, ids: Iterable[int]) -> None:
        """Name free edges (one adjacent face): sheet.base "<feature>.edge[<sketch edge id>]", sheet.flange
        "<feature>.edge[tip]"; ids are edge ids of the model's edge order."""
        text = _check_edge_name(name)
        for id_ in ids:
            self._edges[_check_id(id_)] = text

    def edge_name(self, id: int) -> str | None:
        """The stored name of a free edge, or None (other edges are named from their faces)."""
        return self._edges.get(int(id))

    def edge_ids(self, name: str) -> list[int]:
        """Edge ids carrying a stored free-edge name."""
        return sorted(i for i, n in self._edges.items() if n == name)

    def edge_names(self) -> list[str]:
        """Every stored free-edge name, sorted byte-wise."""
        return sort_names(set(self._edges.values()))

    # --- entities that share their faces ---------------------------------------------------------------------------

    def with_turn(self, turn: Sequence[float] | None) -> NameTable:
        """A copy for a model that went through `turn` since its last edit."""
        out = self.copy()
        out.turn = NameTable(turn=turn).turn
        return out

    def turned(self, linear: Sequence[Sequence[float]]) -> NameTable:
        """The table of the model after the linear part (3x3 rows, any uniform scale) of a move: every edge and
        vertex keeps its ~~k number."""
        scale = math.hypot(*(float(row[0]) for row in linear)) or 1.0
        before = self.turn or _UNTURNED
        now = tuple(
            round(sum(float(row[k]) / scale * before[3 * k + j] for k in range(3)), 12) + 0.0
            for row in linear
            for j in range(3)
        )
        return self.with_turn(None if now == _UNTURNED else now)

    def place(self, point: Sequence[float]) -> tuple[float, float, float]:
        """What numbers entities that share their faces: the position x, then y, then z, rounded to 1e-6 mm, read
        as the model stood before `turn`."""
        x, y, z = (float(c) for c in point)
        if self.turn is not None:  # a turn or mirror is undone by its transpose
            t = self.turn
            x, y, z = (t[j] * x + t[3 + j] * y + t[6 + j] * z for j in range(3))
        return round(x, 6) + 0.0, round(y, 6) + 0.0, round(z, 6) + 0.0

    # --- serialisation -------------------------------------------------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        """JSON-safe form, stored in <stem>.meta.json and in sidecars: {"faces": {name: [ids]}, "materials":
        {"<id>": index}, "edges": {name: [ids]}, "turn": [9 numbers]} (empty maps and no turn omitted)."""
        faces: dict[str, list[int]] = {}
        for i, n in sorted(self._by_id.items()):
            faces.setdefault(n, []).append(i)
        out: dict[str, Any] = {"faces": {n: faces[n] for n in sort_names(faces)}}
        if self._materials:
            out["materials"] = {str(i): m for i, m in sorted(self._materials.items())}
        if self._edges:
            edges: dict[str, list[int]] = {}
            for i, n in sorted(self._edges.items()):
                edges.setdefault(n, []).append(i)
            out["edges"] = {n: edges[n] for n in sort_names(edges)}
        if self.turn is not None:
            out["turn"] = list(self.turn)
        return out

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> NameTable:
        """Inverse of to_json."""
        out = cls(turn=d.get("turn"))
        for n, ids in (d.get("faces") or {}).items():
            out.add(n, ids)
        for i, m in (d.get("materials") or {}).items():
            out._materials[_check_id(int(i))] = _check_material(m)
        for n, ids in (d.get("edges") or {}).items():
            out.add_edge(n, ids)
        return out

    # --- protocol ------------------------------------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._by_id)

    def __iter__(self) -> Iterator[int]:
        return iter(sorted(self._by_id))

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and bool(self.ids(name))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, NameTable):
            return NotImplemented
        return (
            self._by_id == other._by_id
            and self._materials == other._materials
            and self._edges == other._edges
            and self.turn == other.turn
        )

    __hash__ = None  # type: ignore[assignment]  # mutable

    def __repr__(self) -> str:
        shown = ", ".join(f"{i}: {n!r}" for i, n in self.items()[:6])
        more = ", ..." if len(self._by_id) > 6 else ""
        return f"NameTable({{{shown}{more}}})"


def _check_id(id_: Any) -> int:
    if isinstance(id_, bool):
        raise TypeError(f"kernel ids are integers >= 0, not {id_!r}")
    i = int(id_)
    if i != id_ or i < 0:
        raise ValueError(f"kernel ids are integers >= 0, not {id_!r}")
    return i


def _check_material(m: Any) -> int:
    if isinstance(m, bool) or int(m) != m or int(m) < 0:
        raise ValueError(f"material indices are integers >= 0, not {m!r}")
    return int(m)


def _check_name(name: Name | str) -> str:
    if isinstance(name, Name):
        return str(name)
    return str(Name.parse(name))


def _check_edge_name(name: str) -> str:
    # Stored free-edge names are entity names of their own ("<feature>.edge[tip]"); "<face>^free" is derived.
    return str(Name.parse(name))


@dataclass(frozen=True)
class Fingerprint:
    """A face fingerprint: surface type, area, area-weighted centroid, direction (plane normal or the axis of a
    cylinder, cone or torus) and radius."""

    type: str
    area_mm2: float
    centroid_mm: Vec3
    dir: Vec3 | None
    dir_kind: Literal["normal", "axis"] | None
    radius_mm: float | None

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form (fingerprint tags store a list of these after "fp:")."""
        return {
            "type": self.type,
            "area_mm2": float(self.area_mm2),
            "centroid_mm": [float(c) for c in self.centroid_mm],
            "dir": None if self.dir is None else [float(c) for c in self.dir],
            "dir_kind": self.dir_kind,
            "radius_mm": None if self.radius_mm is None else float(self.radius_mm),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Fingerprint:
        """Inverse of to_dict."""
        c = d["centroid_mm"]
        v = d.get("dir")
        r = d.get("radius_mm")
        return cls(
            type=str(d["type"]),
            area_mm2=float(d["area_mm2"]),
            centroid_mm=(float(c[0]), float(c[1]), float(c[2])),
            dir=None if v is None else (float(v[0]), float(v[1]), float(v[2])),
            dir_kind=d.get("dir_kind"),
            radius_mm=None if r is None else float(r),
        )


def _rel(a: float, b: float) -> float:
    m = max(abs(a), abs(b))
    return 0.0 if m == 0.0 else abs(a - b) / m


def fingerprint_cost(a: Fingerprint, b: Fingerprint, size_mm: float) -> float:
    """The re-matching cost of section 2.6 between two fingerprints (inf for a type mismatch); confidence is
    1 - cost. size_mm = the bounding-box diagonal of the new version."""
    if a.type != b.type:
        return math.inf
    if not size_mm > 0:
        raise ValueError(f"size_mm must be > 0, not {size_mm!r}")
    c_area = _rel(float(a.area_mm2), float(b.area_mm2))
    c_pos = math.dist(a.centroid_mm, b.centroid_mm) / size_mm
    c_dir = 0.0
    if a.dir is not None and b.dir is not None:
        na = math.sqrt(sum(x * x for x in a.dir))
        nb = math.sqrt(sum(x * x for x in b.dir))
        dot = sum(x * y for x, y in zip(a.dir, b.dir)) / (na * nb) if na > 0 and nb > 0 else 0.0
        dot = max(-1.0, min(1.0, dot))
        axis = a.dir_kind == "axis" or b.dir_kind == "axis"
        c_dir = 1.0 - abs(dot) if axis else (1.0 - dot) / 2.0
    c_rad = 0.0
    if a.radius_mm is not None and b.radius_mm is not None:
        c_rad = _rel(float(a.radius_mm), float(b.radius_mm))
    w = REMATCH_WEIGHTS
    return w["pos"] * c_pos + w["area"] * c_area + w["dir"] * c_dir + w["rad"] * c_rad


def rematch(
    old: Sequence[tuple[str, Fingerprint]],
    new: Sequence[tuple[int, Fingerprint]],
    *,
    size_mm: float,
    min_confidence: float = 0.9,
) -> dict[str, tuple[list[int], float]]:
    """Cost and confidence of 2.6 (size_mm = bbox diagonal of the new version); linear_sum_assignment; returns
    name -> (new ids, confidence) for confidences >= min_confidence.

    Each old row is assigned at most one new face; a name listed several times in `old` (the pieces of a split
    face) collects every new id matched to one of its rows, with the smallest of their confidences. Unmatched
    names are absent: they are never rebound silently."""
    if not old or not new:
        return {}
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    cost = np.array([[fingerprint_cost(fa, fb, size_mm) for _, fb in new] for _, fa in old], dtype=float)
    finite = np.isfinite(cost)
    if not finite.any():
        return {}
    # Infeasible pairs get a cost larger than any feasible assignment, so the solver uses them only when forced.
    big = (float(np.abs(cost[finite]).max()) + 1.0) * (min(len(old), len(new)) + 1)
    rows, cols = linear_sum_assignment(np.where(finite, cost, big))
    out: dict[str, tuple[list[int], float]] = {}
    for r, c in zip(rows.tolist(), cols.tolist()):
        if not finite[r, c]:
            continue
        confidence = 1.0 - float(cost[r, c])
        if confidence < min_confidence - 1e-12:
            continue
        name = old[r][0]
        ids, conf = out.get(name, ([], math.inf))
        out[name] = ([*ids, int(new[c][0])], min(conf, confidence))
    return {name: (sorted(ids), conf) for name, (ids, conf) in out.items()}
