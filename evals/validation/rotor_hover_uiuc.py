"""rotor_hover against the UIUC Propeller Database's static tests, as widely as its measured geometry allows.

J.B. Brandt, R.W. Deters, G.K. Ananda, O.D. Dantsker and M.S. Selig, UIUC Propeller Database, Vols 1-4, University of
Illinois at Urbana-Champaign, retrieved 13 Dec 2026 from https://m-selig.ae.illinois.edu/props/propDB.html (volume 1:
Brandt & Selig, AIAA 2011-1255; volume 2: Deters, Ananda & Selig, AIAA 2014-2151).

Each prop is run from its measured chord and twist (<name>_geom.txt) at the lowest, the middle and the highest rpm of
its static run (<name>_static_<run>.txt), and CT and CP are scored against the measured ones.

- uiuc_props.json (beside this file) holds 35 of them, so the case runs with no network: the 19 whose airfoil is
  published (the DA4002, DA4022 and DA4052 printed props, all SDA1075: a pitch sweep from P/D 0.32 to 0.99 at 5 and 9 in,
  2, 3 and 4 blades, a wide blade and a tapered one), and 16 bought props from volume 1, one to three a family, whose
  sections are not published: Clark-Y is assumed, so their error is the method's and the wrong section's together.
- `--all` fetches every volume 1 prop with a measured geometry as well (77, one request every 0.6 s, kept in
  --cache) and prints the same statistics for all 96; nothing is saved to results/ (docs/validation.md has the table).

Resolution: the measured stations in, the model's own 60 elements. Nothing here is fitted: the drag factor is the one
fitted to the APC 10x5 on 10 Dec, and that prop is not among the 35
(--all includes it).
"""
import json
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, from_tests, save  # noqa: E402

from_tests()
from test_rotor import SDA1075, coords  # noqa: E402

from scotty import server  # noqa: E402

HERE = Path(__file__).parent
SITE = "https://m-selig.ae.illinois.edu/props"
LOW_RE = 20000                                   # at 75 % radius: under it the tool says its thrust is a lower bound
WIDE = 0.85                                      # chord / local radius: over it between 25 and 60 % radius the tool flags the blade


def table(text):
    return [[float(x) for x in line.split()[:3]] for line in text.splitlines()[1:] if line.strip()]


