"""STEP, IGES and BREP files through OCP (section 8.2, [brep]; OCP is imported inside functions only).

STEP: STEPCAFControl_Reader/Writer on an XCAF document. Face names travel as XCAF sub-shape names (written into the
ADVANCED_FACE entity names with write.stepcaf.subshapes.name; read back with read.stepcaf.subshapes.name). On read,
an XCAF name that parses as an entity name restores that name; any other name becomes a tag step_<name> (lowercase,
characters outside [a-z0-9_] replaced by "_") on the face's import name; faces without a name are <feature>.f<k>.
Units come from the file header (OCCT converts to mm; FileUnits names the header unit). One free shape gives a
brep, an assembly (or several free shapes) an asm whose parts are the referred shapes placed by their locations; one
that its location scales or mirrors is a part of its own (lib.formats.copies). Colours of shapes and faces go to
meta.colors.

IGES: IGESControl_Reader (the unit from OCCT's global section; faces sewn into a solid when they close, at 1e-5 of the
size) and IGESControl_Writer (BRep mode: solids stay solids; unit from units=). BREP: BRepTools.Read_s and the
canonical BREP text of the kernel; BREP has no units (mm assumed unless the sidecar or units= says otherwise). A
B-rep file without a closed solid warns W_NOT_SOLID; units= replacing the unit a file declares warns W_UNITS_ASSUMED.

Every file gets a sidecar <file>.cadforai.json (units, the file's sha256 as digest, names, face fingerprints, tags,
intents); a digest match restores tags and intents, a mismatch re-matches names by fingerprint (W_REF_UNSTABLE).
OCCT's static parameters are process-wide: every read and write sets them under one lock and restores them.
"""

from __future__ import annotations

import contextlib
import math
import re
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel.names import NameTable, is_name
from cad_for_ai.lib.formats import sidecar
from cad_for_ai.lib.formats.copies import part_name, shape_words, split

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.model import Model

    # a part of an assembly: its name, how the name tells its scale, the model in that scale, placement, label in the file
    _Component = tuple[str, str, BrepModel, np.ndarray, Any]

__all__ = [
    "STEP_UNITS",
    "asm_compound",
    "brep_stats",
    "info_brep",
    "info_iges",
    "info_step",
    "read_brep",
    "read_iges",
    "read_step",
    "shell_surface",
    "write_brep",
    "write_iges",
    "write_step",
]

_LOCK = threading.RLock()
_INIT: dict[str, bool] = {}
_LOAD_FIX = "check that the file is a complete STEP (ISO 10303-21), IGES or BREP file"
# STEP header units (FileUnits names: SI prefixes + metre, or conversion-based unit names) -> our unit names
STEP_UNITS: dict[str, str] = {
    "nanometre": "nm",
    "nanometer": "nm",
    "micrometre": "um",
    "micrometer": "um",
    "micron": "um",
    "millimetre": "mm",
    "millimeter": "mm",
    "mm": "mm",
    "centimetre": "cm",
    "centimeter": "cm",
    "decimetre": "dm",
    "decimeter": "dm",
    "metre": "m",
    "meter": "m",
    "decametre": "dam",
    "decameter": "dam",
    "hectometre": "hm",
    "hectometer": "hm",
    "kilometre": "km",
    "kilometer": "km",
    "microinch": "uin",
    "mil": "mil",
    "thou": "mil",
    "inch": "in",
    "foot": "ft",
    "feet": "ft",
    "yard": "yd",
    "mile": "mi",
}
_STEP_WRITE_UNIT = {"mm": "MM", "cm": "CM", "m": "M", "in": "INCH", "ft": "FT", "um": "UM"}
_IGES_WRITE_UNIT = {"mm": "MM", "cm": "CM", "m": "M", "in": "IN", "ft": "FT", "um": "UM"}
# IGES 5.3 global parameter 14 (unit flag); flag 3 names the unit in parameter 15
_IGES_UNIT_FLAGS = {1: "in", 2: "mm", 4: "ft", 5: "mi", 6: "m", 7: "km", 8: "mil", 9: "um", 10: "cm", 11: "uin"}
_IGES_UNIT_NAMES = {
    "IN": "in",
    "INCH": "in",
    "MM": "mm",
    "FT": "ft",
    "MI": "mi",
    "M": "m",
    "KM": "km",
    "MIL": "mil",
    "UM": "um",
    "MICRON": "um",
    "CM": "cm",
    "UIN": "uin",
}
_TAG_RE = re.compile(r"[^a-z0-9_]")


def _require(ctx: Ctx | None) -> None:
    if ctx is not None and hasattr(ctx, "require"):
        try:
            ctx.require("brep")
            return
        except NotImplementedError:
            pass
    import importlib.util

    if importlib.util.find_spec("OCP") is None:
        raise CadError(
            "E_DEP_MISSING",
            "STEP, IGES and BREP files need build123d/OCP (the brep extra)",
            'pip install "cad-for-ai[brep]" (Python 3.11-3.14)',
        )


def _init(kind: str) -> None:
    if _INIT.get(kind):
        return
    with _LOCK:
        if kind == "step":
            from OCP.STEPCAFControl import STEPCAFControl_Controller

            STEPCAFControl_Controller.Init_s()
        else:
            from OCP.IGESControl import IGESControl_Controller

            IGESControl_Controller.Init_s()
        _INIT[kind] = True


