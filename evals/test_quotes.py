"""A shop's quote on the parts list, and what is shared with Highland (made-up shop and part)."""
import http.server
import json
import struct
import threading

import pytest

from scotty import quotes

QUOTE = dict(shop="Northern Precision Ltd.", city="Kelowna", region="BC", country="Canada", quoted_on="2026-11-20",
             currency="cad", qty=10, unit_price=100, lead_days=15, material="6061-T6 aluminum", process="mill")


def box_stl(path, x, y, z, text=False):
    v = [(i * x, j * y, k * z) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]   # outward
    tris = [(v[a], v[b], v[c]) for q in quads for a, b, c in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]
    if text:
        path.write_text("solid b\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join(
            f"vertex {p[0]} {p[1]} {p[2]}\n" for p in t) + "endloop\nendfacet\n" for t in tris) + "endsolid b\n")
    else:
        path.write_bytes(b"\0" * 80 + struct.pack("<I", len(tris)) + b"".join(
            struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0) for t in tris))


@pytest.mark.parametrize("text", [False, True])
def test_part_size_from_its_mesh(tmp_path, text):
    box_stl(tmp_path / "b.stl", 10, 20, 30, text)
    assert quotes.stl_facts(tmp_path / "b.stl") == dict(bbox_mm=[30, 20, 10], vol_cm3=6.0, area_cm2=22.0)


def test_clean_refuses_links_and_markup():
    assert quotes.clean(QUOTE)["currency"] == "CAD"
    for bad in (dict(shop="Visit www.cheap-parts.com"), dict(city="<img src=x>"), dict(currency="dollars"),
                dict(unit_price=0), dict(qty=0), dict(lead_days=900), dict(shop="")):
        with pytest.raises(ValueError):
            quotes.clean({**QUOTE, **bad})


def design(tmp_path, **part):
    box_stl(tmp_path / "bracket.stl", 80, 40, 12)
    (tmp_path / "design.json").write_text(json.dumps(dict(parts=[dict(id="bracket", kind="made", mesh="bracket.stl",
                                                                       material="6061", process="CNC", **part)])))
    return tmp_path / "design.json"


def test_saved_on_the_part(tmp_path):
    p = design(tmp_path)
    q, part = quotes.add(p, "bracket", QUOTE)
    saved = json.loads(p.read_text())["parts"][0]
    assert saved["quotes"] == [q] and saved["price"] == 100 and "Northern Precision" in saved["price_from"]
    quotes.add(p, "bracket", {**QUOTE, "shop": "Other Shop", "unit_price": 80})
    assert json.loads(p.read_text())["parts"][0]["price"] == 100          # a price already set is the user's to change
    with pytest.raises(ValueError):
        quotes.add(p, "nope", QUOTE)


def test_only_the_numbers_are_sent(tmp_path):
    p = design(tmp_path)
    q, part = quotes.add(p, "bracket", {**QUOTE, "file": "/Users/me/secret/quote.pdf", "notes": "call Bob"})
    body = quotes.payload(q, part, p)
    assert set(body) <= {*quotes.NAMES, "currency", "qty", "unit_price", "lead_days", "quoted_on", "part"}
    assert "secret" not in json.dumps(body) and "bracket.stl" not in json.dumps(body)
    assert body["part"]["bbox_mm"] == [80, 40, 12]
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.handle_request, daemon=True).start()
    assert quotes.share(body, f"http://127.0.0.1:{s.server_port}/") == {"ok": True}
    assert got == [body]
