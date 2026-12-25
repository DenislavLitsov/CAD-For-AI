"""Print-in-place clearances (section 8.6): the Fit, polygon-exact solid helpers shared by the joints, and the fit
gauge geometry (print.fit_gauge).

Fit: clearances in mm measured square to the surfaces. radial = around pins and along 45 deg cones, face = between
flat faces sliding past each other, bridge = under ceilings the slicer bridges. Defaults come from the printer
profile's fit.pip_radial_mm, fit.pip_face_mm and fit.pip_bridge_mm; explicit values win.

Layers: where one part prints over the other, EMPTY_LAYERS layers have to stay empty between them, or they fuse. A gap
taken square to a 45 deg face is sqrt(2) times as high as it is wide. A profile can have thicker layers than its fits
were made for (it inherits them), so a fit that comes from the profile grows to what its layers need (least_fit). The
face fit lies beside the other part, except round the knuckles of a hinge with a stop. Powder and resin fill the gap,
so nothing has to be counted there (strand_layer).

Polygon-exact clearances: an n-gon pin of circumradius r inside an n-gon hole of the same phase is fit away from it
everywhere (parallel facets) when the hole's apothem is the pin's apothem plus the fit, i.e. the hole's circumradius
is r + fit / cos(pi / n). The same holds for revolved profiles: a revolution with n segments is, in each sector's
mid-plane, the profile scaled by cos(pi / n) in r, so offsetting the scaled profile gives exact facet gaps.

Fit gauge samples (one per fit, laid along x at a fixed pitch, smallest fit first; the plate of pins and slots has a
cut corner at that end, hinges come off the bed one by one and are told apart by 1, 2, 3 ... notches):
- pin: an n-gon pin (d 6, 2 mm proud of a 4 mm plate) standing in its hole; the pin's clearance is the fit;
- slot: a 4 mm key (10 mm long) in a slot through the plate, the fit on both sides and the fit + 1 mm at the ends;
- hinge: a small two-part pip hinge (lib/pip/hinge) whose radial fit is the sample's fit.
Every sample's faces are named <feature>.<role>[<fit>] (pin, hole, key, slot, ...), so min_gap between a sample's
two parts reads back its label.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards

__all__ = [
    "DEFAULTS",
    "EMPTY_LAYERS",
    "Fit",
    "GaugeSample",
    "fit_key",
    "gauge",
    "guaranteed_gap",
    "labelled",
    "least_fit",
    "low_gaps",
    "ngon_prism",
    "polygon_circumradius",
    "printer_gap",
    "round_up",
    "strand_layer",
    "sweep_stations",
    "union",
    "wider_for",
    "zone_grow",
]

DEFAULTS = {"radial": 0.35, "face": 0.45, "bridge": 0.6}
EMPTY_LAYERS = 2  # between two parts that print over each other
RISE = {"radial": math.sqrt(2.0), "face": math.sqrt(2.0), "bridge": 1.0}  # height of a gap over 45 deg faces, ceilings
SEGMENTS = 64  # n-gon segments of round parts
PLATE_MM = 4.0
PIN_R_MM = 3.0
PIN_PROUD_MM = 2.0
KEY_W_MM = 4.0
KEY_L_MM = 10.0
SLOT_END_MM = 1.0  # extra room at a key's ends beyond its fit
WALL_MM = 5.0  # material between neighbouring samples
NOTCH_MM = 2.0  # legs of the cut corner at the smallest fit


@dataclass(frozen=True)
class Fit:
    """Print-in-place clearances (mm), each taken normal to the two surfaces it separates."""

    radial: float = DEFAULTS["radial"]
    face: float = DEFAULTS["face"]
    bridge: float = DEFAULTS["bridge"]
    widened: tuple[str, ...] = ()  # the fits of the profile that its layers made wider

    @classmethod
    def from_printer(
        cls,
        profile: Any,
        radial: float | None = None,
        face: float | None = None,
        bridge: float | None = None,
        over: Iterable[str] = ("radial", "bridge"),
    ) -> Fit:
        """The printer profile's pip fits (fit.pip_radial_mm, fit.pip_face_mm, fit.pip_bridge_mm), explicit values
        first, the generic defaults when the profile has none. Fits in `over`, with which one part prints over the
        other, leave EMPTY_LAYERS of the profile's layers empty when they were not given (`widened` names those that
        had to grow for it)."""
        layer = strand_layer(profile)
        widened = []

        def pick(given: float | None, key: str) -> float:
            if given is not None:
                return float(given)
            value = _profile_get(profile, f"fit.pip_{key}_mm")
            fit = float(value) if isinstance(value, (int, float)) and value > 0 else DEFAULTS[key]
            if key not in over or fit >= least_fit(key, layer) - 1e-9:
                return fit
            widened.append(key)
            return round_up(least_fit(key, layer))

        picked = {key: pick(given, key) for key, given in (("radial", radial), ("face", face), ("bridge", bridge))}
        out = cls(**picked, widened=tuple(widened))
        for name in ("radial", "face", "bridge"):
            if not getattr(out, name) > 0:
                raise CadError(
                    "E_PARAM_RANGE", f"fit_{name}_mm must be > 0", f"pass fit_{name}_mm > 0", param=f"fit_{name}_mm"
                )
        return out


def _profile_get(profile: Any, key: str) -> Any:
    if profile is None:
        return None
    try:
        return profile.get(key) if hasattr(profile, "get") else profile[key]
    except (KeyError, TypeError):
        return None


def strand_layer(profile: Any) -> float:
    """The layer height of a printer that lays strands, which sag onto each other over a gap; 0 for powder and resin."""
    strands = (_profile_get(profile, "process") or "fdm") == "fdm"
    return float(_profile_get(profile, "layer_mm") or 0.0) if strands else 0.0


def printer_gap(profile: Any) -> float:
    """The gap that the printer keeps open between two parts beside each other: what is closer fuses (check.fdm)."""
    return float(_profile_get(profile, "fit.pip_radial_mm") or DEFAULTS["radial"])


def least_fit(key: str, layer_mm: float) -> float:
    """The least radial, face or bridge fit that leaves EMPTY_LAYERS layers empty where one part prints over the
    other."""
    return EMPTY_LAYERS * float(layer_mm) / RISE[key]


def round_up(value_mm: float) -> float:
    """A fit rounded up to 0.01 mm."""
    return math.ceil(float(value_mm) * 100.0 - 1e-6) / 100.0


def low_gaps(fit: Fit, layer_mm: float, keys: Iterable[str]) -> str | None:
    """What to say about the fits among `keys` that leave fewer than EMPTY_LAYERS layers empty; None when all do."""
    low = [key for key in keys if getattr(fit, key) < least_fit(key, layer_mm) - 1e-9]
    if not low:
        return None
    gaps = " and ".join(f"fit_{key}_mm {getattr(fit, key):g}" for key in low)
    better = " and ".join(f"fit_{key}_mm >= {round_up(least_fit(key, layer_mm)):g}" for key in low)
    where = " (part a does when its body is higher than the knuckles)" if low == ["face"] else ""
    return (
        f"{gaps} {'leaves' if len(low) == 1 else 'leave'} fewer than {EMPTY_LAYERS} layers of {float(layer_mm):g} mm "
        f"empty where one part prints over the other{where}, so they fuse: use {better}"
    )


def wider_for(fit: Fit, layer_mm: float, *keys: str) -> str:
    """What a summary adds behind the gaps `keys` when they are not the profile's, because of its layers."""
    return f" (for {EMPTY_LAYERS} layers of {float(layer_mm):g} mm)" if set(keys) & set(fit.widened) else ""


