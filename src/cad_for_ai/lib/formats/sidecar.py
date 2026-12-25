"""Records that keep names, tags and intents through files (sections 2.6 and 8.2), and the import conventions every
format module shares: units, feature ids, triangle digests and the restore step.

A record is one JSON object:
    {"cadforai": 1, "kind", "units", "digest", "tris", "labels", "names", "faces", "tags", "intents", "extra"}
- `units`: the unit of the file's coordinates ("mm", "in", ...), so a unitless file written by io.write reads back
  in its own unit;
- `digest`: the geometry digest of what the file holds (`canonical_triangles` for triangle files, the file's sha256
  for STEP/IGES/BREP, the canonical entity digest for DXF/SVG); a mismatch means the file changed after it was
  written;
- `labels`: run-length encoded per-triangle labels ([label, run, label, run, ...]) in the canonical triangle order,
  so readers and exporters that reorder triangles or vertices cannot scramble them;
- `names`: NameTable.to_json(); `faces`: [{"name", "fp"}] face fingerprints for re-matching after an edit (2.6);
- `tags`, `intents`: the model's tags and intents; `extra`: kind-specific data (sketch entity ids, assembly joints);
- `turns`: part -> NameTable.turn, of a STEP assembly whose parts were turned (their names travel in the file).

It travels as Metadata/cadforai.json inside 3MF, as extras.cadforai in glTF, and as a sidecar
<file>.cadforai.json next to STL, OBJ, PLY, OFF, STEP, IGES, BREP, DXF and SVG files. This module imports the
standard library and numpy only at module level.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import Intent, atomic_write_bytes
from cad_for_ai.kernel.names import Fingerprint, Name, NameTable, rematch

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model

__all__ = [
    "MAX_FINGERPRINTS",
    "RECORD_VERSION",
    "SIDECAR_SUFFIX",
    "UNIT_MM",
    "Units",
    "canonical_triangles",
    "check_tags_intents",
    "display_name",
    "feature_of",
    "file_sha256",
    "labels_from_record",
    "read_record_file",
    "record_unit",
    "rematch_names",
    "remove_stale_record",
    "resolve_units",
    "rle_decode",
    "rle_encode",
    "sidecar_path",
    "triangle_fingerprints",
    "triangle_record",
    "warn_assumed",
    "workspace_of",
    "write_record_file",
]

RECORD_VERSION = 1
SIDECAR_SUFFIX = ".cadforai.json"
# Millimetres per unit (2.7: everything inside is mm): the units= values (mm cm m in ft) and every length unit a file
# can declare (DXF $INSUNITS, IGES unit flags, STEP header units, SVG px and pt).
UNIT_MM: dict[str, float] = {
    "angstrom": 1e-7,
    "nm": 1e-6,
    "uin": 2.54e-5,
    "um": 0.001,
    "mil": 0.0254,
    "px": 25.4 / 96.0,
    "pt": 25.4 / 72.0,
    "pica": 25.4 / 6.0,
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "dm": 100.0,
    "ft": 304.8,
    "us_in": 25400.0 / 999.998,
    "us_ft": 304800.0 / 999.998,
    "yd": 914.4,
    "us_yd": 914400.0 / 999.998,
    "m": 1000.0,
    "dam": 1e4,
    "hm": 1e5,
    "km": 1e6,
    "mi": 1609344.0,
    "us_mi": 1609344000.0 / 999.998,
    "gigametre": 1e12,
    "au": 1.495978707e14,
    "light_year": 9.4607304725808e18,
    "parsec": 3.0856775814913673e19,
}
# Face fingerprints stored per record (re-matching builds an old x new cost matrix in Python).
MAX_FINGERPRINTS = 400
_WORD_RE = re.compile(r"[a-z][a-z0-9_]*")
_GENERATED_READ = re.compile(r"read\d+")


# --- units -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Units:
    """How the coordinates of a file were read: their unit, the factor to mm, where the unit came from (param,
    3mf_unit, step_header, iges_header, dxf_insunits, svg_viewbox, gltf_metres, sidecar, embedded, native, assumed)
    and whether it was assumed (W_UNITS_ASSUMED). `overrides`: the unit the file (or its record) names that units=
    replaced; `stale`: the unit of a record that no longer matches the file (not used)."""

    unit: str
    scale: float
    source: str
    assumed: bool = False
    overrides: str | None = None
    stale: str | None = None
    over_scale: float | None = None  # mm per unit the file declares, when it is not UNIT_MM[overrides] (SVG)


def record_unit(record: Mapping[str, Any] | None) -> str | None:
    """The unit a record names, or None."""
    if record is None:
        return None
    unit = record.get("units")
    return str(unit) if isinstance(unit, str) and unit in UNIT_MM else None


def resolve_units(
    param: str | None,
    *,
    declared: str | None = None,
    declared_source: str = "native",
    record: Mapping[str, Any] | None = None,
    record_source: str = "sidecar",
    record_ok: bool = True,
    default: str | None = None,
    ctx: Ctx | None = None,
) -> Units:
    """The units of a file (2.7): units= wins (`overrides` names the unit the file or its record declares when it
    differs); then the unit the file declares; then the unit its record names, when the record still matches the
    file (record_ok); else `default` or settings.unitless_files (mm by default) as an assumption. warn_assumed
    warns for an assumption and for an override."""
    rec = record_unit(record)
    if param:
        known = declared or (rec if record_ok else None)
        over = known if known is not None and _scale(known) != _scale(param) else None
        return Units(param, _scale(param), "param", overrides=over)
    if declared:
        return Units(declared, _scale(declared), declared_source)
    if rec is not None and record_ok:
        return Units(rec, _scale(rec), record_source)
    unit = default or str(getattr(getattr(ctx, "settings", None), "unitless_files", "mm") or "mm")
    if unit not in UNIT_MM:
        unit = "mm"
    stale = rec if rec is not None and not record_ok else None
    return Units(unit, _scale(unit), "assumed", True, stale=stale)


def _scale(unit: str) -> float:
    try:
        return UNIT_MM[unit]
    except KeyError:
        raise CadError(
            "E_UNIT_UNKNOWN",
            f"unknown file unit {unit!r}",
            "use one of mm, cm, m, in, ft",
            param="units",
            allowed=sorted(UNIT_MM),
        ) from None


def warn_assumed(ctx: Ctx | None, name: str, units: Units, *, what: str = "") -> None:
    """W_UNITS_ASSUMED (trust-critical) for a file read in an assumed unit, and for units= replacing the unit the
    file or its record declares (an agent passing units=mm to every read must see that it rescaled the file)."""
    if ctx is None:
        return
    if units.overrides is not None:
        factor = units.scale / (units.over_scale or UNIT_MM.get(units.overrides, units.scale))
        ctx.warn(
            "W_UNITS_ASSUMED",
            f"{name}: units={units.unit} overrides the unit the file declares ({units.overrides}): coordinates scaled "
            f"x{factor:.6g} against the file's own unit (omit units= to use it)",
            units=units.unit,
            declared=units.overrides,
        )
    elif units.assumed:
        stale = f"; its sidecar (unit {units.stale}) no longer matches the file and was not used" if units.stale else ""
        hint = what or "pass units=, or set settings.unitless_files"
        ctx.warn(
            "W_UNITS_ASSUMED",
            f"{name} has no units: read as {units.unit}{stale} ({hint})",
            units=units.unit,
        )


# --- naming ----------------------------------------------------------------------------------------------------------


def feature_of(opts: Mapping[str, Any]) -> str:
    """The feature id of imported faces: opts["feature"] when it is a valid id, else "import" (2.6: imported faces
    are named import.f<k>)."""
    feature = opts.get("feature")
    if isinstance(feature, str) and _WORD_RE.fullmatch(feature):
        return feature
    return "import"


def import_feature(ctx: Ctx) -> str:
    """The feature id io.read gives imported faces: an explicit `feature` or the pipeline step id, else "import"
    (ctx.feature is the generated "read<n>" when nobody named the feature)."""
    step = getattr(getattr(ctx, "opts", None), "step_id", None)
    if step:
        return str(step)
    feature = str(getattr(ctx, "feature", "") or "")
    if not feature or _GENERATED_READ.fullmatch(feature) or not _WORD_RE.fullmatch(feature):
        return "import"
    return feature


def display_name(path: Path | str) -> str:
    """The file name shown in messages (never a directory, so no local path reaches the output)."""
    return Path(path).name


def workspace_of(ctx: Ctx | None) -> Any:
    """The call's Workspace, or None for a detached Ctx."""
    if ctx is None:
        return None
    try:
        return ctx.workspace
    except NotImplementedError:
        return None


