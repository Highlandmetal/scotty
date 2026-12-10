"""The 3D viewer (MCP Apps): the page is served as an app, the tools point at it, and the payload holds its mesh and
fields within the size the hosts take."""
import asyncio
import base64
import json

import numpy as np
import pytest

from scotty import hosted, server, view
from scotty.drop_sim import box_tris

APP = "text/html;profile=mcp-app"
CANTILEVER = "evals/cases/fea/cantilever.step"


def floats(f):
    return np.frombuffer(base64.b64decode(f["values"]), "<f4")


def mesh(p):
    q = np.frombuffer(base64.b64decode(p["positions"]), "<u2").reshape(-1, 3)
    pos = np.array(p["lo"]) + q / 65535 * (np.array(p["hi"]) - np.array(p["lo"]))
    tris = np.frombuffer(base64.b64decode(p["indices"]), "<u4" if p["index_bytes"] == 4 else "<u2").reshape(-1, 3)
    return pos, tris


def sphere(n):
    u, v = np.meshgrid(np.linspace(0, np.pi, n), np.linspace(0, 2 * np.pi, 2 * n))
    P = np.stack([np.sin(u) * np.cos(v), np.sin(u) * np.sin(v), np.cos(u)], -1) * 50
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    return view.weld(np.concatenate([np.stack([a, b, c], -2).reshape(-1, 3, 3), np.stack([a, c, d], -2).reshape(-1, 3, 3)]))


@pytest.mark.parametrize("srv", [server.mcp, hosted.mcp])
def test_the_page_is_an_app_resource(srv):
    r = {x.uri: x for x in asyncio.run(srv.list_resources())}[view.URI]
    assert r.mime_type == APP
    got = list(asyncio.run(srv.read_resource(view.URI)))[0]
    assert got.mime_type == APP and got.content.startswith("<!DOCTYPE html>")
    assert "ui/initialize" in got.content and "<script src" not in got.content     # self-contained: no CDN


def test_the_tools_point_at_the_page():
    def ui(srv):
        return {t.name for t in asyncio.run(srv.list_tools()) if (t.meta or {}).get("ui", {}).get("resourceUri") == view.URI}
    assert ui(server.mcp) == {"show_model", "stress_and_modes", "airflow", "airflow_status", "drop_study", "heat_check"}
    assert ui(hosted.mcp) == {"show_model"}
    assert set(view.BUILDERS) <= ui(server.mcp)


def test_a_small_mesh_comes_back_as_it_went():
    pos, tris = view.weld(box_tris(np.array([0, 0, 0]), np.array([40, 20, 10])))
    p = view.payload(pos, tris, {"x": (pos[:, 0], "mm")}, title="box", numbers={"a": 1})
    got_pos, got_tris = mesh(p)
    assert p["triangles"] == p["source_triangles"] == 12 and p["vertices"] == 8 and p["index_bytes"] == 2
    assert np.allclose(got_pos, pos, atol=40 / 65535) and (got_tris == tris).all()
    f = p["fields"][0]
    assert (f["name"], f["unit"], f["min"], f["max"]) == ("x", "mm", 0, 40) and np.allclose(floats(f), pos[:, 0])
    json.dumps(p)


def test_the_cut_keeps_the_peaks_and_the_size():
    pos, tris = sphere(300)                                              # 358 k triangles
    peak = np.exp(-np.sum((pos - [0, 0, 50]) ** 2, 1) / 4)                 # a sharp peak at the pole, as a stress riser
    p = view.payload(pos, tris, {"z": (pos[:, 2] * 3, "mm"), "peak": (peak * 100, "MPa")})
    assert p["source_triangles"] == len(tris) > view.MAX_TRIS >= p["triangles"] > view.MAX_TRIS / 2
    for f, full in zip(p["fields"], (pos[:, 2] * 3, peak * 100)):
        v = floats(f)
        assert np.isclose(v.min(), full.min()) and np.isclose(v.max(), full.max())   # the range is kept in the colours
        assert (f["min"], f["max"]) == (full.min(), full.max())
    got_pos, got_tris = mesh(p)
    assert got_tris.max() < len(got_pos) == p["vertices"]
    assert np.allclose(np.linalg.norm(got_pos, axis=1), 50, atol=1.5)    # still the sphere
    assert len(json.dumps(p)) < 1.5e6


def test_the_payload_rides_in_meta_and_the_text_is_unchanged(monkeypatch):
    from mcp.client.client import Client
    args = dict(modes=[120.0], hover_rpm=6000, full_rpm=9000)
    plain = json.loads(json.dumps(server.vibration_check(**args)))
    same = lambda r: {**json.loads(r.content[0].text), "record": None} == {**plain, "record": None}   # each call writes its own record

    async def call():
        async with Client(server.mcp) as c:
            return await c.call_tool("vibration_check", args)
    monkeypatch.setitem(view.BUILDERS, "vibration_check", lambda out, a: dict(message="x", seen=a["hover_rpm"]))
    r = asyncio.run(call())
    assert r.meta[view.KEY] == dict(message="x", seen=6000)
    assert "error" not in plain and same(r)
    monkeypatch.setitem(view.BUILDERS, "vibration_check", lambda out, a: 1 / 0)          # a broken picture costs nothing
    r = asyncio.run(call())
    assert not r.is_error and view.KEY not in (r.meta or {}) and same(r)


def test_show_model_reads_a_step():
    r = server.show_model(CANTILEVER)
    assert r.structured_content == dict(model="cantilever.step", size_mm=[200.0, 20.0, 10.0], triangles=12, shown_triangles=12)
    p = r.meta[view.KEY]
    assert p["fields"] == [] and np.allclose(mesh(p)[0].max(0), [200, 20, 10], atol=0.01)
    assert "error" in server.show_model("nothing.stl") and "error" in server.show_model(__file__)


def test_status_points_back_at_itself():
    v = view.airflow(dict(run_dir="/r", stage="solving (simpleFoam)", iteration=40, drag_now_N=1.5), {})
    assert v["refresh"] == dict(tool="airflow_status", arguments=dict(run_dir="/r")) and "iteration 40" in v["message"]
    assert view.airflow(dict(run_dir="/nowhere", speed_ms=20, drag_N=1, lift_N=0, cda_m2=0.1), {}) is None   # no skin written


def test_drop_paints_each_part(tmp_path):
    d = tmp_path / "d.json"
    d.write_text(json.dumps(dict(parts=[dict(id="a", box=[10, 10, 10]), dict(id="b", box=[10, 10, 10], pos=[20, 0, 0])])))
    p = view.drop(dict(parts=[dict(part="a", peak_g=40), dict(part="b", peak_g=90)]), dict(design_path=str(d)))
    pos, _ = mesh(p)
    v = floats(p["fields"][0])
    assert set(v[pos[:, 0] < 10]) == {40} and set(v[pos[:, 0] > 10]) == {90} and p["fields"][0]["unit"] == "g"