def fit_key(value: float) -> str:
    """The name key of a fit: its value in mm without trailing zeros (0.25, 0.3)."""
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    return text if text else "0"


# --- solid helpers ---------------------------------------------------------------------------------------------------


def labelled(m: manifold3d.Manifold, label: int) -> manifold3d.Manifold:
    """The manifold with every triangle labelled `label` (labels survive booleans and transforms)."""
    if m.is_empty():
        return m
    mm = m.to_mesh64()
    kw: dict[str, Any] = {
        "vert_properties": np.ascontiguousarray(np.asarray(mm.vert_properties, dtype=np.float64)),
        "tri_verts": np.ascontiguousarray(np.asarray(mm.tri_verts, dtype=np.uint64)),
        "face_id": np.full(len(mm.tri_verts), int(label), dtype=np.uint64),
    }
    if len(mm.merge_from_vert):
        kw["merge_from_vert"] = np.ascontiguousarray(np.asarray(mm.merge_from_vert, dtype=np.uint64))
        kw["merge_to_vert"] = np.ascontiguousarray(np.asarray(mm.merge_to_vert, dtype=np.uint64))
    return manifold3d.Manifold(manifold3d.Mesh64(**kw))


def union(parts: Iterable[manifold3d.Manifold | None]) -> manifold3d.Manifold:
    """Union of the non-empty parts (empty Manifold for none)."""
    items = [p for p in parts if p is not None and not p.is_empty()]
    if not items:
        return manifold3d.Manifold()
    return items[0] if len(items) == 1 else manifold3d.Manifold.batch_boolean(items, manifold3d.OpType.Add)


