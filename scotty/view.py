"""Scotty's 3D viewer (MCP Apps, docs/hosted.md): the ui://scotty/viewer page, and the payload a tool's result carries
for it in _meta (hidden from the model): the model's surface cut to at most MAX_TRIS triangles, with each result painted
on it per vertex (a field: name, unit, min, max). Hosts without MCP Apps never see any of it: the tool's text is as before.

Positions ride as uint16 across the model's box, indices as uint16 or uint32, fields as float32, all base64.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

URI = "ui://scotty/viewer"
KEY = "scotty/view"                  # the result's _meta key the page reads
MAX_TRIS = 50_000
HTML = Path(__file__).with_name("viewer.html")   # built from viewer/ (npm run build): three.js and the bridge inlined
# The tool's _meta: the standard key, and ChatGPT's older aliases (the page may call the status tools back).
TOOL_META = {"ui": {"resourceUri": URI}, "openai/outputTemplate": URI, "openai/widgetAccessible": True}


def resource():
    """The page as an MCP Apps resource. No csp: it loads nothing, so the host's default (no network) holds. No
    ui.domain: Claude and ChatGPT read that key differently, and the page needs no fixed origin; ChatGPT's own key
    names the app's domain."""
    from mcp.server.apps import APP_MIME_TYPE
    from mcp.server.mcpserver.resources import FileResource
    return FileResource(uri=URI, path=HTML, name="scotty-viewer", title="Scotty 3D viewer", mime_type=APP_MIME_TYPE,
                        description="The model in 3D with the results painted on it",
                        meta={"ui": {"prefersBorder": False}, "openai/widgetDomain": "https://scotty.highlandmetal.ca",
                              "openai/widgetDescription": "The model in 3D, with the simulation's results painted on it."})


