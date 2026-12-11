"""A report for a run, made from its run record: the same page the dashboard's Documents shows, drawn on this computer
by the site's own report-core.js (copied unchanged, run under Node) with the firm's look from a brand file. Each report
is one HTML file that stands alone (pictures inside, no script, nothing fetched) in the records folder's reports/,
beside an index.html that lists them all by month. Works offline; print it from a browser for a PDF.

The look: ~/.config/scotty/report-brand.json (company, lines, logo: a PNG, JPEG or WebP file's path, accent: #rrggbb,
font: sans, serif or mono, page: light or dark, paper: letter or a4, prefix, prepared, checked, approved, footer,
disclaimer), the same fields as Document settings in the dashboard.

send() is the one thing here that leaves the computer, and only when the user says so: the report's numbers and its
pictures go to their Documents at highlandmetal.ca. Never a CAD file, a path or the record itself.
"""
from __future__ import annotations

import base64
import html
import json
import math
import shutil
import subprocess
import time
from pathlib import Path

from . import offline, record

RUNNER = Path(__file__).with_name("report.mjs")
UNITS = {"N": "N", "Nm": "N·m", "mm": "mm", "mm2": "mm²", "mm3": "mm³", "m": "m", "m2": "m²", "ms": "m/s", "m_s": "m/s",
         "kg_s": "kg/s", "g_s": "g/s", "kg_m": "kg/m", "deg": "°", "pct": "%", "s": "s", "MPa": "MPa", "rpm": "rpm",
         "dB": "dB", "hz": "Hz", "Hz": "Hz", "kg": "kg", "g": "g", "W": "W"}
OWN_UNIT = {"contact_ms": "ms"}                        # _ms is metres a second everywhere but here
# The numbers a kind's report shows, as the dashboard picks them for a run on Highland's computers (the site's
# api/_lib/sim-case.js PICK: a test keeps the two the same). A kind not here shows its result's own top-level numbers.
PICK = {"airflow": [("Drag", "drag_N", "N"), ("Lift", "lift_N", "N"), ("Side force", "side_N", "N"), ("Drag area (CdA)", "cda_m2", "m²"),
                    ("Lift area (ClA)", "cla_m2", "m²"), ("Pitch-up moment", "pitch_up_Nm", "N·m"), ("Mach", "mach", ""), ("Cells", "cells", ""),
                    ("Drag swing, last fifth", "settled.drag_spread_pct", "%"), ("Drag change from the coarser mesh", "mesh_check.change_pct.drag", "%"),
                    ("Drag band from the mesh study, ±", "mesh_check.drag_gci.band_pct", "%")]}
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SEND_MAX = 3_000_000                                   # the site's limit on a report's pictures, in all
PICTURES = 6


def words(key: str) -> tuple[str, str]:
    """A result's key as a label and its unit: drag_N is ("Drag", "N"), fuel_g_s is ("Fuel", "g/s")."""
    parts = key.split("_")
    for n in (2, 1):
        unit = UNITS.get("_".join(parts[-n:])) if len(parts) > n else None
        if unit:
            return " ".join(parts[:-n]).capitalize(), OWN_UNIT.get(key, unit)
    return " ".join(parts).capitalize(), ""


def load(record_path: str) -> tuple[Path, dict]:
    p = Path(record_path).expanduser()
    try:
        rec = json.loads(p.read_bytes())
    except (OSError, ValueError):
        rec = None
    if not isinstance(rec, dict) or "tool" not in rec or not isinstance(rec.get("result"), dict):
        raise ValueError(f"no run record at {p}: give a result's \"record\" path")
    return p, rec


def pictures_of(rec: dict, given: list[str] | None) -> list[Path]:
    """The pictures given, or the PNGs in the run's own folder (a run_dir or out_dir of its arguments or result)."""
    if given:
        got = [Path(g).expanduser() for g in given]
    else:
        dirs = [d.get(k) for d in (rec.get("args") or {}, rec["result"]) for k in ("run_dir", "out_dir")]
        got = [f for d in dict.fromkeys(x for x in dirs if isinstance(x, str) and x) for f in sorted(Path(d).expanduser().glob("*.png"))]
    out = []
    for f in got:
        if not (f.is_file() and f.suffix.lower() == ".png" and f.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"{f}: not a PNG picture")
        if f.name not in [x.name for x in out]:
            out.append(f)
    return out[:PICTURES]