MEASURE_BAND_MM = 0.002  # kept below a designed gap in a clearance intent: twice measure.clearance's 0.001 mm band


def guaranteed_gap(fit_mm: float, shrink_mm: float) -> float:
    """The limit a generator writes into its clearance intent: the designed gap less what the n-gon facets lose
    between aligned poses (shrink_mm) and the measuring band, rounded down to 1e-4 mm, so the freshly built joint
    passes check.intent at every pose instead of sitting on its limit."""
    return math.floor((float(fit_mm) - float(shrink_mm) - MEASURE_BAND_MM) * 1e4 + 1e-9) / 1e4


SWEEP_SAG_MM = 0.002  # largest chord sagitta between two stations of a swept (hulled) cut


def sweep_stations(half_deg: float, reach_mm: float, sag_mm: float = SWEEP_SAG_MM) -> list[float]:
    """Angles from -half_deg to +half_deg (deg) spaced so that the chord between two stations of a point reach_mm
    from the turning axis stays within sag_mm of its arc: hulls of consecutive stations then miss less than sag_mm of
    the true swept region."""
    reach = max(float(reach_mm), float(sag_mm))
    step = math.degrees(2.0 * math.acos(max(-1.0, 1.0 - float(sag_mm) / reach)))
    count = max(2, math.ceil(2.0 * abs(float(half_deg)) / step - 1e-9))
    return [float(v) for v in np.linspace(-float(half_deg), float(half_deg), count + 1)]


ZONE_GROW_MM = 0.15  # how far a joint's solid zone grows past the parts it covers


def zone_grow(fit: Fit) -> float:
    """The zone growth of a joint: ZONE_GROW_MM, or half the smallest fit when that is less, so a zone never
    reaches the other part."""
    return min(ZONE_GROW_MM, 0.5 * min(fit.radial, fit.face, fit.bridge))


def polygon_circumradius(apothem: float, n: int) -> float:
    """Circumradius of the regular n-gon with this apothem."""
    return float(apothem) / math.cos(math.pi / int(n))


def ngon_prism(
    r: float, z0: float, z1: float, n: int = SEGMENTS, at: Sequence[float] = (0.0, 0.0)
) -> manifold3d.Manifold:
    """A regular n-gon prism of circumradius r (vertex 0 at angle 0) from z0 to z1 around (x, y)."""
    return manifold3d.Manifold.cylinder(float(z1) - float(z0), float(r), float(r), int(n)).translate(
        (float(at[0]), float(at[1]), float(z0))
    )


def drop_specks(m: manifold3d.Manifold, min_volume: float = 0.01) -> manifold3d.Manifold:
    """The bodies of at least min_volume mm3 (construction slivers of coplanar cuts dropped)."""
    if m.is_empty():
        return m
    pieces = [p for p in m.decompose() if p.volume() >= min_volume]
    if len(pieces) == 1:
        return pieces[0]
    return manifold3d.Manifold.batch_boolean(pieces, manifold3d.OpType.Add) if pieces else manifold3d.Manifold()


# --- the fit gauge ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class GaugeSample:
    """One sample: its fit, its x position and its two parts (the moving part and the part it moves in)."""

    fit_mm: float
    x_mm: float
    mover: manifold3d.Manifold
    holder: manifold3d.Manifold


def gauge(
    fits: Sequence[float], kind: str, names: dict[int, str], feature: str, hinge_builder: Any = None
) -> tuple[manifold3d.Manifold, list[GaugeSample]]:
    """The gauge solid (every sample, labelled; `names` receives label -> name) and its samples."""
    values = [float(f) for f in fits]
    if not values:
        raise CadError("E_PARAM_RANGE", "fits_mm is empty", "pass at least one fit, e.g. [0.2, 0.3]", param="fits_mm")
    bad = [f for f in values if not 0 < f <= 2.0]
    if bad:
        raise CadError(
            "E_PARAM_RANGE",
            f"fits must lie in (0, 2] mm: {bad[:3]}",
            "pass clearances such as 0.2 .. 0.6 mm",
            param="fits_mm",
            allowed=[0, 2],
        )
    keys = [fit_key(f) for f in values]
    if len(set(keys)) != len(keys):
        raise CadError("E_PARAM_RANGE", "fits_mm repeats a value", "list each fit once", param="fits_mm")
    order = sorted(range(len(values)), key=lambda i: values[i])
    label = iter(range(1, 10_000))

    def name(role: str, key: str | None = None) -> int:
        k = next(label)
        names[k] = f"{feature}.{role}" + (f"[{key}]" if key is not None else "")
        return k

    if kind == "pin":
        return _pin_gauge([values[i] for i in order], name)
    if kind == "slot":
        return _slot_gauge([values[i] for i in order], name)
    if kind == "hinge":
        if hinge_builder is None:
            raise CadError("E_INTERNAL", "the hinge gauge needs the hinge builder", "report it")
        return hinge_builder([values[i] for i in order], name)
    raise CadError("E_PARAM_RANGE", f"unknown gauge kind {kind!r}", "use pin, slot or hinge", param="kind")