# ------------------------------------------------------------------------------------------------ the payload
def weld(tris):
    """Triangles [n, 3, 3] to shared vertices and indices."""
    import numpy as np
    p = np.asarray(tris, float).reshape(-1, 3)
    tol = max(float(np.ptp(p, 0).max()), 1e-9) * 1e-7
    _, first, inv = np.unique(np.round(p / tol).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    return p[first], inv.ravel().reshape(-1, 3)


def decimate(pos, tris, fields, cap=MAX_TRIS):
    """At most cap triangles by vertex clustering on a grid. Each cell's value is its vertex farthest from the field's
    mean, and the cells holding the field's min and max keep them, so the colours keep the peaks."""
    import numpy as np
    if len(tris) <= cap:
        return pos, tris, fields
    lo, size = pos.min(0), max(float(np.ptp(pos, 0).max()), 1e-9)
    n = max(4.0, np.sqrt(cap / 12) * 2)                                 # a closed surface: about 12 n^2 triangles
    while True:
        _, inv = np.unique(np.floor((pos - lo) / size * n).astype(np.int64), axis=0, return_inverse=True)
        inv = inv.ravel()
        t = inv[tris]
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
        _, keep = np.unique(np.sort(t, 1), axis=0, return_index=True)
        t = t[np.sort(keep)]
        if len(t) <= cap:
            break
        n *= min(0.9, 0.97 * np.sqrt(cap / len(t)))
    m = int(inv.max()) + 1
    cnt = np.bincount(inv, minlength=m)
    p = np.stack([np.bincount(inv, pos[:, k], m) for k in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    out = {}
    for name, f in fields.items():
        order = np.lexsort((np.abs(f - f.mean()), inv))                  # by cell, then distance from the mean
        last = order[np.r_[np.nonzero(np.diff(inv[order]))[0], len(order) - 1]]
        v = f[last]
        v[inv[f.argmin()]], v[inv[f.argmax()]] = f.min(), f.max()
        out[name] = v
    used = np.unique(t)                                                  # only the cells a triangle still uses
    re = np.full(m, -1)
    re[used] = np.arange(len(used))
    return p[used], re[t], {k: v[used] for k, v in out.items()}


def b64(a):
    return base64.b64encode(a.tobytes()).decode()


def payload(pos, tris, fields=None, title="", numbers=None, units="mm", cap=MAX_TRIS, **extra) -> dict:
    """The viewer's payload: pos [n, 3] in mm, tris [m, 3] vertex indices, fields {name: (values per vertex, unit)}."""
    import numpy as np
    pos, tris = np.asarray(pos, float), np.asarray(tris, np.int64).reshape(-1, 3)
    fields = fields or {}
    units_of = {k: u for k, (_, u) in fields.items()}
    vals = {k: np.asarray(v, float) for k, (v, _) in fields.items()}
    rng = {k: (float(v.min()), float(v.max())) for k, v in vals.items() if len(v)}   # the whole field's, before the cut
    n0 = len(tris)
    pos, tris, vals = decimate(pos, tris, vals, cap)
    lo, hi = pos.min(0), pos.max(0)
    q = np.round((pos - lo) / np.maximum(hi - lo, 1e-12) * 65535).astype("<u2")
    wide = len(pos) > 65535
    return dict(v=1, title=title, units=units, lo=lo.round(4).tolist(), hi=hi.round(4).tolist(), vertices=len(pos),
                triangles=len(tris), source_triangles=n0, positions=b64(q), index_bytes=4 if wide else 2,
                indices=b64(tris.astype("<u4" if wide else "<u2")),
                fields=[dict(name=k, unit=units_of[k], min=rng[k][0], max=rng[k][1], values=b64(v.astype("<f4")))
                        for k, v in vals.items()],
                numbers=numbers or {}, **extra)


# ------------------------------------------------------------------------------------------------ models
def step_mesh(path, timeout_s=600):
    """A STEP or IGES file's surface (OpenCascade, the site's reader): pos, tris."""
    import numpy as np
    from . import machining
    node = shutil.which("node")
    if not node:
        raise FileNotFoundError("node was not found: install Node.js from nodejs.org")
    js, wasm = machining.reader()
    from .cad import read_with
    try:
        r = read_with([node, str(Path(__file__).with_name("dfm") / "mesh.mjs"), str(js), str(wasm), str(path)], timeout_s)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{Path(path).name} was still being read after {timeout_s} s: too detailed to draw") from None
    if r.returncode:
        raise RuntimeError(f"{Path(path).name} was not read: {r.stderr.strip()[-500:]}")
    o = json.loads(r.stdout)
    return np.array(o["pos"], float).reshape(-1, 3), np.array(o["idx"], np.int64).reshape(-1, 3)


def design_mesh(design_path):
    """A design.json's parts, their meshes (or boxes) at pos as the airflow run places them: pos, tris, and each
    vertex's part id."""
    import numpy as np
    from .drop_sim import box_tris, read_stl
    design = Path(design_path)
    d = json.loads(design.read_bytes())
    soups, ids = [], []
    for p in d.get("parts", []):
        at = np.array(p.get("pos", (0, 0, 0)), float)
        files = [p["mesh"]] if isinstance(p.get("mesh"), str) else p.get("mesh") or []
        if files and all((design.parent / f).is_file() for f in files):
            t = np.concatenate([read_stl(design.parent / f) for f in files]) + at
        elif p.get("box"):
            t = box_tris(at - np.array(p["box"]) / 2, at + np.array(p["box"]) / 2)
        else:
            continue
        soups.append(t)
        ids += [p["id"]] * len(t)
    if not soups:
        raise ValueError("no part with a mesh or a box")
    soup = np.concatenate(soups)
    tri_part = np.array(ids, object)
    # each part welded on its own, so a vertex belongs to one part
    pos, tris, part, n = [], [], [], 0
    for pid in dict.fromkeys(ids):
        pp, tt = weld(soup[tri_part == pid])
        pos.append(pp), tris.append(tt + n), part.extend([pid] * len(pp))
        n += len(pp)
    return np.concatenate(pos), np.concatenate(tris), np.array(part, object)


def load(path, timeout_s=600):
    """A model file as pos, tris (mm): STL, STEP, IGES or a design.json."""
    from .drop_sim import read_stl
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".stl":
        return weld(read_stl(path))
    if ext in (".step", ".stp", ".iges", ".igs"):
        return step_mesh(path, timeout_s)
    if ext == ".json":
        return design_mesh(path)[:2]
    raise ValueError(f"{path.name}: the viewer reads STL, STEP, IGES or a design.json")


def model_payload(path, title="", timeout_s=600):
    import numpy as np
    pos, tris = load(path, timeout_s)
    size = np.ptp(pos, 0)
    return payload(pos, tris, title=title or Path(path).name,
                   numbers={"size_mm": [round(float(x), 2) for x in size], "triangles": int(len(tris))})


def parts_payload(design_path, rows, key, name, unit, title):
    """A design's parts, each painted with its row's value (drop_study's peak g, heat_check's peak C)."""
    import numpy as np
    pos, tris, part = design_mesh(design_path)
    val = {r["part"]: r[key] for r in rows if r.get(key) is not None}
    if not val:
        return None
    f = np.array([val.get(p, np.nan) for p in part], float)
    f[np.isnan(f)] = min(val.values())                                   # parts not in the result: the low end
    top = max(rows, key=lambda r: r.get(key) or -1e300)
    return payload(pos, tris, {name: (f, unit)}, title=title, numbers={f"highest {name}": f"{top[key]} {unit} ({top['part']})"})


# ------------------------------------------------------------------------------------------------ each tool's
def fea(out, args):
    """stress_and_modes: the skin's von Mises stress and deflection (fea.py writes it for a static run)."""
    import numpy as np
    f = out.get("surface_file")
    if not f or not Path(f).is_file():
        return None
    z = np.load(f)
    n = {"peak away from the holds": f"{out['peak_away_MPa']['von_mises']} MPa", "safety factor": out.get("safety_factor"),
         "max deflection": f"{out['max_deflection_mm']['value']} mm"}
    return payload(z["pos"], z["tris"], {"von Mises": (z["von_mises"], "MPa"), "deflection": (z["deflection"], "mm")},
                   title=Path(args.get("step", "")).name, numbers={k: v for k, v in n.items() if v is not None})


def running(tool, out):
    """A run still going: its stage, and the status tool to ask again (the page's Check again button)."""
    if out.get("status") != "started" and "stage" not in out:
        return None
    said = ", ".join(str(x) for x in (out.get("stage") or out.get("status"), out.get("iteration") and f"iteration {out['iteration']}",
                                       out.get("drag_now_N") is not None and f"drag {out['drag_now_N']} N") if x)
    return dict(message=f"Running: {said}", refresh=dict(tool=tool, arguments=dict(run_dir=out["run_dir"])))


def airflow(out, args):
    """airflow and airflow_status: the pressure on the skin once done (cfd.py samples it), else how far it has got."""
    if r := running("airflow_status", out):
        return r
    from . import cfd
    got = cfd.surface_pressure(out.get("run_dir", ""))
    if got is None:
        return None
    pos, tris, p = got
    q = 0.5 * cfd.RHO * out["speed_ms"] ** 2
    return payload(pos, tris, {"Cp": (p / q, ""), "pressure": (p, "Pa")}, title=f"Airflow at {out['speed_ms']} m/s",
                   numbers={"drag": f"{out['drag_N']} N", "lift": f"{out['lift_N']} N", "CdA": f"{out['cda_m2']} m2"})


def drop(out, args):
    return parts_payload(args["design_path"], out.get("parts", []), "peak_g", "peak g", "g", "Drop study")


def heat(out, args):
    return parts_payload(args["design_path"], out.get("parts", []), "peak_c", "peak temperature", "C", "Heat over the mission")


BUILDERS = {"stress_and_modes": fea, "airflow": airflow, "airflow_status": airflow, "drop_study": drop, "heat_check": heat}


# ------------------------------------------------------------------------------------------------ the tools
def result(out, view):
    """A tool's answer as the SDK would send it, plus the payload in _meta."""
    from mcp.server.mcpserver.utilities.func_metadata import _convert_to_content
    from mcp_types import CallToolResult
    return CallToolResult(content=_convert_to_content(out), structured_content=out, meta={KEY: view} if view else None)


PICTURED = {"show_model", "build_cad", "run_model", "import_step", "assemble_in_blender"}   # their answers carry a picture
PICTURE_TRIS = 400_000                   # drawn whole up to here (under a second); a finer mesh is cut first, as the viewer's
ONE_AT_A_TIME = threading.Lock()         # drawing takes memory; the hosted server has little


def pictures_on():
    return os.environ.get("SCOTTY_PICTURES", "").strip().lower() not in ("off", "0", "no", "false")


def picture(out, args, shown=None):
    """The PNG the AI gets to look at, from the mesh the tool already has: the design.json it wrote or was given (each
    part its own grey), else the 3D viewer's payload."""
    import numpy as np
    from . import picture as p
    design = out.get("design") or args.get("design_path") or args.get("path")
    if isinstance(design, str) and design.lower().endswith(".json"):
        pos, tris, part = design_mesh(design)
        if len(tris) > PICTURE_TRIS:                                     # the cut folds thin walls, so only when it must
            names = list(dict.fromkeys(part))
            pos, tris, f = decimate(pos, tris, {"part": np.array([names.index(x) for x in part], float)})
            part = f["part"]
    elif shown and shown.get("positions"):
        lo, hi = np.array(shown["lo"]), np.array(shown["hi"])
        pos = lo + np.frombuffer(base64.b64decode(shown["positions"]), "<u2").reshape(-1, 3) / 65535 * (hi - lo)
        tris = np.frombuffer(base64.b64decode(shown["indices"]), "<u4" if shown["index_bytes"] == 4 else "<u2").reshape(-1, 3)
        part = None
    else:
        return None
    with ONE_AT_A_TIME:
        return p.render(pos, tris, part)


def extension(builders):
    """The MCP Apps extension with the viewer page, adding the payload to the answers of the tools in builders
    ({tool: build(out, arguments) -> payload or None}) as they go out. The tools themselves are unchanged (and called
    directly still return their dicts); a payload that fails to build costs the answer nothing. The tools in PICTURED
    also get a small grey picture the model itself can look at, as an image after the text (SCOTTY_PICTURES=off: none);
    the text is as it was, and a picture that fails to draw costs the answer nothing either."""
    import anyio.to_thread
    from mcp.server.apps import Apps
    from mcp_types import CallToolResult, ImageContent

    class Viewer(Apps):
        async def intercept_tool_call(self, params, ctx, call_next):
            r = await call_next(ctx)
            build, pic = builders.get(params.name), params.name in PICTURED and pictures_on()
            if not (build or pic) or not isinstance(r, CallToolResult) or r.is_error:
                return r
            out = r.structured_content
            if out is None and len(r.content) == 1 and r.content[0].type == "text":   # the tools' dicts go out as JSON text
                try:
                    out = json.loads(r.content[0].text)
                except ValueError:
                    return r
            if not isinstance(out, dict) or "error" in out:
                return r
            args = dict(params.arguments or {})
            if build:
                try:
                    v = await anyio.to_thread.run_sync(lambda: build(out, args))
                except Exception:                                        # noqa: BLE001: the picture is optional
                    v = None
                if v:
                    r = r.model_copy(update={"meta": {**(r.meta or {}), KEY: v}})
            if pic:
                try:
                    png = await anyio.to_thread.run_sync(lambda: picture(out, args, (r.meta or {}).get(KEY)))
                except Exception:                                        # noqa: BLE001: so is this one
                    png = None
                if png:
                    image = ImageContent(type="image", data=base64.b64encode(png).decode(), mime_type="image/png")
                    r = r.model_copy(update={"content": [*r.content, image]})
            return r

    x = Viewer()
    x.add_resource(resource())
    return x
