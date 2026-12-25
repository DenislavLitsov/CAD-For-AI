"""gcode.seams acceptance: seams counted on the face they start on, corner seams on both faces, and the
no_seam check's negative control."""

from __future__ import annotations

import pytest

from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers the toolpath fixtures
from cad_for_ai.ops.gcode import seams as _seams  # noqa: F401 - registers gcode.seams
from cad_for_ai.testing import call, envelope, fixture_model

BOX4 = "fixture:box:x_mm=20,y_mm=20,z_mm=4"


def _counts(res: object) -> dict[str, int]:
    return {ref: n for ref, n in res.data["seams"]["rows"]}  # type: ignore[attr-defined]


def test_seams_counted_on_the_start_face() -> None:
    """20 layers whose outer walls start mid-way along side +x: in each layer plane every seam lies w/2 = 0.225 mm
    from the outline of box.side[+x] (within near 0.25) and 10 mm from the other sides; the top and bottom faces
    lie in no layer plane, so they carry no seam even where the first (mid-height 0.1) and last (3.9) layers
    come within 0.25 mm of them."""
    res = call("gcode.seams", toolpath="fixture:gcode_box:z_mm=4,seam=+x", model=BOX4, near_mm=0.25)
    assert _counts(res) == {"box.side[+x]": 20}
    assert res.data["seams_on_tagged_faces"] == 0 and not res.checks


def test_corner_seam_counts_on_both_faces() -> None:
    """Seams at the +x+y corner lie 0.225 mm from side[+x] and from side[+y]: both count 20."""
    res = call("gcode.seams", toolpath="fixture:gcode_box:z_mm=4,seam=+x+y", model=BOX4, near_mm=0.25)
    counts = _counts(res)
    assert counts["box.side[+x]"] == 20 and counts["box.side[+y]"] == 20


def test_no_seam_intent_warns_and_clean_face_passes() -> None:
    """Negative control: a no_seam intent on box.side[+x] and seams starting there: 20 seams on tagged faces, the
    check warns with GCODE_SEAM_ON_FACE naming the face. Repaired (seams on side -x): 0, the check passes."""
    box, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=4)
    clean = box.evolve(intents=(Intent("front", "no_seam", ("box.side[+x]",), {}),))
    bad = call("gcode.seams", toolpath="fixture:gcode_box:z_mm=4,seam=+x", model=clean, near_mm=0.25)
    assert bad.data["seams_on_tagged_faces"] == 20 and bad.checks[0].status == "warn"
    assert bad.findings[0].code == "GCODE_SEAM_ON_FACE" and bad.findings[0].ref == "box.side[+x]"
    good = call("gcode.seams", toolpath="fixture:gcode_box:z_mm=4,seam=-x", model=clean, near_mm=0.25)
    assert good.data["seams_on_tagged_faces"] == 0 and good.checks[0].status == "pass" and not good.findings


def test_top_and_bottom_faces_carry_no_seams() -> None:
    """At the default near_mm 0.8 the seams of the first and last 4 layers lie within 0.8 mm of the bottom and the
    top in 3D, but seams map to the wall faces of their layer's outline (8.13: the nearest face): a no_seam intent
    on box.top counts 0 and passes, and a tag on the bed face (not a no_seam intent) raises nothing."""
    box, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=2)
    top = box.evolve(intents=(Intent("lid", "no_seam", ("box.top",), {}),))
    res = call("gcode.seams", toolpath="fixture:gcode_box:seam=+x", model=top)
    assert _counts(res) == {"box.side[+x]": 10}
    assert res.data["seams_on_tagged_faces"] == 0 and res.checks[0].status == "pass" and not res.findings
    tagged = box.evolve(tags={"mount": "box.bottom"})
    plain = call("gcode.seams", toolpath="fixture:gcode_box:seam=+x", model=tagged)
    assert plain.data["seams_on_tagged_faces"] == 0 and not plain.checks and not plain.findings
    assert plain.verdict is None


def test_unknown_seams_do_not_pass(ws: object) -> None:
    """Negative controls of the no_seam check: G-code without feature comments has no outer walls, so its seams are
    unknown: the check is unverifiable (value null, status warn) and W_GCODE_NO_WALLS warns, instead of passing
    with 0 seams; a no_seam target that selects no face warns W_INTENT_LOST and leaves the check unverifiable."""
    box, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=2)
    front = box.evolve(intents=(Intent("front", "no_seam", ("box.side[+x]",), {}),))
    text = "\n".join(ln for ln in synth.box_print(20, 20, 2).splitlines() if not ln.startswith(";TYPE:")) + "\n"
    tp = call("gcode.read", content=text, plate_transform=synth.plate((110, 110)).tolist()).models["out"]
    env = envelope("gcode.seams", toolpath=tp, model=front)
    assert env["checks"]["rows"][0][1:3] == ["warn", None] and env["verdict"] == "warn"
    assert "W_GCODE_NO_WALLS" in {w["code"] for w in env["warn"]}
    lost = box.evolve(intents=(Intent("front", "no_seam", ("box.side[+q]",), {}),))
    env = envelope("gcode.seams", toolpath="fixture:gcode_box:seam=+x", model=lost)
    assert env["checks"]["rows"][0][1:3] == ["warn", None] and env["verdict"] == "warn"
    assert "W_INTENT_LOST" in {w["code"] for w in env["warn"]}


@pytest.mark.brep
def test_no_seam_on_a_named_face_of_an_exact_part(ws: object) -> None:
    """20 seams on the side +x of an exact box. The requirement is on that side or on another one, and it was written with
    or without the part in front, by this version or by an older one, which stored the name with it."""
    ws.save(fixture_model("box", x_mm=20, y_mm=20, z_mm=4, kernel="brep")[0], "bx", op="test", result=None)  # type: ignore[attr-defined]
    for face, seams in (("box.side[+x]", 20), ("box.side[-x]", 0), ("box.side[-y]", 0), ("box.top", 0)):
        for front in ("", "bx::", "bx@v1::"):
            made = call("model.intent", model="bx@v1", kind="no_seam", targets=[front + face]).models["out"]
            assert made.intents[0].targets == (face,)
            old = made.evolve(intents=(Intent("old", "no_seam", (front + face,), {}),))
            for model in (made, old):
                came_from = ws.resolve("bx@v1").hash  # type: ignore[attr-defined]
                ws.save(model, "case", op="test", result=None, parent=came_from, seen=None)  # type: ignore[attr-defined]
                res = call("gcode.seams", toolpath="fixture:gcode_box:z_mm=4,seam=+x", model="case", near_mm=0.25)
                assert res.data["seams_on_tagged_faces"] == seams, (front, face)
                assert res.checks[0].status == ("warn" if seams else "pass")
    # stored with a part that has nothing to do with bx, the requirement is about bx: this part is not said to be clean
    stone = fixture_model("box", x_mm=20, y_mm=20, z_mm=4)[0].evolve(
        intents=(Intent("old", "no_seam", ("bx::box.side[-x]",), {}),)
    )
    ws.save(stone, "stone", op="test", result=None)  # type: ignore[attr-defined]
    told = envelope("gcode.seams", toolpath="fixture:gcode_box:z_mm=4,seam=+x", model="stone", near_mm=0.25)
    assert told["checks"]["rows"][0][:3] == ["gcode.seams_on_tagged_faces", "warn", None]
    assert "W_INTENT_LOST" in [w["code"] for w in told["warn"]] and "bx::box.side[-x]" in told["warn"][-1]["msg"]
