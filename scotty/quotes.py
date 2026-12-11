"""Machine shops' quotes on the parts list: a quote the user has (a PDF, an email) becomes numbers on its part, and, only
when the user says yes for that quote, those numbers go to Highland's rates index.

What is shared: the shop, its city, region and country, the date, currency, quantity, unit price, lead time, material,
process and finish, and the part's size read from its mesh (box, volume, area). Never the quote itself, the model or
a path on this computer. Highland holds a quote that looks made up or whose words look written for an AI; nobody
outside Highland sees them.
"""
from __future__ import annotations

import json
import math
import re
import struct
import urllib.request
from datetime import date
from pathlib import Path

HIGHLAND = "https://highlandmetal.ca/api/site/shop-quote"
NAMES = ("shop", "city", "region", "country", "material", "process", "finish")
NAME = re.compile(r"^[\w .,'&()/#+-]{1,80}$")
WEB = re.compile(r"\bwww\.|\b[a-z0-9-]+\.(com|net|org|io|co|ca|us|uk|ru|cn|xyz|info|biz|app|dev|ai)\b", re.I)


def clean(quote):
    """The quote's fields, checked as Highland checks them. Raises ValueError saying what is wrong."""
    q = {}
    for k in NAMES:
        v = str(quote.get(k) or "").strip()[:80]
        if v and (not NAME.match(v) or WEB.search(v)):
            raise ValueError(f"{k}: a plain name, no links or symbols ({v!r})")
        if v:
            q[k] = v
    if "shop" not in q:
        raise ValueError("shop: the shop's name is needed")
    q["currency"] = str(quote.get("currency") or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", q["currency"]):
        raise ValueError("currency: three letters, like CAD or USD")
    q["qty"], q["unit_price"] = int(quote.get("qty") or 0), float(quote.get("unit_price") or 0)
    if not (1 <= q["qty"] <= 1_000_000 and 0 < q["unit_price"] < 1_000_000):
        raise ValueError("qty (1 to 1,000,000) and unit_price (over 0) are needed")
    if quote.get("lead_days") is not None:
        q["lead_days"] = int(quote["lead_days"])
        if not 0 <= q["lead_days"] <= 365:
            raise ValueError("lead_days: 0 to 365")
    if quote.get("quoted_on"):
        q["quoted_on"] = date.fromisoformat(str(quote["quoted_on"])).isoformat()
    return q


def stl_facts(path):
    """A mesh's box (mm, largest first), volume (cm3) and area (cm2), from a binary or text STL."""
    data = Path(path).read_bytes()
    n = struct.unpack("<I", data[80:84])[0] if len(data) >= 84 else -1
    if len(data) == 84 + 50 * n:
        tris = [struct.unpack("<9f", data[84 + 50 * i + 12:84 + 50 * i + 48]) for i in range(n)]
        tris = [(t[0:3], t[3:6], t[6:9]) for t in tris]
    else:
        v = [tuple(map(float, m.groups())) for m in
             re.finditer(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)]
        tris = [tuple(v[i:i + 3]) for i in range(0, len(v) - 2, 3)]
    if not tris:
        raise ValueError(f"no triangles in {path}")
    pts = [p for t in tris for p in t]
    box = sorted((max(p[k] for p in pts) - min(p[k] for p in pts) for k in range(3)), reverse=True)
    vol = area = 0.0
    for a, b, c in tris:
        u, w = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
        x = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
        area += math.hypot(*x) / 2
        vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    return dict(bbox_mm=[round(s, 1) for s in box], vol_cm3=round(abs(vol) / 1000, 2), area_cm2=round(area / 100, 2))


def add(design_path, part_id, quote):
    """Saves the checked quote on the part (its quotes list), and its unit price as the part's price if it has none.
    Returns (the quote as saved, the part)."""
    path = Path(design_path)
    d = json.loads(path.read_bytes())
    part = next((p for p in d.get("parts", []) if p["id"] == part_id), None)
    if part is None:
        raise ValueError(f"no part {part_id!r} in {design_path}")
    q = clean(quote)
    part.setdefault("quotes", []).append(q)
    if "price" not in part:
        part["price"] = q["unit_price"]
        part["price_from"] = f'{q["shop"]}, {q.get("quoted_on", "undated")} ({q["currency"]})'
    path.write_text(json.dumps(d, indent=1) + "\n")
    return q, part


def payload(q, part, design_path):
    """What Highland gets: the quote's numbers, and the part's size when it has a mesh. Nothing else."""
    body = {k: q[k] for k in (*NAMES, "currency", "qty", "unit_price", "lead_days", "quoted_on") if k in q}
    body.setdefault("material", part.get("material"))
    mesh = part.get("mesh")
    mesh = mesh[0] if isinstance(mesh, list) and mesh else mesh
    if isinstance(mesh, str) and mesh.lower().endswith(".stl"):
        f = Path(design_path).parent / mesh
        if f.exists():
            body["part"] = stl_facts(f)
    return {k: v for k, v in body.items() if v is not None}


def share(body, url=HIGHLAND):
    """Sends the numbers to Highland. Returns Highland's answer."""
    import truststore
    truststore.inject_into_ssl()
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "scotty-quotes"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")