# --- digests and run-length codes ------------------------------------------------------------------------------------


def canonical_triangles(corners: np.ndarray) -> tuple[np.ndarray, str]:
    """(order, digest) of triangle corners (m, 3, 3) in file units: each triangle turned to start at its smallest
    corner (orientation kept), corners rounded to float32, triangles sorted; order[k] is the file index of the k-th
    triangle in that canonical order and the digest is the sha256 of the sorted corners. Exporters and importers that
    reorder triangles or vertices, or store float32, keep the digest."""
    c = np.asarray(corners, dtype=np.float64).reshape(-1, 3, 3).astype(np.float32) + np.float32(0.0)  # -0 -> 0
    m = len(c)
    if m == 0:
        return np.zeros(0, dtype=np.int64), hashlib.sha256(b"tri32:0").hexdigest()
    flat = c.reshape(m, 9)
    best = flat.copy()
    for shift in (3, 6):
        cand = np.roll(flat, -shift, axis=1)
        smaller = np.zeros(m, dtype=bool)
        decided = np.zeros(m, dtype=bool)
        for k in range(3):
            lt = (cand[:, k] < best[:, k]) & ~decided
            gt = (cand[:, k] > best[:, k]) & ~decided
            smaller |= lt
            decided |= lt | gt
        best[smaller] = cand[smaller]
    order = np.lexsort(best.T[::-1])
    h = hashlib.sha256(b"tri32:" + int(m).to_bytes(8, "little"))
    h.update(np.ascontiguousarray(best[order], dtype="<f4").tobytes())
    return order.astype(np.int64), h.hexdigest()


