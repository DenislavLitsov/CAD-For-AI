"""Drawing geometry, source revisions, printable bounds and PDF content."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.fixtures import build_bracket
from cad_for_ai.lib.draw.sheet import bounds
from cad_for_ai.testing import call, fixture_model


@pytest.mark.brep
def test_plate():
    model = build_bracket(holes=[(-18, -9), (13, 8)])
    drawing = call("draw.views", model=model, views=["top", "front", "right", "iso"], scale=1.5).models["out"]
    r = call("draw.auto_dims", model=model, target=drawing)
    assert r.data["fully_dimensioned"] and r.verdict == "pass"
    assert [(c.id, c.status) for c in r.checks] == [("draw.fully_dimensioned", "pass")]
    assert [row["value_mm"] for row in r.data["dims"]] == pytest.approx([60, 40, 10, -18, -9, 10, 13, 8, 8, 2, 2, 2, 2])
    out = r.models["out"]
    assert out.meta["hole_ids"] == {"hole.wall[0]": "H1", "hole.wall[1]": "H2"}
    assert "DIM" not in drawing.layers
    sizes = [e["value_mm"] for e in out.layers["DIM"] if e["type"] == "dim"]
    assert sizes == [60, 40]
    changed = build_bracket(holes=[(-10, -9), (13, 8)])
    with pytest.raises(CadError) as err:
        call("draw.auto_dims", model=changed, target=drawing)
    assert err.value.code == "E_PARAM_CONFLICT"


@pytest.mark.brep
def test_dimensioning_a_drawing_again_changes_nothing(ws):
    """The dimensions are added to the drawing, so its plain name means the dimensioned one from then on. The same call
    again finds them there: it gives the same answer and the same drawing, with what was added since."""
    from cad_for_ai import call as run

    ws.save(build_bracket(holes=[(-18, -9), (13, 8)]), "plate", op="test", result=None)
    run("draw.views", model="plate", views=["top"]).unwrap()
    given = {"target": "plate-views", "model": "plate"}
    first = run("draw.auto_dims", **given)
    again = run("draw.auto_dims", **given)
    assert again.ok, again.error
    assert first.models == again.models == {"out": "plate-views@v2"} and not again.meta["cached"]
    assert again.data == first.data and again.verdict == first.verdict == "pass"
    assert "had them already" in again.summary and "already" not in first.summary
    frame = {"kind": "flatness", "value_mm": 0.02, "ref": "plate.end"}
    run("draw.gdt", **given, frames=[frame]).unwrap()
    assert run("draw.auto_dims", **given).models == {"out": "plate-views@v3"}
    layers = ws.load("plate-views").layers
    assert len(layers["DIM"]) == len(ws.load("plate-views@v2").layers["DIM"]) and layers["GDT"]
    # of a part that has changed since, the drawing shows the old shape: that is still refused
    run("part.hole", model="plate", face="plate.end", at_mm=[[0, 0]], diameter_mm=4).unwrap()
    assert run("draw.auto_dims", **given).error.code == "E_PARAM_CONFLICT"


@pytest.mark.brep
def test_partial():
    solid = call("part.primitive", shape="box", size_mm=[40, 30, 8], feature="blk").models["out"]
    blind = call("part.hole", model=solid, face="blk.top", at_mm=[[0, 0]], diameter_mm=6, depth_mm=3).models["out"]
    view = call("draw.views", model=blind, views=["top"]).models["out"]
    r = call("draw.auto_dims", target=view, model=blind)
    assert not r.data["fully_dimensioned"] and r.verdict == "incomplete"
    assert [(c.id, c.status) for c in r.checks] == [("draw.fully_dimensioned", "warn")]
    assert not any(d["kind"] == "diameter" for d in r.data["dims"])
    with pytest.raises(CadError):
        call("draw.auto_dims", target="fixture:flat_square", model=blind)


@pytest.mark.brep
def test_frames():
    controls = [
        {"kind": "flatness", "value_mm": 0.02, "ref": "plate.end"},
        {"kind": "parallelism", "value_mm": 0.05, "ref": "plate.end", "datums": ["plate.start"]},
        {"kind": "position", "value_mm": 0.15, "ref": "hole.wall[0]", "datum": "plate.start"},
    ]
    r = call("draw.gdt", target="fixture:sketch_plate", model="fixture:bracket", frames=controls)
    assert [f["value_mm"] for f in r.data["frames"]] == [0.02, 0.05, 0.15]
    out = r.models["out"]
    assert out.meta["datum_letters"] == {"plate.start": "A"}
    assert len(out.meta["controls"]) == 3
    assert {e["type"] for e in out.layers["GDT"]} == {"line", "text", "polyline", "circle"}
    with pytest.raises(CadError):
        call("draw.gdt", target=out, model=build_bracket(hole_x_mm=10), frames=controls)


@pytest.mark.brep
@pytest.mark.parametrize(
    "req",
    [
        [],
        [{"kind": "position", "ref": "plate.start", "value_mm": 1}],
        [{"kind": "parallelism", "ref": "plate.end", "value_mm": 1}],
        [{"kind": "flatness", "ref": "no.face", "value_mm": 1}],
    ],
)
def test_invalid_frames(req):
    with pytest.raises(CadError) as exc:
        call("draw.gdt", target="fixture:sketch_plate", model="fixture:bracket", frames=req)
    assert exc.value.code != "E_INTERNAL"


@pytest.mark.parametrize(
    "size,w,h", [("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594), ("A0", 1189, 841)]
)
def test_sheet(size, w, h):
    r = call("draw.sheet", target="fixture:flat_square", size=size, title="Gauge")
    assert r.data["sheet_mm"] == [w, h]
    out = r.models["out"]
    assert bounds(out.layers) == pytest.approx([10, 10, w - 10, h - 10])
    assert out.meta["paper"] == size
    assert r.data["scale"] == max(s for s in (1, 2, 5, 10, 20, 50) if 50 * s <= h - 56)
    with pytest.raises(CadError):
        call("draw.sheet", target=out)


def test_scale():
    view = call("draw.views", model="fixture:box", views=["top"], scale=3).models["out"]
    dims = call("draw.dims", target=view).models["out"]
    r = call("draw.sheet", target=dims, scale=2)
    out = r.models["out"]
    x, y, u, v = bounds({"view": out.layers["VISIBLE_top"]})
    assert (u - x, v - y) == pytest.approx((20, 40))
    assert [e["value_mm"] for e in out.layers["DIM"]] == pytest.approx([10, 20])
    assert out.meta["views"]["top"]["offset_mm"] == pytest.approx([(x + u) / 2, (y + v) / 2])
    for change in [{"scale": 0}, {"scale": -1}, {"scale": 100}, {"title": "Too wide " * 40}]:
        with pytest.raises(CadError):
            call("draw.sheet", target=view, **change)


def test_pdf(ws):
    reader = pytest.importorskip("pypdf").PdfReader
    path = "docs/technical.pdf"
    first = call("draw.pdf", target="fixture:flat_square", path=path)
    assert first.files["out"] == path and first.data["bytes"] == (ws.root / path).stat().st_size
    pdf = reader(ws.root / path)
    assert len(pdf.pages) == 1
    page = pdf.pages[0]
    assert (float(page.mediabox.width), float(page.mediabox.height)) == pytest.approx(
        (210 * 72 / 25.4, 297 * 72 / 25.4), abs=0.001
    )
    assert len(page.images) == 0 and len(page.get_contents().get_data()) > 100
    sheet = call("draw.sheet", target="fixture:flat_square", title="Test (section A)", size="A3").models["out"]
    saved = call("draw.pdf", target=sheet, path=path)
    assert saved.data["page_mm"] == [420, 297] and saved.data["scale"] == 2
    page = reader(ws.root / path).pages[0]
    assert "Test (section A)" in page.extract_text()
    assert "2:1" in page.extract_text()
    assert float(page.mediabox.width) == pytest.approx(420 * 72 / 25.4, abs=0.001)
    (ws.root / path).unlink()
    call("draw.pdf", target=sheet, path=path)
    assert (ws.root / path).is_file()


def test_pdf_path(ws):
    for path in ["../bad.pdf", "oops.exe"]:
        with pytest.raises(CadError) as err:
            call("draw.pdf", target="fixture:flat_square", path=path)
        assert err.value.code in {"E_PATH_OUTSIDE", "E_PARAM_RANGE"}
        assert not (ws.root / path).exists()


@pytest.mark.brep
def test_a_tolerance_frame_names_the_face_not_the_part(ws) -> None:
    """The frame of a bore shows the number the hole has in the drawing and the name of the face, also when the part
    stands in front of it."""
    ws.save(fixture_model("bracket")[0], "plate", op="test", result=None)
    drawn = call("draw.auto_dims", target="fixture:sketch_plate", model="plate").models["out"]
    frames = []
    for front in ("", "plate::", "plate@v1::"):
        frame = {"kind": "position", "value_mm": 0.1, "ref": f"{front}hole.wall[0]", "datums": [f"{front}plate.end"]}
        res = call("draw.gdt", target=drawn, model="plate", frames=[frame])
        assert [row["ref"] for row in res.data["frames"]] == ["hole.wall[0]"]
        frames.append([e["s"] for layer in res.models["out"].layers.values() for e in layer if e["type"] == "text"])
    assert frames[0] == frames[1] == frames[2] and any("H1  /  hole.wall[0]" in s for s in frames[0])