class _Statics:
    """Set OCCT static parameters for one read or write and restore them afterwards (under _LOCK); OCCT's message
    printers are detached from the default messenger meanwhile (failures included: a malformed file must not print
    on stdout either)."""

    def __init__(self, values: Mapping[str, Any]) -> None:
        self.values = dict(values)
        self.saved: dict[str, tuple[bool, Any]] = {}

    def __enter__(self) -> None:
        from OCP.Interface import Interface_Static
        from OCP.Message import Message, Message_Gravity

        _LOCK.acquire()
        # OCCT prints transfer statistics and parse errors on file descriptor 1; ops never write to stdout (5.1)
        self.printers = []
        messenger = Message.DefaultMessenger_s()
        for printer in list(messenger.Printers()):
            self.printers.append((printer, printer.GetTraceLevel()))
            printer.SetTraceLevel(Message_Gravity.Message_Fail)
            with contextlib.suppress(Exception):
                messenger.RemovePrinter(printer)
        for key, value in self.values.items():
            if not Interface_Static.IsPresent_s(key):
                continue
            if isinstance(value, int):
                self.saved[key] = (True, Interface_Static.IVal_s(key))
                Interface_Static.SetIVal_s(key, value)
            else:
                self.saved[key] = (False, Interface_Static.CVal_s(key))
                Interface_Static.SetCVal_s(key, str(value))

    def __exit__(self, *exc: object) -> None:
        from OCP.Interface import Interface_Static
        from OCP.Message import Message

        try:
            for key, (is_int, value) in self.saved.items():
                if is_int:
                    Interface_Static.SetIVal_s(key, int(value))
                else:
                    Interface_Static.SetCVal_s(key, str(value))
            messenger = Message.DefaultMessenger_s()
            attached = list(messenger.Printers())
            for printer, level in self.printers:
                printer.SetTraceLevel(level)
                if not any(p is printer for p in attached):
                    with contextlib.suppress(Exception):
                        messenger.AddPrinter(printer)
        finally:
            _LOCK.release()


# --- shapes, matrices, statistics ------------------------------------------------------------------------------------


def _faces_of(shape: Any) -> Any:
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp

    fmap = IndexedMap()
    TopExp.MapShapes_s(shape, TopAbs_FACE, fmap)
    return fmap


def _trsf_matrix(trsf: Any) -> np.ndarray:
    m = np.eye(4)
    for r in range(3):
        for c in range(4):
            m[r, c] = trsf.Value(r + 1, c + 1)
    return m


def _matrix_trsf(m4: np.ndarray) -> Any:
    from OCP.gp import gp_Trsf

    a = np.asarray(m4, dtype=np.float64)
    t = gp_Trsf()
    t.SetValues(*(float(a[r, c]) for r in range(3) for c in range(4)))
    return t


