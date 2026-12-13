"""The grey picture the AI gets to look at: four views in one PNG of the size said, drawn from the mesh the tool has;
it rides after the text, which stays as it was; SCOTTY_PICTURES=off or a mesh that will not draw leaves the text alone."""
import asyncio
import base64
import json
import shutil
import struct
import time
import zlib

import numpy as np
import pytest

from scotty import picture, server, view
from scotty.drop_sim import box_tris

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def read_png(b):
    """An 8-bit grey PNG as picture.png writes it (every row filtered 'up') back to its pixels."""
    assert b[:8] == b"\x89PNG\r\n\x1a\n" and b[12:16] == b"IHDR" and b[-12:-8] == b"\0\0\0\0" and b[-8:-4] == b"IEND"
    w, h, depth, colour = struct.unpack(">IIBB", b[16:26])
    assert (depth, colour) == (8, 0)
    n = struct.unpack(">I", b[33:37])[0]
    assert b[37:41] == b"IDAT" and struct.unpack(">I", b[41 + n:45 + n])[0] == zlib.crc32(b[37:41 + n])
    rows = np.frombuffer(zlib.decompress(b[41:41 + n]), np.uint8).reshape(h, w + 1)
    assert (rows[:, 0] == 2).all()
    return np.cumsum(rows[:, 1:], 0, dtype=np.uint8)


def views(img):
    c = img.shape[0] // 2
    return [img[1:c, 1:c], img[1:c, c + 1:], img[c + 1:, 1:c], img[c + 1:, c + 1:]]     # front, side, top, iso


def box(g):
    """The drawn part's width and height in px."""
    y, x = np.nonzero(g < 250)
    return np.ptp(x) + 1, np.ptp(y) + 1


def call(tool, args, srv=server.mcp):
    from mcp.client.client import Client

    async def go():
        async with Client(srv) as c:
            return await c.call_tool(tool, args)
    return asyncio.run(go())


def two_boxes(tmp_path):
    d = tmp_path / "design.json"
    d.write_text(json.dumps(dict(parts=[dict(id="a", box=[40, 20, 10]), dict(id="b", box=[10, 10, 10], pos=[40, 0, 0])])))
    return str(d)


def test_a_cube_draws_as_four_views_at_one_scale():
    pos, tris = view.weld(box_tris(np.zeros(3), np.array([40.0, 20, 10])))
    img = read_png(picture.render(pos, tris))
    assert img.shape == (picture.SIZE, picture.SIZE) == (768, 768)
    front, side, top, iso = views(img)
    assert all((v < 250).mean() > 0.02 and (v == 255).mean() > 0.3 for v in (front, side, top, iso))   # drawn, on white
    assert not any(np.array_equal(a, b) for i, a in enumerate(views(img)) for b in views(img)[i + 1:])
    (fw, fh), (sw, sh), (tw, th) = box(front), box(side), box(top)       # 40 x 10, 20 x 10, 40 x 20 mm
    assert abs(fw - tw) <= 1 and abs(fh - sh) <= 1 and abs(sw - th) <= 1
    assert fw / fh == pytest.approx(4, rel=0.06) and tw / th == pytest.approx(2, rel=0.06)
    assert len(set(np.unique(iso[iso > 60]))) >= 3                       # its three faces are lit differently
    half = read_png(picture.render(pos, tris, size=384))
    assert half.shape == (384, 384)


def test_a_mesh_that_will_not_draw_says_so():
    pos, tris = view.weld(box_tris(np.zeros(3), np.ones(3)))
    for bad_pos, bad_tris in ((pos * np.nan, tris), (pos, tris + 100), (pos, tris[:0])):
        with pytest.raises(ValueError, match="no mesh"):
            picture.render(bad_pos, bad_tris)
    img = read_png(picture.render(pos * 0, tris))                         # every corner at one point: a blank sheet, no crash
    assert (img > 200).all()


def test_the_picture_rides_after_the_text_which_is_unchanged(tmp_path, monkeypatch):
    d = two_boxes(tmp_path)
    plain = json.dumps(server.show_model(d).structured_content)
    r = call("show_model", dict(path=d))
    assert [c.type for c in r.content] == ["text", "image"] and not r.is_error
    assert json.loads(r.content[0].text) == json.loads(plain) == r.structured_content
    assert r.content[1].mime_type == "image/png" and view.KEY in r.meta          # the app's 3D view is still there
    img = read_png(base64.b64decode(r.content[1].data))
    top = views(img)[2]
    assert img.shape == (768, 768) and len({int(top[190, x]) for x in (100, 335)} - {255}) == 2   # each part its own grey

    monkeypatch.setenv("SCOTTY_PICTURES", "off")
    off = call("show_model", dict(path=d))
    assert [c.type for c in off.content] == ["text"] and off.content[0].text == r.content[0].text and view.KEY in off.meta
    monkeypatch.delenv("SCOTTY_PICTURES")

    monkeypatch.setattr(picture, "render", lambda *a, **k: 1 / 0)         # a picture that fails costs the answer nothing
    broken = call("show_model", dict(path=d))
    assert [c.type for c in broken.content] == ["text"] and not broken.is_error and broken.content[0].text == r.content[0].text
    assert view.KEY in broken.meta


def test_an_stl_draws_from_what_the_viewer_shows(tmp_path):
    t = box_tris(np.zeros(3), np.array([30.0, 20, 10]))
    f = tmp_path / "b.stl"
    f.write_bytes(b"\0" * 80 + len(t).to_bytes(4, "little")
                  + b"".join(np.zeros(3, "<f4").tobytes() + x.astype("<f4").tobytes() + b"\0\0" for x in t))
    r = call("show_model", dict(path=str(f)))
    assert [c.type for c in r.content] == ["text", "image"]
    w, h = box(views(read_png(base64.b64decode(r.content[1].data)))[2])
    assert w / h == pytest.approx(30 / 20, rel=0.03) and w > 250          # seen from above, filling most of its view
    assert "error" in json.loads(call("show_model", dict(path="nothing.stl")).content[0].text)    # an error has no picture


def test_only_the_geometry_tools_carry_one():
    assert view.PICTURED == {"show_model", "build_cad", "run_model", "import_step", "assemble_in_blender"}
    assert view.PICTURED <= {t.name for t in asyncio.run(server.mcp.list_tools())}
    r = call("vibration_check", dict(modes=[120.0], hover_rpm=6000, full_rpm=9000))
    assert [c.type for c in r.content] == ["text"]


@needs_uv
def test_the_default_propeller_comes_back_with_its_picture(tmp_path):
    r = call("run_model", dict(model="propeller", out_dir=str(tmp_path)))
    assert [c.type for c in r.content] == ["text", "image"]
    out = json.loads(r.content[0].text)
    assert out["passed"] and out["design"] == str(tmp_path / "design.json")
    png = base64.b64decode(r.content[1].data)
    img = read_png(png)
    assert img.shape == (768, 768) and len(png) < 60_000
    front, side, top, iso = views(img)
    assert all((v < 250).mean() > 0.002 for v in (front, side, top, iso))
    assert not any(np.array_equal(a, b) for i, a in enumerate(views(img)) for b in views(img)[i + 1:])
    w, h = box(top)
    assert w / h > 4 and abs(w - 0.88 * 384) < 4                         # a blade across the view, tip to tip
    t = time.perf_counter()
    assert view.picture(out, {}) == png                                  # the same mesh gives the same picture
    assert time.perf_counter() - t < 2