def data(rec_p: Path, rec: dict, figures: list[str], model: str = "") -> dict:
    """The report's data, in the shape the dashboard keeps for a run: numbers, findings, how it was set up, the record."""
    res, args = rec["result"], rec.get("args") or {}

    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    def at(path):
        try:
            return record.pick(res, path)
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    kind = rec["tool"].removesuffix("_status")
    numbers = ([dict(label=label, value=at(path), unit=unit) for label, path, unit in PICK[kind] if num(at(path))] if kind in PICK
               else [dict(label=words(k)[0], value=v, unit=words(k)[1]) for k, v in res.items() if num(v)][:16])
    parts = res.get("parts") if isinstance(res.get("parts"), list) else []
    if len(parts) > 1:                                 # each solid's own drag: the report draws them as one chart
        numbers += [dict(label=f"Drag, {p.get('part')}", value=p["drag_N"], unit="N") for p in parts[:8] if isinstance(p, dict) and num(p.get("drag_N"))]
    findings = [f if isinstance(f, str) else (f.get("msg") or f.get("what") or "") if isinstance(f, dict) else ""
                for f in (res.get("findings") if isinstance(res.get("findings"), list) else [])]
    notes = [n for n in (res.get("notes") if isinstance(res.get("notes"), list) else []) if isinstance(n, str)]
    for k, u in (res.get("uncertainty") or {}).items() if isinstance(res.get("uncertainty"), dict) else []:
        if isinstance(u, dict) and isinstance(u.get("band_pct"), list) and len(u["band_pct"]) == 2:
            lo, hi = u["band_pct"]
            notes.append(f"{words(k.split('.')[-1])[0]}: benchmarks put the true value {lo:+g} % to {hi:+g} % from Scotty's ({u.get('basis', '')})")
    files = record.declared(args)
    f = Path(files[0]) if files else None
    ins = rec.get("inputs_sha256") or {}
    params = {k: v for k, v in args.items() if v not in (None, "", [], {}) and v not in files and k not in record.VOLATILE
              and (isinstance(v, (bool, int, float, str)) or (isinstance(v, list) and len(v) <= 3 and all(num(x) for x in v)))}
    m = rec.get("machine") or {}
    return dict(
        name=model or ((f.parent.name if f.stem in ("design", "assembly") else f.stem) if f else ""), kind=kind,
        kind_label=kind.replace("_", " ").capitalize(), started_at=rec.get("started_utc"),
        ended_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(rec_p.stat().st_mtime)), machine=f"This computer ({m.get('system', '')} {m.get('arch', '')})",
        numbers=numbers, findings=[x for x in findings if x][:12], notes=notes[:12], figures=figures,
        setup=dict(params=params, model=dict(type=f.suffix.lstrip(".").lower() if f else "",
                                             sha256=next((h for p, h in ins.items() if f and Path(p).name == f.name), None))),
        record=dict(local=True, record=rec_p.name, scotty=(rec.get("scotty") or {}).get("version"),
                    code_sha256=(rec.get("scotty") or {}).get("code_sha256"), result_sha256=rec.get("result_sha256")))


def address(f: Path) -> str:
    return f"data:{MIME[f.suffix.lower()]};base64,{base64.b64encode(f.read_bytes()).decode()}"


def brand() -> dict:
    """The firm's look from report-brand.json in Scotty's config folder; its logo is a picture file's path."""
    from .highland import CONFIG
    try:
        b = json.loads((CONFIG / "report-brand.json").read_bytes())
    except (OSError, ValueError):
        return {}
    b = b if isinstance(b, dict) else {}
    logo = str(b.pop("logo", "") or "")
    if logo.startswith("data:image/"):                 # as look_from_highland saves it
        b["logo"] = logo
    elif logo and (f := Path(logo).expanduser()).is_file() and f.suffix.lower() in MIME and f.stat().st_size <= 200_000:
        b["logo"] = address(f)
    return b