def fetched(cache):
    """Every volume 1 prop with a measured geometry and a static run, read from UIUC (and kept in cache)."""
    cache.mkdir(parents=True, exist_ok=True)

    def get(path):
        f = cache / Path(path).name
        if not f.exists():
            req = urllib.request.Request(f"{SITE}/volume-1/{path}", headers={"User-Agent": "validation-script"})
            f.write_bytes(urllib.request.urlopen(req, timeout=60).read())
            time.sleep(0.6)
        return f.read_text()

    index = get("propDB-volume-1.html")
    files = sorted(set(re.findall(r'href="(data/[^"]+?(?:_geom|_static_\w+)\.txt)"', index)))
    out = []
    for g in (f for f in files if f.endswith("_geom.txt")):
        name = Path(g).name[:-9]
        m = re.search(r"_(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)$", name)
        st = [f for f in files if Path(f).name.startswith(name + "_static_")]
        if not m or not st:
            continue
        pts = table(get(st[0]))
        out.append(dict(name=name, volume=1, blades=2, diameter_in=float(m.group(1)), pitch_in=float(m.group(2)),
                        airfoil="clarky", geometry=Path(g).name, static=Path(st[0]).name, stations=table(get(g)),
                        points=[pts[i] for i in sorted({0, len(pts) // 2, len(pts) - 1})]))
    return out


def run(props):
    """One row a measured point: the prop, its group, Re at 75 % radius, CT and CP errors in percent."""
    rows = []
    for p in props:
        d = p["diameter_in"] * 25.4
        st = [[r * d / 2, c * d / 2, b] for r, c, b in p["stations"]]
        airfoil = coords(SDA1075) if p["airfoil"] == "sda1075" else p["airfoil"]
        r = server.rotor_hover(d, st, blades=p["blades"], airfoil=airfoil, rpm=[x[0] for x in p["points"]])
        assert "error" not in r, (p["name"], r)
        wide = max(c / rr for rr, c, _ in p["stations"] if 0.25 <= rr <= 0.6)
        for (rpm, ct, cp), got in zip(p["points"], r["curve"]):
            rows.append(dict(name=p["name"], rpm=round(rpm), re_75=got["re_75"], pd=p["pitch_in"] / p["diameter_in"], wide=wide,
                             known=p["airfoil"] == "sda1075", ct=got["ct"], cp=got["cp"], ct_m=ct, cp_m=cp,
                             ect=err_pct(got["ct"], ct), ecp=err_pct(got["cp"], cp),
                             flagged=any("of the local radius" in n for n in r["notes"])))
    return rows


GROUPS = [
    ("section known, 2 blades, P/D under 0.6 (DA4002)", lambda r: r["known"] and r["wide"] < WIDE and r["name"].startswith("da4002") and r["pd"] < 0.6),
    ("section known, 2 blades, P/D 0.75 (DA4002)", lambda r: r["known"] and r["name"].startswith("da4002") and 0.6 < r["pd"] < 0.9),
    ("section known, 2 blades, P/D 0.98 (DA4002)", lambda r: r["known"] and r["name"].startswith("da4002") and r["pd"] > 0.9),
    ("section known, wide blade c/R 0.23, 2 to 4 blades (DA4022)", lambda r: r["name"].startswith("da4022")),
    ("section known, all but the flagged wide-root blades", lambda r: r["known"] and r["wide"] < WIDE),
    ("section assumed Clark-Y (volume 1), all but the flagged", lambda r: not r["known"] and r["wide"] < WIDE),
    ("flagged: chord over 0.85 of the local radius inboard", lambda r: r["wide"] >= WIDE),
]


def stats(rows):
    """mean, mean |error| and worst, for thrust and for power, a group; the points the tool trusts (Re >= 20,000)."""
    out = []
    for label, pick in GROUPS:
        g = [r for r in rows if pick(r) and r["re_75"] >= LOW_RE]
        if not g:
            continue
        for k, what in (("ect", "CT"), ("ecp", "CP")):
            v = [r[k] for r in g]
            out.append((f"{label}: {what} error over {len(g)} points, {len({r['name'] for r in g})} props",
                        round(statistics.mean(v), 1), round(statistics.mean(abs(x) for x in v), 1), max(v, key=abs)))
    low = [r["ect"] for r in rows if r["re_75"] < LOW_RE and r["wide"] < WIDE]
    if low:
        out.append((f"under Re 20,000 at 75 % radius: CT error over {len(low)} points", round(statistics.mean(low), 1),
                    round(statistics.mean(abs(x) for x in low), 1), max(low, key=abs)))
    return out


def main(argv=()):
    t0 = time.time()
    props = json.loads((HERE / "uiuc_props.json").read_text())["props"]
    if "--all" in argv:
        cache = Path(argv[argv.index("--cache") + 1]) if "--cache" in argv else HERE / ".uiuc"
        props = [p for p in props if p["volume"] == 2] + fetched(cache)
    rows = run(props)
    s = stats(rows)
    if "--all" in argv:
        for label, mean, mag, worst in s:
            print(f"{label}: mean {mean:+.1f} %, mean |error| {mag:.1f} %, worst {worst:+.1f} %")
        for lo, hi in ((0, 35e3), (35e3, 60e3), (60e3, 1e9)):
            g = [r for r in rows if lo <= r["re_75"] < hi and r["re_75"] >= LOW_RE and r["wide"] < WIDE]
            print(f"Re {max(lo, LOW_RE) / 1e3:.0f}k-{hi / 1e3:.0f}k: {len(g)} points, CT {statistics.mean(r['ect'] for r in g):+.1f} %, CP {statistics.mean(r['ecp'] for r in g):+.1f} %")
        for lo, hi in ((0, 0.55), (0.55, 0.8), (0.8, 9)):
            g = [r for r in rows if lo <= r["pd"] < hi and r["re_75"] >= LOW_RE and r["wide"] < WIDE]
            print(f"P/D {lo}-{hi}: {len(g)} points, CT {statistics.mean(r['ect'] for r in g):+.1f} %, CP {statistics.mean(r['ecp'] for r in g):+.1f} %")
        print(json.dumps([dict(name=r["name"], rpm=r["rpm"], re_75=r["re_75"], ect=r["ect"], ecp=r["ecp"], flagged=r["flagged"]) for r in rows]))
        return rows
    out = []
    for r in rows:
        out.append(dict(quantity=f"{r['name']} at {r['rpm']} rpm: CT", published=r["ct_m"], scotty=r["ct"], error_pct=r["ect"], re_75=r["re_75"]))
        out.append(dict(quantity=f"{r['name']} at {r['rpm']} rpm: CP", published=r["cp_m"], scotty=r["cp"], error_pct=r["ecp"]))
    for label, mean, mag, worst in s:
        out.append(dict(quantity=f"{label}: mean |error| (%)", published=0, scotty=mag, error_pct=None, mean_pct=mean, worst_pct=worst))
    flagged = sorted({r["name"] for r in rows if r["flagged"]})
    out.append(dict(quantity="props the tool flags as too wide inboard", published=None, scotty=", ".join(flagged), error_pct=None))
    save("rotor_hover_uiuc", out, t0)
    return rows


if __name__ == "__main__":
    main(sys.argv[1:])
