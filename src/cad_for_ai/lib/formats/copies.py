"""Copies of an object in a scene file: the items of a 3MF plate, the components of a STEP assembly.

The placement of a part in an assembly is a pure turn and shift. A file may also scale, shear or mirror a copy. That goes
into the shape of a part of its own, and the name of the part tells it ("clip_150pct", "clip_mirrored").
"""

from __future__ import annotations

import re

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = ["RIGID", "part_name", "shape_words", "slug", "split"]

RIGID = 1e-5  # a matrix this near to a pure turn is one that was written with a few digits
_NAME_MAX = 48
_MIRROR = np.diag([-1.0, 1.0, 1.0])
_OTHER = re.compile(r"[^a-z0-9_]")


def split(m4: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """(placement, shape) of a copy: its 4x4 matrix as a pure turn and shift after a 3x3 matrix with the scale, shear and
    mirror, None when it has none. Copies of the same shape get the same 3x3 matrix, whichever way they are turned: the
    symmetric square root of A^T A, with a mirror always in x."""
    lin = np.asarray(m4, dtype=np.float64)[:3, :3]
    if np.isfinite(m4).all():
        u, s, vt = np.linalg.svd(lin)
    if not np.isfinite(m4).all() or not s[2] > 1e-9 * s[0]:
        raise CadError(
            "E_MODEL_LOAD",
            "the file squeezes a copy of an object flat (a scale of 0 or no number in its matrix)",
            "give the copy a scale in every direction where the file was made, and export it again",
        )
    turn, shape = u @ vt, vt.T @ np.diag(s) @ vt
    if np.linalg.det(turn) < 0:
        turn, shape = turn @ _MIRROR, _MIRROR @ shape
    if np.abs(shape - np.eye(3)).max() <= RIGID:
        return np.array(m4, dtype=np.float64), None
    place = np.eye(4)
    place[:3, :3], place[:3, 3] = turn, np.asarray(m4)[:3, 3]
    return place, np.round(shape, 12) + 0.0


def shape_words(shape: np.ndarray | None) -> str:
    """How the name of a part tells the shape of `split`: "150pct", "100x100x300pct", "mirrored", "mirrored_50pct"."""
    if shape is None:
        return ""
    words = []
    if np.linalg.det(shape) < 0:
        words.append("mirrored")
        shape = _MIRROR @ shape
    along = np.diag(shape)
    near = RIGID * float(along.max())
    if np.abs(shape - np.diag(along)).max() > near:
        words.append("skewed")
    elif np.abs(along - 1.0).max() > near:
        same = np.ptp(along) <= near
        words.append("x".join(f"{100 * c:.6g}" for c in (along[:1] if same else along)) + "pct")
    return _OTHER.sub("_", "_".join(words))


def slug(text: str) -> str:
    """A name from a file as a part name: small letters, digits and _."""
    base = _OTHER.sub("_", text.lower()).strip("_") or "part"
    return base if base[0].isalpha() else "p" + base


def part_name(text: str, taken: set[str], ending: str = "") -> str:
    """The name of the next part, which goes to `taken`; `ending` (shape_words) stays readable on a long name."""
    ending = f"_{ending}" if ending else ""
    base = slug(text)[: _NAME_MAX - len(ending)] + ending
    name, k = base, 2
    while name in taken:
        name = f"{base}_{k}"
        k += 1
    taken.add(name)
    return name