def _scaled(shape: Any, factor: float) -> Any:
    if factor == 1.0:
        return shape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Pnt, gp_Trsf

    t = gp_Trsf()
    t.SetScale(gp_Pnt(0, 0, 0), float(factor))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def brep_stats(model: Model) -> dict[str, Any]:
    """bodies (solids), faces, volume_mm3 (BRepGProp of solid()), watertight (valid closed solids) of a brep."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    shape = model.solid()  # type: ignore[attr-defined]
    solids = 0
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        solids += 1
        ex.Next()
    volume = None
    if solids:
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props, 1e-8)
        volume = float(props.Mass())
    valid = bool(BRepCheck_Analyzer(shape).IsValid())
    return {
        "bodies": solids,
        "faces": len(model.faces()),  # type: ignore[attr-defined]
        "volume_mm3": volume,
        "watertight": bool(solids > 0 and valid),
    }


def _model_from(shape: Any, names: Mapping[int, str], feature: str) -> BrepModel:
    """A BrepModel whose faces carry `names` (face id -> name) and <feature>.f<k> elsewhere (k skips taken names)."""
    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel(shape=shape)
    n = len(model.faces())
    table: dict[int, str] = {}
    taken = set(names.values())
    k = 1
    for i in range(n):
        if i in names:
            table[i] = names[i]
            continue
        while f"{feature}.f{k}" in taken:
            k += 1
        table[i] = f"{feature}.f{k}"
        taken.add(table[i])
        k += 1
    return model.evolve(names=NameTable(table))  # type: ignore[return-value]


def _tag_name(text: str) -> str:
    base = _TAG_RE.sub("_", text.lower())
    return ("step_" + base)[:64]


def _brep_fingerprints(model: Model) -> list[dict[str, Any]]:
    out = []
    faces = model.faces()  # type: ignore[attr-defined]
    for i in range(min(len(faces), sidecar.MAX_FINGERPRINTS)):
        name = model.names.name(i)
        if name is None:
            continue
        try:
            out.append({"name": name, "fp": model.fingerprint(i).to_dict()})  # type: ignore[attr-defined]
        except (CadError, ValueError):
            continue
    return out


def _record(model: Model, path: Path, units: str) -> dict[str, Any]:
    parts = {n: model.part_model(n) for n in model.parts} if model.kind == "asm" else {}  # type: ignore[attr-defined]
    turns = {n: list(part.names.turn) for n, part in parts.items() if part.names.turn is not None}
    return {
        "cadforai": sidecar.RECORD_VERSION,
        "kind": model.kind,
        "units": units,
        "digest": sidecar.file_sha256(path),
        "names": model.names.to_json(),
        "faces": _brep_fingerprints(model) if model.kind == "brep" else [],
        "tags": dict(sorted((str(k), str(v)) for k, v in model.tags.items())),
        "intents": [i.to_dict() for i in model.intents],
        **({"turns": turns} if turns else {}),
    }


def _turned_names(model: BrepModel, turn: Any) -> BrepModel:
    """The model with its edges numbered (a^b~~k) as the writer had them: tags and intents name them so."""
    try:
        return model if turn is None else model.evolve(names=model.names.with_turn(turn))
    except (TypeError, ValueError):  # a foreign or broken record
        return model


def _finish(
    model: Model, path: Path, record: Mapping[str, Any] | None, *, how_names: str, feature: str, ctx: Ctx | None
) -> tuple[Model, str]:
    """Tags, intents and names from the sidecar record: digest match -> restored "sidecar"; mismatch -> faces without
    a file name re-matched by fingerprint (W_REF_UNSTABLE)."""
    if record is None:
        return model, how_names
    if record.get("digest") == sidecar.file_sha256(path):
        how = "sidecar"
        names = record.get("names")
        if how_names == "none" and isinstance(names, dict) and model.kind == "brep":
            try:
                table = NameTable.from_json(names)
                if len(table.items()) and max(i for i, _ in table.items()) < len(model.faces()):  # type: ignore[attr-defined]
                    model = model.evolve(names=table)
            except (CadError, ValueError, TypeError, KeyError):
                pass
    else:
        how = how_names if how_names != "none" else "none"
        if model.kind == "brep" and record.get("faces"):
            model = _rematch_brep(model, record, feature=feature, ctx=ctx, name=sidecar.display_name(path))
    if model.kind == "brep":
        model = _turned_names(model, dict(record.get("names") or {}).get("turn"))  # type: ignore[arg-type]
    tags, intents = sidecar.record_tags_intents(record)
    if tags or intents:
        model = sidecar.check_tags_intents(model.evolve(tags=tags, intents=intents), ctx)
    return model, how


def _rematch_brep(model: Model, record: Mapping[str, Any], *, feature: str, ctx: Ctx | None, name: str) -> Model:
    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.names import Fingerprint, rematch

    have = set(model.names.names())
    old = []
    for row in record.get("faces") or ():
        try:
            if str(row["name"]) not in have:
                old.append((str(row["name"]), Fingerprint.from_dict(row["fp"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not old:
        return model
    free = [
        (i, model.fingerprint(i))  # type: ignore[attr-defined]
        for i in range(len(model.faces()))  # type: ignore[attr-defined]
        if (model.names.name(i) or "").startswith(f"{feature}.f")
    ]
    lo, hi = model.bbox()
    matched = rematch(old, free, size_mm=math.dist(lo, hi) or 1.0)
    table = {i: nm for i, nm in model.names.items()}
    for nm, (ids, _c) in matched.items():
        for i in ids:
            table[i] = nm
    lowest = min((c for _, c in matched.values()), default=1.0)
    low = f" (lowest confidence {lowest:.3f})" if matched else ""
    guards.warn(
        "W_REF_UNSTABLE",
        f"{name}: the file changed after it was written; {len(matched)} face names re-matched by fingerprint{low}, "
        f"{len({n for n, _ in old}) - len(matched)} not re-matched",
        ctx=ctx,
        rebound=len(matched),
    )
    return model.evolve(names=NameTable(table))


def _meta(fmt: str, path: Path, u: sidecar.Units, how: str, *, unknown: bool = False, **extra: Any) -> dict[str, Any]:
    """meta of an imported B-rep; unknown: OCCT converted a unit outside the tables (scale_applied not known)."""
    return {
        "format": fmt,
        "source": sidecar.display_name(path),
        "units_source": u.source,
        "scale_applied": None if unknown else float(u.scale),
        "restored": how,
        **{k: v for k, v in extra.items() if v is not None},
    }


# --- STEP reading --------------------------------------------------------------------------------------------------------


def _label_name(label: Any) -> str | None:
    from OCP.TDataStd import TDataStd_Name

    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        text = attr.Get().ToExtString()
        return str(text) if text else None
    return None


def _colour_hex(tool: Any, target: Any) -> str | None:
    from OCP.Quantity import Quantity_Color
    from OCP.XCAFDoc import XCAFDoc_ColorType

    colour = Quantity_Color()
    for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
        try:
            found = tool.GetColor(target, kind, colour)
        except Exception:  # noqa: BLE001 - colours are optional metadata
            found = False
        if found:
            vals = [colour.Red(), colour.Green(), colour.Blue()]
            return "#" + "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in vals)
    return None


def _named_shape(st: Any, ct: Any, label: Any, feature: str) -> tuple[BrepModel, int, dict[str, str], dict[str, str]]:
    """(model, names restored, tags for foreign names, colours) of a simple shape label and its sub-shape labels."""
    from OCP.collections import Sequence_TDF_Label

    shape = st.GetShape_s(label)
    fmap = _faces_of(shape)
    names: dict[int, str] = {}
    foreign: dict[int, str] = {}
    colours: dict[int, str] = {}
    subs = Sequence_TDF_Label()
    st.GetSubShapes_s(label, subs)
    for k in range(1, subs.Length() + 1):
        sub = subs.Value(k)
        sub_shape = st.GetShape_s(sub)
        idx = fmap.FindIndex(sub_shape) - 1
        if idx < 0:
            continue
        text = _label_name(sub)
        if text:
            if is_name(text):
                names.setdefault(idx, text)
            else:
                foreign[idx] = text
        hexcol = _colour_hex(ct, sub_shape)
        if hexcol:
            colours[idx] = hexcol
    model = _model_from(shape, names, feature)
    members: dict[str, list[str]] = {}
    for idx, text in sorted(foreign.items()):
        nm = model.names.name(idx)
        if nm and nm not in members.setdefault(_tag_name(text), []):
            members[_tag_name(text)].append(nm)
    # a tag is an entity set (2.6): a name carried by several faces selects all of them ("a+b")
    tags = {tag: "+".join(faces) for tag, faces in members.items() if faces}
    face_colours = {model.names.name(i) or f"face:{i}": c for i, c in colours.items()}
    whole = _colour_hex(ct, shape)
    if whole:
        face_colours["model"] = whole
    return model, len(names), tags, face_colours


def _step_unit(reader_: Any) -> tuple[str | None, str | None]:
    """(our name of the file's length unit, the header's own name) from FileUnits; (None, name) for a unit outside
    STEP_UNITS, (None, None) when the header names none."""
    from OCP.collections import Sequence_TCollection_AsciiString

    lengths = Sequence_TCollection_AsciiString()
    angles = Sequence_TCollection_AsciiString()
    solids = Sequence_TCollection_AsciiString()
    try:
        reader_.FileUnits(lengths, angles, solids)
    except Exception:  # noqa: BLE001 - an unreadable header leaves the default
        return None, None
    raw = None
    for i in range(1, lengths.Length() + 1):
        text = lengths.Value(i).ToCString().strip()
        unit = STEP_UNITS.get(text.lower())
        if unit is not None:
            return unit, text
        raw = raw or text or None
    return None, raw


@reader("step", exts=(".step", ".stp"), produces=("brep", "asm"), units="file")
def read_step(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """STEP AP203/AP214/AP242 through STEPCAFControl_Reader: header units, XCAF face names (names or step_* tags),
    colours, assemblies -> asm."""
    _require(ctx)
    from OCP.collections import Sequence_TDF_Label
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    path = Path(path)
    name = sidecar.display_name(path)
    feature = sidecar.feature_of(opts)
    _init("step")
    with _Statics({"read.stepcaf.subshapes.name": 1, "xstep.cascade.unit": "MM"}):
        rd = STEPCAFControl_Reader()
        rd.SetNameMode(True)
        rd.SetColorMode(True)
        if rd.ReadFile(str(path)) != IFSelect_RetDone:
            raise CadError("E_MODEL_LOAD", f"{name} is not a readable STEP file", _LOAD_FIX)
        header_unit, header_raw = _step_unit(rd.ChangeReader())
        doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        if not rd.Transfer(doc):
            raise CadError("E_MODEL_LOAD", f"{name}: STEP transfer failed", _LOAD_FIX)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    free = Sequence_TDF_Label()
    st.GetFreeShapes(free)
    labels = [free.Value(i) for i in range(1, free.Length() + 1)]
    if not labels:
        raise CadError("E_MODEL_LOAD", f"{name} holds no shapes", _LOAD_FIX)
    record = sidecar.read_record_file(path)
    _record_dep(ctx, path)
    unknown = header_unit is None and header_raw is not None
    if unknown:  # OCCT converted the geometry to mm, but the factor it used is not known here
        u = sidecar.Units("mm", 1.0, "step_header")
        factor = 1.0
        if ctx is not None:
            ignored = f"; units={units} was not applied" if units else ""
            ctx.warn(
                "W_UNITS_ASSUMED",
                f"{name}: header unit {header_raw!r} is not in the unit table; the geometry is OCCT's conversion to "
                f"mm and scale_applied is not known{ignored}",
                units="mm",
                declared=header_raw,
            )
    else:
        u = sidecar.resolve_units(units, declared=header_unit or "mm", declared_source="step_header", ctx=ctx)
        sidecar.warn_assumed(ctx, name, u)
        factor = u.scale / sidecar.UNIT_MM[header_unit or "mm"] if units else 1.0
    as_kind = str(opts.get("as_kind", "auto"))
    assembly = len(labels) > 1 or st.IsAssembly_s(labels[0])
    flat = None
    if assembly and as_kind != "asm":
        flat = _flatten_labels(st, ct, labels, np.eye(4), feature)
        if len(flat) == 1 and not flat[0][1] and np.allclose(flat[0][3], np.eye(4), atol=1e-12):
            labels = [flat[0][4]]  # a one-part assembly at the origin reads as that part (a brep)
            assembly = False
    if assembly and as_kind != "brep":
        return _step_asm(st, ct, labels, path, u, factor, record, feature, ctx, flat=flat, unknown=unknown)
    if assembly:
        parts = flat if flat is not None else _flatten_labels(st, ct, labels, np.eye(4), feature)
        shape = asm_compound_shapes([(m.shape, place) for _n, _ending, m, place, _lab in parts])
        model = _model_from(_scaled(shape, factor), {}, feature)
        how = "none"
        tags: dict[str, str] = {}
        colours: dict[str, str] = {}
    else:
        model, restored, tags, colours = _named_shape(st, ct, labels[0], feature)
        if factor != 1.0:
            model = model.evolve(shape=_scaled(model.shape, factor))  # type: ignore[assignment]
        how = "embedded" if restored else "none"
    meta = _meta("step", path, u, how, colors=colours or None, product=_label_name(labels[0]), unknown=unknown)
    model = model.evolve(meta=meta, tags=tags, provenance=_provenance("step", u, path))  # type: ignore[assignment]
    model, how = _finish(model, path, record, how_names=how, feature=feature, ctx=ctx)
    _warn_not_solid(model, ctx, name)
    return model.evolve(meta={**meta, "restored": how})


def _warn_not_solid(model: Model, ctx: Ctx | None, name: str) -> None:
    """W_NOT_SOLID when a B-rep file holds faces but no closed solid (measure.volume and friends would fail)."""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    if ctx is None or model.kind != "brep":
        return
    shape = model.shape  # type: ignore[attr-defined]
    if TopExp_Explorer(shape, TopAbs_SOLID).More() or not _faces_of(shape).Extent():
        return
    ctx.warn(
        "W_NOT_SOLID",
        f"{name}: {_faces_of(shape).Extent()} faces that do not close into a solid; read as open faces",
        reason="open faces",
    )


def _provenance(fmt: str, u: sidecar.Units, path: Path) -> Any:
    from cad_for_ai.lib.formats.meshfmt import provenance

    return provenance(fmt, u)


def _record_dep(ctx: Ctx | None, path: Path) -> None:
    from cad_for_ai.lib.formats.meshfmt import _record_dep as dep

    dep(ctx, path)


def _flatten_labels(
    st: Any, ct: Any, labels: list[Any], m4: np.ndarray, feature: str, depth: int = 0
) -> list[_Component]:
    """Every simple shape under the labels."""
    if depth > 32:
        raise CadError("E_MODEL_LOAD", "STEP assembly nests deeper than 32 levels", _LOAD_FIX)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.collections import Sequence_TDF_Label
    from OCP.TDF import TDF_Label

    out: list[_Component] = []
    for label in labels:
        place = m4
        target = label
        if st.IsReference_s(label):
            ref = TDF_Label()
            st.GetReferredShape_s(label, ref)
            place = m4 @ _trsf_matrix(st.GetLocation_s(label).Transformation())
            target = ref
        if st.IsAssembly_s(target):
            comps = Sequence_TDF_Label()
            st.GetComponents_s(target, comps, False)
            out.extend(
                _flatten_labels(
                    st, ct, [comps.Value(i) for i in range(1, comps.Length() + 1)], place, feature, depth + 1
                )
            )
            continue
        model, _n, _tags, _col = _named_shape(st, ct, target, feature)
        instance = _label_name(label) if target is not label else None
        pname = instance or _label_name(target) or "part"
        place, scaled = split(place)
        if scaled is not None:
            m = np.eye(4)
            m[:3, :3] = scaled
            shape = BRepBuilderAPI_Transform(model.shape, _matrix_trsf(m), True).Shape()  # the faces in the same order
            model = model.evolve(shape=shape)  # type: ignore[assignment]
        out.append((pname, shape_words(scaled), model, place, target))
    return out


def _step_asm(
    st: Any,
    ct: Any,
    labels: list[Any],
    path: Path,
    u: sidecar.Units,
    factor: float,
    record: Mapping[str, Any] | None,
    feature: str,
    ctx: Ctx | None,
    *,
    flat: list[_Component] | None = None,
    unknown: bool = False,
) -> Model:
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    ws = sidecar.workspace_of(ctx)
    if flat is None:
        flat = _flatten_labels(st, ct, labels, np.eye(4), feature)
    taken: set[str] = set()
    parts: dict[str, PartRef] = {}
    placements: dict[str, np.ndarray] = {}
    models: dict[str, Model] = {}
    named = 0
    for pname, ending, model, place, _label in flat:
        part = part_name(pname, taken, ending)
        if factor != 1.0:
            model = model.evolve(shape=_scaled(model.shape, factor))  # type: ignore[assignment]
            place = np.array(place)
            place[:3, 3] *= factor
        named += sum(1 for _, nm in model.names.items() if not nm.startswith(f"{feature}.f"))
        model = _turned_names(model, dict((record or {}).get("turns") or {}).get(part))
        part_meta = _meta("step", path, u, "embedded" if named else "none", unknown=unknown)
        model = model.evolve(meta=part_meta)  # type: ignore[assignment]
        h = model.version_hash()
        if ws is not None:
            ws.store_object(model)
        parts[part] = PartRef(hash=h, source=part)
        placements[part] = place
        models[part] = model
    meta = _meta("step", path, u, "embedded" if named else "none", unknown=unknown)
    asm = AsmModel(parts=parts, placements=placements, meta=meta, provenance=_provenance("step", u, path))
    asm.with_parts(models)
    out, how = _finish(asm, path, record, how_names=meta["restored"], feature=feature, ctx=ctx)
    return out.evolve(meta={**meta, "restored": how})


def asm_compound_shapes(placed: list[tuple[Any, np.ndarray]]) -> Any:
    """A compound of shapes moved by 4x4 placements."""
    from OCP.BRep import BRep_Builder
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Compound

    builder = BRep_Builder()
    comp = TopoDS_Compound()
    builder.MakeCompound(comp)
    for shape, m4 in placed:
        if np.allclose(m4, np.eye(4)):
            builder.Add(comp, shape)
        else:
            builder.Add(comp, shape.Moved(TopLoc_Location(_matrix_trsf(m4))))
    return comp


def asm_compound(asm: Model) -> BrepModel:
    """An assembly of B-rep parts as one brep (a compound of the parts at their home placements; names kept per part
    where they do not collide)."""
    placed = asm.pose({})  # type: ignore[attr-defined]
    shapes = []
    for part in sorted(asm.parts):  # type: ignore[attr-defined]
        sub = asm.part_model(part)  # type: ignore[attr-defined]
        if sub.kind != "brep":
            raise CadError(
                "E_KERNEL_MISMATCH",
                f"part {part} is a {sub.kind}; only B-rep parts make a brep",
                "read the assembly as_kind=mesh, or as_kind=asm",
            )
        shapes.append((sub.solid(), placed[part]))  # type: ignore[attr-defined]
    model = _model_from(asm_compound_shapes(shapes), {}, "import")
    return model.evolve(meta=dict(asm.meta), provenance=asm.provenance)  # type: ignore[return-value]


# --- STEP writing --------------------------------------------------------------------------------------------------------


def _shape_for(model: Model, sheet: str) -> Any:
    if model.kind != "brep":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"STEP, IGES and BREP files hold B-reps, not a {model.kind} (meshes never become B-reps implicitly)",
            "convert it first: model.convert to=brep method=faceted, or write a mesh format (STL, 3MF)",
        )
    return model.shape if sheet == "shell" else model.solid()  # type: ignore[attr-defined]


def _unlocated(shape: Any) -> Any:
    """XCAF writes a shape whose own location is not the identity as an assembly instance (a COMPOUND product and a
    NEXT_ASSEMBLY_USAGE_OCCURRENCE), so a located sphere would read back as an assembly of one part: such a shape is
    wrapped in a compound with the identity location (its faces keep their placement)."""
    if shape.Location().IsIdentity():
        return shape
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    builder = BRep_Builder()
    comp = TopoDS_Compound()
    builder.MakeCompound(comp)
    builder.Add(comp, shape)
    return comp


def _add_named(st: Any, shape: Any, model: Model, name: str) -> Any:
    """An XCAF label for `shape` with sub-shape labels carrying the face names of `model` (faces of solid() that are
    the model's own faces; a thickened sheet's new faces keep no name)."""
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name

    shape = _unlocated(shape)
    label = st.AddShape(shape, False, False)
    TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
    fmap = _faces_of(shape)
    own = _faces_of(model.shape)  # type: ignore[attr-defined]
    for i in range(1, fmap.Extent() + 1):
        face = fmap.FindKey(i)
        j = own.FindIndex(face) - 1
        nm = model.names.name(j) if j >= 0 else None
        if nm is None:
            continue
        sub = st.AddSubShape(label, face)
        if not sub.IsNull():
            TDataStd_Name.Set_s(sub, TCollection_ExtendedString(nm))
    return label


@writer("step", exts=(".step", ".stp"), accepts=("brep", "asm"))
def write_step(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """STEP AP214 through STEPCAFControl_Writer with face names as XCAF sub-shape names, the header unit from units=,
    assemblies of B-rep parts as STEP assemblies; a sidecar with tags and intents."""
    _require(ctx)
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    from cad_for_ai.core.workspace import read_bytes

    path = Path(path)
    sheet = str(opts.get("sheet", "solid"))
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    faces = 0
    if model.kind == "asm":
        asm_label = st.NewShape()
        TDataStd_Name.Set_s(asm_label, TCollection_ExtendedString(str(model.meta.get("name") or path.stem)))
        placed = model.pose({})  # type: ignore[attr-defined]
        prototypes: dict[str, Any] = {}  # one prototype label per part model (instances share it)
        for part in sorted(model.parts):  # type: ignore[attr-defined]
            sub = model.part_model(part)  # type: ignore[attr-defined]
            shape = _shape_for(sub, sheet)
            key = sub.version_hash()
            if key not in prototypes:
                prototypes[key] = _add_named(st, shape, sub, part)
            faces += _faces_of(shape).Extent()
            comp = st.AddComponent(asm_label, prototypes[key], TopLoc_Location(_matrix_trsf(placed[part])))
            if not comp.IsNull():
                TDataStd_Name.Set_s(comp, TCollection_ExtendedString(part))
        st.UpdateAssemblies()
    else:
        shape = _shape_for(model, sheet)
        _add_named(st, shape, model, str(model.meta.get("name") or path.stem))
        faces = _faces_of(shape).Extent()
    _init("step")
    statics = {
        "write.step.unit": _STEP_WRITE_UNIT[units],
        "write.stepcaf.subshapes.name": 1,
        "write.step.schema": "AP214IS",
    }
    with _Statics(statics):
        wr = STEPCAFControl_Writer()
        wr.SetNameMode(True)
        wr.SetColorMode(True)
        if not wr.Transfer(doc, STEPControl_AsIs):
            raise CadError("E_GEOM_OP_FAILED", "STEP transfer failed", "check the model with model.info")
        if wr.Write(str(path)) != IFSelect_RetDone:
            raise CadError("E_MODEL_LOAD", f"cannot write {path.name}", "check that the folder is writable")
    text = read_bytes(path)
    side = None
    if bool(opts.get("sidecar", True)):
        side = sidecar.write_record_file(path, _record(model, path, units))
    return {"bytes": len(text), "faces": int(faces), "entities": text.count(b"\n#"), "sidecar": side}


def info_step(path: Path) -> dict[str, Any]:
    """io.info of a STEP file from its text (no OCP): schema, header unit, faces (ADVANCED_FACE), entities, roots."""
    head = Path(path).read_bytes()
    text = head.decode("latin-1")
    schema = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", text)
    unit = None
    prefixes = {"NANO": "nm", "MICRO": "um", "MILLI": "mm", "CENTI": "cm", "DECI": "dm", "DECA": "dam"}
    prefixes.update({"HECTO": "hm", "KILO": "km"})
    for m in re.finditer(r"SI_UNIT\s*\(\s*\.(\w+)\.\s*,\s*\.METRE\.\s*\)", text):
        unit = prefixes.get(m.group(1), unit)
    if re.search(r"SI_UNIT\s*\(\s*\$\s*,\s*\.METRE\.\s*\)", text):
        unit = unit or "m"
    for conv in re.finditer(r"CONVERSION_BASED_UNIT\s*\(\s*'([^']+)'", text):
        found = STEP_UNITS.get(conv.group(1).strip().lower())
        if found is not None:  # a named length unit (INCH, FOOT, MILE, MIL, ...) is the file's unit
            unit = found
            break
    return {
        "units_declared": unit,
        "faces": len(re.findall(r"=\s*ADVANCED_FACE\s*\(", text)),
        "entities": len(re.findall(r"^#\d+\s*=", text, re.MULTILINE)),
        "objects": len(re.findall(r"=\s*PRODUCT\s*\(", text)),
        "version": schema.group(1) if schema else None,
    }


# --- IGES ----------------------------------------------------------------------------------------------------------------


# Sewing tolerance of IGES faces (faces mode writes each face with its own boundary curves): relative to the size
SEW_REL = 1e-5


def _diagonal(shape: Any) -> float:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    if box.IsVoid():
        return 0.0
    lo, hi = box.CornerMin(), box.CornerMax()
    return math.dist((lo.X(), lo.Y(), lo.Z()), (hi.X(), hi.Y(), hi.Z()))


def _sew_solid(shape: Any) -> Any:
    """Faces sewn into a closed solid where they close (IGES faces mode), else the sewn shape. The sewing tolerance
    is SEW_REL x the diagonal (at least 1e-6 mm): faces-mode curved faces leave gaps of about 1e-4 of the size. A
    single closed face (a sphere, a torus) becomes a one-face shell."""
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Shell

    if TopExp_Explorer(shape, TopAbs_SOLID).More():
        return shape
    sew = BRepBuilderAPI_Sewing(max(1e-6, SEW_REL * _diagonal(shape)))
    sew.Add(shape)
    sew.Perform()
    sewn = sew.SewedShape()
    ex = TopExp_Explorer(sewn, TopAbs_SHELL)
    shells = []
    while ex.More():
        shells.append(TopoDS.Shell(ex.Current()))
        ex.Next()
    if not shells:
        faces = TopExp_Explorer(sewn, TopAbs_FACE)
        if not faces.More():
            return sewn
        shell = TopoDS_Shell()
        builder = BRep_Builder()
        builder.MakeShell(shell)
        while faces.More():
            builder.Add(shell, faces.Current())
            faces.Next()
        shells = [shell]
    try:
        mk = BRepBuilderAPI_MakeSolid()
        for sh in shells:
            if not BRep_Tool.IsClosed_s(sh):
                return sewn
            sh.Closed(True)
            mk.Add(sh)
        solid = mk.Solid()
    except Exception:  # noqa: BLE001 - an open shell stays a shell
        return sewn
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, props)
    if props.Mass() < 0:
        solid.Reverse()
    return solid


def _iges_unit_of(flag: int | None, unit_name: str | None) -> str | None:
    """Our unit name of an IGES unit flag (global parameter 14; flag 3: the name in parameter 15)."""
    if flag == 3 or flag is None:
        return _IGES_UNIT_NAMES.get(str(unit_name or "").strip().upper())
    return _IGES_UNIT_FLAGS.get(int(flag))


def _iges_unit(path: Path) -> str | None:
    """The unit of an IGES global section (parameter 14, or 15 for flag 3), None when unreadable or unknown."""
    try:
        lines = Path(path).read_text(encoding="latin-1").splitlines()
    except OSError:
        return None
    glob = "".join(line[:72] for line in lines if len(line) >= 73 and line[72] == "G")
    if not glob:
        return None
    delim = glob[2] if glob.startswith("1H") and len(glob) > 2 else ","
    fields, buf, i = [], "", 0
    while i < len(glob):
        m = re.match(r"(\d+)H", glob[i:])
        if m and (buf == ""):
            n = int(m.group(1))
            start = i + len(m.group(0))
            buf = glob[start : start + n]
            i = start + n
            continue
        ch = glob[i]
        if ch in (delim, ";"):
            fields.append(buf)
            buf = ""
        else:
            buf += ch
        i += 1
    try:
        return _iges_unit_of(int(fields[13]), fields[14] if len(fields) > 14 else None)
    except (IndexError, ValueError):
        return None


@reader("iges", exts=(".iges", ".igs"), produces=("brep",), units="file")
def read_iges(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """IGES through IGESControl_Reader (OCCT converts the global-section unit to mm); faces sewn into solids."""
    _require(ctx)
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESControl import IGESControl_Reader

    path = Path(path)
    name = sidecar.display_name(path)
    feature = sidecar.feature_of(opts)
    _init("iges")
    with _Statics({"xstep.cascade.unit": "MM"}):
        rd = IGESControl_Reader()
        if rd.ReadFile(str(path)) != IFSelect_RetDone:
            raise CadError("E_MODEL_LOAD", f"{name} is not a readable IGES file", _LOAD_FIX)
        flag, unit_name, unit_mm = _iges_global_unit(rd)
        rd.TransferRoots()
        shape = rd.OneShape()
    if shape is None or shape.IsNull():
        raise CadError("E_MODEL_LOAD", f"{name} holds no shapes", _LOAD_FIX)
    header_unit = _iges_unit_of(flag, unit_name)
    if header_unit is None and unit_mm:  # a unit known to OCCT by its factor only
        header_unit = next((k for k, v in sidecar.UNIT_MM.items() if math.isclose(v, unit_mm, rel_tol=1e-9)), None)
    if header_unit is None:
        header_unit = "mm"
        if ctx is not None:
            ctx.warn(
                "W_UNITS_ASSUMED",
                f"{name}: IGES unit flag {flag} ({unit_name or 'no name'}) is not known; read as mm",
                units="mm",
            )
    record = sidecar.read_record_file(path)
    _record_dep(ctx, path)
    u = sidecar.resolve_units(units, declared=header_unit, declared_source="iges_header", ctx=ctx)
    sidecar.warn_assumed(ctx, name, u)
    factor = u.scale / sidecar.UNIT_MM[header_unit] if units else 1.0
    model = _model_from(_scaled(_sew_solid(shape), factor), {}, feature)
    meta = _meta("iges", path, u, "none")
    model = model.evolve(meta=meta, provenance=_provenance("iges", u, path))  # type: ignore[assignment]
    out, how = _finish(model, path, record, how_names="none", feature=feature, ctx=ctx)
    _warn_not_solid(out, ctx, name)
    return out.evolve(meta={**meta, "restored": how})


def _iges_global_unit(rd: Any) -> tuple[int | None, str | None, float | None]:
    """(unit flag, unit name, mm per file unit) of the global section OCCT read; Nones when unavailable."""
    try:
        gs = rd.IGESModel().GlobalSection()
        name = gs.UnitName()
        text = name.ToCString() if name is not None and not name.IsEmpty() else None
        return int(gs.UnitFlag()), text, float(gs.UnitValue())
    except Exception:  # noqa: BLE001 - the text parser of io.info is the fallback
        return None, None, None


@writer("iges", exts=(".iges", ".igs"), accepts=("brep",))
def write_iges(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """IGES 5.3 through IGESControl_Writer in BRep mode (MSBO solids: curved solids read back as solids; faces mode
    leaves gaps), unit from units=; names, tags and intents in the sidecar."""
    _require(ctx)
    from OCP.IGESControl import IGESControl_Writer
    from OCP.TCollection import TCollection_HAsciiString

    path = Path(path)
    shape = _shape_for(model, str(opts.get("sheet", "solid")))
    _init("iges")
    with _Statics({"write.iges.brep.mode": 1}):
        wr = IGESControl_Writer(_IGES_WRITE_UNIT[units], 1)
        # OCCT enters the login name of this computer as the author. An exchange file goes to other people.
        header = wr.Model().GlobalSection()
        header.SetAuthorName(TCollection_HAsciiString("CAD_For_AI"))
        wr.Model().SetGlobalSection(header)
        wr.AddShape(shape)
        wr.ComputeModel()
        if not wr.Write(str(path)):
            raise CadError("E_MODEL_LOAD", f"cannot write {path.name}", "check that the folder is writable")
    side = None
    if bool(opts.get("sidecar", True)):
        side = sidecar.write_record_file(path, _record(model, path, units))
    return {"bytes": path.stat().st_size, "faces": _faces_of(shape).Extent(), "sidecar": side}


# --- BREP ------------------------------------------------------------------------------------------------------------


@reader("brep", exts=(".brep", ".brp"), produces=("brep",), units="none")
def read_brep(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """OCCT BREP text through BRepTools.Read_s; no units in the format (mm assumed with W_UNITS_ASSUMED unless the
    sidecar or units= names them)."""
    _require(ctx)
    import io

    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape

    path = Path(path)
    name = sidecar.display_name(path)
    feature = sidecar.feature_of(opts)
    shape = TopoDS_Shape()
    try:
        BRepTools.Read_s(shape, io.BytesIO(path.read_bytes()), BRep_Builder())
    except Exception as exc:
        raise CadError("E_MODEL_LOAD", f"{name} is not a readable BREP file ({exc})", _LOAD_FIX) from exc
    if shape.IsNull():
        raise CadError("E_MODEL_LOAD", f"{name} holds no shape", _LOAD_FIX)
    record = sidecar.read_record_file(path)
    _record_dep(ctx, path)
    ok = record is not None and record.get("digest") == sidecar.file_sha256(path)
    u = sidecar.resolve_units(units, record=record, record_ok=ok, ctx=ctx)
    sidecar.warn_assumed(ctx, name, u)
    model = _model_from(_scaled(shape, u.scale), {}, feature)
    meta = _meta("brep", path, u, "none")
    model = model.evolve(meta=meta, provenance=_provenance("brep", u, path))  # type: ignore[assignment]
    out, how = _finish(model, path, record, how_names="none", feature=feature, ctx=ctx)
    _warn_not_solid(out, ctx, name)
    return out.evolve(meta={**meta, "restored": how})


@writer("brep", exts=(".brep", ".brp"), accepts=("brep",))
def write_brep(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """The canonical OCCT BREP text (no triangulation, fixed format version) and a sidecar with units and names."""
    _require(ctx)
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.model import atomic_write_bytes

    path = Path(path)
    shape = _shape_for(model, str(opts.get("sheet", "solid")))
    shape = _scaled(shape, 1.0 / sidecar.UNIT_MM[units])
    data = BrepModel(shape=shape).brep_bytes()
    atomic_write_bytes(path, data)
    side = None
    if bool(opts.get("sidecar", True)):
        side = sidecar.write_record_file(path, _record(model, path, units))
    return {"bytes": len(data), "faces": _faces_of(shape).Extent(), "sidecar": side}


def info_iges(path: Path) -> dict[str, Any]:
    """io.info of an IGES file from its text: global-section unit, directory entries (entities), version."""
    lines = Path(path).read_text(encoding="latin-1").splitlines()
    directory = sum(1 for line in lines if len(line) >= 73 and line[72] == "D")
    return {"units_declared": _iges_unit(Path(path)), "entities": directory // 2, "version": "IGES"}


def info_brep(path: Path) -> dict[str, Any]:
    """io.info of an OCCT BREP file: the format line and the face count (OCP when importable)."""
    head = Path(path).read_bytes()[:256].decode("latin-1")
    version = re.search(r"CASCADE Topology V(\d+)", head)
    faces = None
    try:
        import io as _io

        from OCP.BRep import BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.TopoDS import TopoDS_Shape

        shape = TopoDS_Shape()
        BRepTools.Read_s(shape, _io.BytesIO(Path(path).read_bytes()), BRep_Builder())
        faces = _faces_of(shape).Extent()
    except Exception:  # noqa: BLE001 - io.info works without OCP (no face count then)
        faces = None
    return {
        "units_declared": None,
        "faces": faces,
        "objects": 1,
        "version": f"V{version.group(1)}" if version else None,
    }


def shell_surface(model: Model, tol_mm: float, angle_deg: float) -> Model:
    """The zero-thickness reference shell of a sheet-metal B-rep (or any open B-rep) as a SurfaceModel: triangles of
    BRepMesh_IncrementalMesh on a copy, labelled by face (names kept)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    from cad_for_ai.kernel.surface import SurfaceModel

    shape = model.shape  # type: ignore[attr-defined]
    copier = BRepBuilderAPI_Copy(shape, True, False)
    copy = copier.Shape()
    BRepMesh_IncrementalMesh(copy, float(tol_mm), False, math.radians(float(angle_deg)), False)
    own = _faces_of(shape)
    copies = _faces_of(copy)
    pts_all, tri_all, lab_all = [], [], []
    offset = 0
    for i in range(1, own.Extent() + 1):
        face = TopoDS.Face(copier.ModifiedShape(own.FindKey(i)))
        if copies.FindIndex(face) <= 0:
            continue
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None or tri.NbTriangles() == 0:
            continue
        pts = np.array([[tri.Node(j).X(), tri.Node(j).Y(), tri.Node(j).Z()] for j in range(1, tri.NbNodes() + 1)])
        if not loc.IsIdentity():
            pts = pts @ _trsf_matrix(loc.Transformation())[:3, :3].T + _trsf_matrix(loc.Transformation())[:3, 3]
        tris = np.array([tri.Triangle(j).Get() for j in range(1, tri.NbTriangles() + 1)], dtype=np.int64) - 1
        if face.Orientation() == TopAbs_REVERSED:
            tris = tris[:, [0, 2, 1]]
        pts_all.append(pts)
        tri_all.append(tris + offset)
        lab_all.append(np.full(len(tris), i, dtype=np.uint32))
        offset += len(pts)
    if not tri_all:
        raise CadError("E_GEOM_EMPTY", "the shell tessellated to no triangles", "check the model with model.info")
    verts, inv = np.unique(np.vstack(pts_all), axis=0, return_inverse=True)
    tris = inv.reshape(-1)[np.vstack(tri_all)]
    names = NameTable({i + 1: n for i, n in model.names.items()})
    return SurfaceModel(
        verts=verts,
        tris=tris.astype(np.uint32),
        labels=np.concatenate(lab_all),
        names=names,
        tags=model.tags,
        intents=model.intents,
        meta={k: v for k, v in model.meta.items() if k != "sheet"},
    )