def look_from_highland(replace: bool = False, site=None) -> dict:
    """The look set in the dashboard's Document settings, saved as this computer's report-brand.json so reports made
    here match the ones there. Reads only; a brand file already here is kept unless replace."""
    from . import highland
    if offline.on():
        return dict(error="Scotty is offline (SCOTTY_OFFLINE): the look can't be fetched. Write report-brand.json by hand (docs/offline.md).")
    f = highland.CONFIG / "report-brand.json"
    if f.is_file() and not replace:
        return dict(error=f"{f} is already here: replace=true writes the dashboard's look over it")
    try:
        site = site or highland.Site()
        try:
            b = site.call("GET", "/api/portal/doc-look")["brand"]
        except highland.SiteError as e:
            ok, note = highland.signed_in_now() if e.status == 401 else (False, None)
            if not ok:
                return dict(error=note or str(e))
            b = site.call("GET", "/api/portal/doc-look")["brand"]
    except (OSError, KeyError, highland.SiteError) as e:
        return dict(error=f"Not fetched: {e}")
    if not isinstance(b, dict) or not any(b.get(k) for k in ("company", "logo", "accent", "prefix")):
        return dict(error="No look is set yet: set it at highlandmetal.ca/dashboard#settings (Document settings) first.")
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    f.write_text(json.dumps(b, indent=1), encoding="utf-8")
    return dict(saved=str(f), company=b.get("company", ""), prefix=b.get("prefix", ""), logo=bool(b.get("logo")),
                note="Reports made on this computer now take this look. Nothing was sent.")


def rev_name(n: int) -> str:
    """1 is A, 26 is Z, 27 is AA (as the dashboard's)."""
    s = ""
    while n > 0:
        s, n = chr(65 + (n - 1) % 26) + s, (n - 1) // 26
    return s


def number(b: dict, e: dict) -> str:
    return (f"{b['prefix']}-" if b.get("prefix") else "") + f"{e['run_at'][:4]}-{e['seq']:04d}"