def _notch(x0: float, y1: float, z1: float, label: int) -> manifold3d.Manifold:
    """A 45 deg corner notch at (x0, y1) marking the smallest fit's end."""
    reach = NOTCH_MM + 1.0  # the triangle stands 1 mm out of the plate on both sides
    tri = guards.section([np.array([(x0 - 1.0, y1 + 1.0), (x0 - 1.0, y1 - reach), (x0 + reach, y1 + 1.0)])])
    return labelled(manifold3d.Manifold.extrude(tri, z1 + 2.0).translate((0.0, 0.0, -1.0)), label)


def _pin_gauge(fits: list[float], name: Any) -> tuple[manifold3d.Manifold, list[GaugeSample]]:
    n = SEGMENTS
    pitch = 2.0 * PIN_R_MM + 2.0 * max(fits) + WALL_MM
    x_hi = (len(fits) - 1) * pitch + pitch / 2.0
    plate = labelled(
        manifold3d.Manifold.cube((x_hi + pitch / 2.0, pitch, PLATE_MM)).translate((-pitch / 2.0, -pitch / 2.0, 0.0)),
        name("plate"),
    )
    plate = plate - _notch(-pitch / 2.0, pitch / 2.0, PLATE_MM, name("mark"))
    holes, pins, samples = [], [], []
    apothem = PIN_R_MM * math.cos(math.pi / n)
    for k, f in enumerate(fits):
        key = fit_key(f)
        x = k * pitch
        hole = labelled(
            ngon_prism(polygon_circumradius(apothem + f, n), -1.0, PLATE_MM + 1.0, n, (x, 0.0)), name("hole", key)
        )
        pin = labelled(ngon_prism(PIN_R_MM, 0.0, PLATE_MM + PIN_PROUD_MM, n, (x, 0.0)), name("pin", key))
        holes.append(hole)
        pins.append(pin)
    holder = plate - union(holes)
    for k, (f, pin) in enumerate(zip(fits, pins)):
        samples.append(GaugeSample(fit_mm=f, x_mm=k * pitch, mover=pin, holder=holder))
    return union([holder, *pins]), samples


def _slot_gauge(fits: list[float], name: Any) -> tuple[manifold3d.Manifold, list[GaugeSample]]:
    pitch = KEY_W_MM + 2.0 * max(fits) + WALL_MM
    depth = KEY_L_MM + 2.0 * (max(fits) + SLOT_END_MM) + 2.0 * WALL_MM
    x_hi = (len(fits) - 1) * pitch + pitch / 2.0
    plate = labelled(
        manifold3d.Manifold.cube((x_hi + pitch / 2.0, depth, PLATE_MM)).translate((-pitch / 2.0, -depth / 2.0, 0.0)),
        name("plate"),
    )
    plate = plate - _notch(-pitch / 2.0, depth / 2.0, PLATE_MM, name("mark"))
    slots, keys, samples = [], [], []
    for k, f in enumerate(fits):
        key = fit_key(f)
        x = k * pitch
        w, length = KEY_W_MM + 2.0 * f, KEY_L_MM + 2.0 * (f + SLOT_END_MM)
        slot = manifold3d.Manifold.cube((w, length, PLATE_MM + 2.0)).translate((x - w / 2.0, -length / 2.0, -1.0))
        bar = manifold3d.Manifold.cube((KEY_W_MM, KEY_L_MM, PLATE_MM + PIN_PROUD_MM)).translate(
            (x - KEY_W_MM / 2.0, -KEY_L_MM / 2.0, 0.0)
        )
        slots.append(labelled(slot, name("slot", key)))
        keys.append(labelled(bar, name("key", key)))
    holder = plate - union(slots)
    for k, (f, bar) in enumerate(zip(fits, keys)):
        samples.append(GaugeSample(fit_mm=f, x_mm=k * pitch, mover=bar, holder=holder))
    return union([holder, *keys]), samples


def measured_gaps(samples: Sequence[GaugeSample], search_mm: float = 3.0) -> list[float]:
    """min_gap between each sample's moving part and its holder (kernel Manifold.min_gap)."""
    return [float(s.mover.min_gap(s.holder, float(search_mm))) for s in samples]


def names_table(names: Mapping[int, str]) -> dict[int, str]:
    """A plain copy (NameTable input)."""
    return {int(k): str(v) for k, v in names.items()}