def rle_encode(values: np.ndarray) -> list[int]:
    """[value, run, value, run, ...] of an integer array."""
    a = np.asarray(values, dtype=np.int64).reshape(-1)
    if len(a) == 0:
        return []
    starts = np.flatnonzero(np.concatenate([[True], a[1:] != a[:-1]]))
    runs = np.diff(np.concatenate([starts, [len(a)]]))
    out = np.empty(2 * len(starts), dtype=np.int64)
    out[0::2] = a[starts]
    out[1::2] = runs
    return [int(x) for x in out]


def rle_decode(runs: Sequence[int], n: int) -> np.ndarray | None:
    """The array of rle_encode, or None when the runs do not cover exactly n values (a foreign or broken record)."""
    if len(runs) % 2:
        return None
    try:
        values = np.asarray(runs[0::2], dtype=np.int64)
        counts = np.asarray(runs[1::2], dtype=np.int64)
    except (TypeError, ValueError):
        return None
    if (counts < 0).any() or int(counts.sum()) != int(n) or (values < 0).any():
        return None
    return np.repeat(values, counts).astype(np.uint32)


def file_sha256(path: Path) -> str:
    """sha256 of a file's bytes (the digest of STEP, IGES and BREP records)."""
    from cad_for_ai.core.workspace import _retry

    h = hashlib.sha256()
    with _retry(open, path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --- record files ----------------------------------------------------------------------------------------------------


def sidecar_path(path: Path | str) -> Path:
    """<file>.cadforai.json next to a file."""
    p = Path(path)
    return p.with_name(p.name + SIDECAR_SUFFIX)


def remove_stale_record(path: Path | str) -> Path | None:
    """Delete the record next to a file that was just rewritten without one (io.write sidecar=false): it describes
    the previous content and would otherwise set names and units on the next read. Only a record (a JSON object
    with "cadforai": 1) is deleted; returns its path, or None when there was none."""
    side = sidecar_path(path)
    try:
        if loads(side.read_bytes()) is None:
            return None
        side.unlink()
    except OSError:
        return None
    return side


def dumps(record: Mapping[str, Any]) -> str:
    """Compact canonical ASCII JSON of a record."""
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def loads(text: str | bytes) -> dict[str, Any] | None:
    """A record from JSON text, or None when it is not a record of this version."""
    try:
        data = json.loads(text)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("cadforai") != RECORD_VERSION:
        return None
    return data


def read_record_file(path: Path | str) -> dict[str, Any] | None:
    """The sidecar record next to `path`, or None when there is none (or it is not a record)."""
    side = sidecar_path(path)
    try:
        return loads(side.read_bytes())
    except OSError:
        return None


def write_record_file(path: Path | str, record: Mapping[str, Any]) -> Path:
    """Write <file>.cadforai.json atomically; returns its path."""
    side = sidecar_path(path)
    atomic_write_bytes(side, dumps(record).encode("ascii"))
    return side


# --- triangle records ------------------------------------------------------------------------------------------------


def triangle_fingerprints(model: Model, labels: Sequence[int] | None = None) -> list[tuple[int, Fingerprint]]:
    """(label, fingerprint) of the named label groups of a mesh (MeshModel.face_props: plane, cyl, cone, sphere or
    other) or of a surface (plane or other, from a plane fit and the facet normals), at most MAX_FINGERPRINTS of them,
    largest first."""
    from cad_for_ai.kernel import fitting

    face_props = getattr(model, "face_props", None)
    if face_props is not None and hasattr(model, "label_groups"):
        groups = model.label_groups()  # type: ignore[attr-defined]
        verts, tris, _ = model.arrays()  # type: ignore[attr-defined]
    else:
        verts, tris = np.asarray(model.verts), np.asarray(model.tris)  # type: ignore[attr-defined]
        lab = np.asarray(model.labels)  # type: ignore[attr-defined]
        order = np.argsort(lab, kind="stable")
        cuts = np.flatnonzero(np.diff(lab[order])) + 1
        groups = {int(lab[g[0]]): g for g in np.split(order, cuts) if len(g)}
    wanted = [int(x) for x in (labels if labels is not None else groups) if int(x) and int(x) in groups]
    wanted = [x for x in wanted if model.names.name(x) is not None]
    t = np.asarray(tris, dtype=np.int64)
    v = np.asarray(verts, dtype=np.float64)
    cr = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    area = 0.5 * np.linalg.norm(cr, axis=1)
    wanted.sort(key=lambda x: (-float(area[groups[x]].sum()), x))
    out: list[tuple[int, Fingerprint]] = []
    for label in wanted[:MAX_FINGERPRINTS]:
        if face_props is not None and hasattr(model, "label_groups"):
            try:
                out.append((label, face_props(label).fingerprint()))
                continue
            except (CadError, ValueError, np.linalg.LinAlgError):
                pass
        idx = groups[label]
        a = area[idx]
        total = float(a.sum())
        cents = (v[t[idx, 0]] + v[t[idx, 1]] + v[t[idx, 2]]) / 3.0
        centroid = (cents * a[:, None]).sum(axis=0) / total if total > 0 else cents.mean(axis=0)
        kind, normal = "other", None
        pts = v[np.unique(t[idx])]
        if len(pts) >= 3 and total > 0:
            try:
                _, n, rms = fitting.fit_plane(pts)
                nv = np.asarray(n, dtype=float)
                fn = cr[idx] / np.where(2 * a > 0, 2 * a, 1.0)[:, None]
                if nv @ (fn * a[:, None]).sum(axis=0) < 0:
                    nv = -nv
                if rms <= 0.02 and bool(np.all(fn @ nv >= math.cos(math.radians(20.0)))):
                    kind, normal = "plane", (float(nv[0]), float(nv[1]), float(nv[2]))
            except (ValueError, np.linalg.LinAlgError):
                pass
        out.append(
            (
                label,
                Fingerprint(
                    type=kind,
                    area_mm2=total,
                    centroid_mm=(float(centroid[0]), float(centroid[1]), float(centroid[2])),
                    dir=normal,
                    dir_kind="normal" if normal is not None else None,
                    radius_mm=None,
                ),
            )
        )
    return out


def triangle_record(
    model: Model,
    *,
    corners: np.ndarray,
    labels: np.ndarray,
    units: str,
    material_map: Mapping[int, int] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The record of a mesh or surface as a file holds it: `corners` (m, 3, 3) in file units and `labels` per
    triangle in file order; fingerprints are taken in mm (the model's frame) and stored in mm. material_map: model
    material index -> the index in the file's material table (None keeps them; materials not in it are dropped, so
    {} drops all for formats without materials)."""
    order, digest = canonical_triangles(corners)
    lab = np.asarray(labels, dtype=np.int64).reshape(-1)
    present = sorted({int(x) for x in np.unique(lab)} - {0})
    faces = [
        {"name": model.names.name(label), "fp": fp.to_dict()} for label, fp in triangle_fingerprints(model, present)
    ]
    table = model.names.subset(present)
    if material_map is not None:
        remapped = NameTable(turn=table.turn)
        for label, nm in table.items():
            m = table.material(label)
            remapped.add(nm, [label], material=None if m is None else material_map.get(int(m)))
        table = remapped
    record: dict[str, Any] = {
        "cadforai": RECORD_VERSION,
        "kind": model.kind,
        "units": units,
        "digest": digest,
        "tris": len(lab),
        "labels": rle_encode(lab[order]),
        "names": table.to_json(),
        "faces": faces,
        "tags": dict(sorted((str(k), str(v)) for k, v in model.tags.items())),
        "intents": [i.to_dict() for i in model.intents],
    }
    if extra:
        record["extra"] = dict(extra)
    return record


def labels_from_record(
    record: Mapping[str, Any], corners: np.ndarray, *, canonical: tuple[np.ndarray, str] | None = None
) -> tuple[np.ndarray, NameTable] | None:
    """(labels in file order, name table) when the record's digest matches these triangles (m, 3, 3, file units),
    else None (the file changed after it was written, or the record is broken). `canonical`: canonical_triangles of
    the corners when the caller has them already."""
    order, digest = canonical if canonical is not None else canonical_triangles(corners)
    if record.get("digest") != digest:
        return None
    canonical = rle_decode(record.get("labels") or [], len(order))
    if canonical is None:
        return None
    labels = np.empty(len(order), dtype=np.uint32)
    labels[order] = canonical
    try:
        names = NameTable.from_json(record.get("names") or {})
    except (CadError, ValueError, TypeError, KeyError):
        return None
    missing = {int(x) for x in np.unique(labels)} - {0} - {i for i, _ in names.items()}
    if missing:
        return None
    return labels, names


def record_tags_intents(record: Mapping[str, Any]) -> tuple[dict[str, str], tuple[Intent, ...]]:
    """The tags and intents stored in a record (malformed entries are skipped)."""
    tags = {str(k): str(v) for k, v in dict(record.get("tags") or {}).items()}
    intents: list[Intent] = []
    for raw in record.get("intents") or ():
        try:
            intents.append(Intent.from_dict(raw))
        except (KeyError, TypeError, ValueError):
            continue
    return tags, tuple(intents)


def check_tags_intents(model: Model, ctx: Ctx | None) -> Model:
    """The model with tags and intents whose targets no longer resolve dropped (W_TAG_LOST / W_INTENT_LOST through
    kernel.carry, with no other inputs)."""
    if not model.tags and not model.intents:
        return model
    from cad_for_ai.kernel.carry import carry

    provenance = model.provenance
    out = carry([], model, op="io.read", ctx=ctx)
    return out.evolve(provenance=provenance) if provenance is not None else out


def rematch_names(
    model: Model, record: Mapping[str, Any], *, feature: str, ctx: Ctx | None, name: str, why: str
) -> tuple[Model, int, int]:
    """Re-match the record's face names onto a segmented model by fingerprint (2.6: confidence >= 0.9); unmatched
    faces keep their segment names. Warns W_REF_UNSTABLE with the counts; returns (model, rebound, not rebound)."""
    from cad_for_ai.kernel import guards

    old: list[tuple[str, Fingerprint]] = []
    for row in record.get("faces") or ():
        try:
            old.append((str(row["name"]), Fingerprint.from_dict(row["fp"])))
        except (KeyError, TypeError, ValueError):
            continue
    names_total = len({n for n, _ in old})
    matched: dict[str, tuple[list[int], float]] = {}
    if old:
        new = triangle_fingerprints(model)
        lo, hi = model.bbox()
        size = math.dist(lo, hi) or 1.0
        matched = rematch(old, new, size_mm=size)
    table = model.names
    if matched:
        table = _renamed(model.names, matched, feature)
        model = model.evolve(names=table)
    rebound = len(matched)
    lowest = min((c for _, c in matched.values()), default=1.0)
    low = f" (lowest confidence {lowest:.3f})" if rebound else ""
    guards.warn(
        "W_REF_UNSTABLE",
        f"{name}: {why}; {rebound} face names re-matched by fingerprint{low}, {names_total - rebound} not re-matched",
        ctx=ctx,
        rebound=rebound,
        unbound=names_total - rebound,
    )
    return model, rebound, names_total - rebound


def _renamed(table: NameTable, matched: Mapping[str, tuple[list[int], float]], feature: str) -> NameTable:
    """The segment table with the matched labels renamed to their old names; segment names that collide with a
    restored name get the next free <feature>.f<k>."""
    assign = {i: nm for nm, (ids, _c) in matched.items() for i in ids}
    taken = set(assign.values())
    numbers = []
    for nm in table.names():
        parsed = Name.parse(nm)
        if parsed.feature == feature and parsed.role.startswith("f") and parsed.role[1:].isdigit():
            numbers.append(int(parsed.role[1:]))
    nxt = max(numbers, default=0) + 1
    out = NameTable()
    for label, nm in table.items():
        new = assign.get(label)
        if new is None:
            new = nm
            while new in taken:
                new = f"{feature}.f{nxt}"
                nxt += 1
            taken.add(new)
        out.add(new, [label], material=table.material(label))
    return out