def index(d: Path, book: dict, b: dict):
    """reports/index.html: every report of this records folder, newest first under its month."""
    rows, month = [], None
    for name, e in sorted(book.items(), key=lambda kv: kv[1]["run_at"], reverse=True):
        when = time.strptime(e["run_at"][:19], "%Y-%m-%dT%H:%M:%S")
        if (m := time.strftime("%B %Y", when)) != month:
            month = m
            rows.append(f'<tr><th colspan="6">{m}</th></tr>')
        stem = Path(name).stem
        revs = " ".join(f'<a href="{html.escape(stem)}-rev-{rev_name(i)}.html">Rev {rev_name(i)}</a>' for i in range(e["rev"], 0, -1))
        rows.append(f'<tr><td>{html.escape(number(b, e))}</td><td><a href="{html.escape(stem)}.html">{html.escape(e["title"])}</a></td>'
                    f'<td>{html.escape(e["kind"])}</td><td>{html.escape(e["model"])}</td><td>{time.strftime("%Y-%m-%d %H:%M", when)} UTC</td><td>{revs}</td></tr>')
    (d / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Reports</title><style>body{font:15px/1.5 system-ui,sans-serif;max-width:1040px;margin:40px auto;'
        'padding:0 20px;color:#16181d}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:8px 12px 8px 0;border-bottom:1px solid #e3e5e8}'
        'th[colspan]{padding-top:28px;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#6b7280}a{color:inherit}'
        'input{font:inherit;width:100%;max-width:420px;padding:8px 12px;border:1px solid #c9cdd3;border-radius:8px;margin:4px 0 8px}</style>'
        f'<h1>{html.escape(b.get("company") or "Reports")}</h1><p>Scotty\'s reports for the runs recorded in this folder. Open one and print it for a PDF.</p>'
        '<input id="q" type="search" placeholder="Search: title, model, simulation, number or date" aria-label="Search the reports">'
        f'<table><tr><th>Document</th><th>Title</th><th>Simulation</th><th>Model</th><th>Run</th><th>Issued</th></tr>{"".join(rows)}</table>'
        # the search: rows that don't hold every word go, and a month with none left goes with them (the page works without it)
        '<script>document.getElementById("q").oninput=function(){var w=this.value.toLowerCase().split(/\\s+/).filter(Boolean),m=null,n=0;'
        '[].forEach.call(document.querySelectorAll("tr"),function(r,i){if(!i)return;if(r.querySelector("th")){if(m)m.hidden=!n;m=r;n=0;return}'
        'var t=r.textContent.toLowerCase(),ok=w.every(function(x){return t.indexOf(x)>=0});r.hidden=!ok;n+=ok});if(m)m.hidden=!n}</script>', encoding="utf-8")


def make(record_path: str, title: str = "", summary: str = "", conclusions: str = "", notes: str = "",
         pictures: list[str] | None = None, issue: bool = False, model: str = "") -> dict:
    """Writes the run's report (and the folder's index) on this computer; issue: also the next revision, kept as it is."""
    try:
        rec_p, rec = load(record_path)
        figs = pictures_of(rec, pictures)
    except ValueError as e:
        return dict(error=str(e))
    node = shutil.which("node")
    if not node:
        return dict(error="node was not found: the report is drawn by Node.js (nodejs.org)")
    d = rec_p.parent / "reports"
    d.mkdir(exist_ok=True)
    book_p = d / "reports.json"                        # what the index lists, and each report's words and revision
    book = json.loads(book_p.read_bytes()) if book_p.is_file() else {}
    e = book.setdefault(rec_p.name, dict(seq=1 + max((x["seq"] for x in book.values()), default=0), rev=0, text={}))
    dat, b = data(rec_p, rec, [f.name for f in figs], model or e.get("model", "")), brand()
    e["text"] = {k: v or e["text"].get(k, "") for k, v in dict(summary=summary, conclusions=conclusions, notes=notes).items()}
    e.update(title=title or e.get("title") or f"{dat['kind_label']} report: {dat['name'] or 'untitled run'}", kind=dat["kind_label"],
             model=dat["name"], run_at=dat["ended_at"])
    doc = dict(seq=e["seq"], run_at=e["run_at"], data=dat, content=dict(title=e["title"], text=e["text"]), brand=b, shown=0)
    files = {}

    def draw(to: Path):
        r = subprocess.run([node, str(RUNNER)], input=json.dumps(dict(doc=doc, figs={f.name: address(f) for f in figs})),
                           capture_output=True, text=True, timeout=120, encoding="utf-8")
        if r.returncode:
            raise RuntimeError(r.stderr.strip()[-400:] or "the report was not drawn")
        to.write_text(r.stdout, encoding="utf-8")
        return str(to)
    try:
        files["report"] = draw(d / f"{rec_p.stem}.html")
        if issue:
            if e["rev"] >= 99:
                return dict(error="this report has 99 revisions, the most there are")
            doc.update(shown=e["rev"] + 1, issued_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            files["issued"] = draw(d / f"{rec_p.stem}-rev-{rev_name(e['rev'] + 1)}.html")
            e["rev"] += 1
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as x:
        return dict(error=str(x))
    book_p.write_text(json.dumps(book, indent=1), encoding="utf-8")
    index(d, book, b)
    return dict(files, index=str(d / "index.html"), number=number(b, e), revision=rev_name(e["rev"]) or "draft", pictures=[f.name for f in figs],
                note="One file each, pictures inside: open it in a browser and print for a PDF. Nothing was sent anywhere.")


def send_message(record_path: str) -> str:
    """What the user is asked before a report leaves this computer."""
    return (f"Send the report of {Path(record_path).name} to your Documents at highlandmetal.ca? Its numbers, findings, "
            "settings and pictures go; the CAD files stay on this computer.")


def send(record_path: str, pictures: list[str] | None = None, model: str = "", site=None) -> dict:
    """The run's report to the user's Documents at highlandmetal.ca (free): the data() above and its pictures, as many
    as fit the site's 3 MB. The same record sent again is the same report there."""
    from . import highland
    if offline.on():
        return dict(error="Scotty is offline (SCOTTY_OFFLINE): nothing is sent. report makes the file on this computer.")
    try:
        rec_p, rec = load(record_path)
        figs = pictures_of(rec, pictures)
    except ValueError as e:
        return dict(error=str(e))
    fit, left, size = [], [], 0
    for f in figs:
        ok = size + f.stat().st_size <= SEND_MAX
        (fit if ok else left).append(f)
        size += f.stat().st_size * ok
    body = dict(data=data(rec_p, rec, [f.name for f in fit], model),
                figures=[dict(name=f.name, png=base64.b64encode(f.read_bytes()).decode()) for f in fit])
    try:
        site = site or highland.Site()
        try:
            r = site.call("POST", "/api/portal/doc-local", body)
        except highland.SiteError as e:
            ok, note = highland.signed_in_now() if e.status == 401 else (False, None)
            if not ok:
                return dict(error=note or str(e))
            r = site.call("POST", "/api/portal/doc-local", body)
    except (OSError, highland.SiteError) as e:
        return dict(error=f"Not sent: {e}")
    return dict(sent=True, link=f"{site.base}/dashboard#docs/{r['id']}", already_there=bool(r.get("existing")),
                pictures=[f.name for f in fit], left_out=[f.name for f in left],
                note="In Documents it can be edited, given the firm's look, issued and printed. The CAD files were not sent.")
