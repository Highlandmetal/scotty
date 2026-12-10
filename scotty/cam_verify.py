"""A 3-axis program cut in a z-map: the stock as a grid of columns (one height each, at the cell's centre) that every
move of the tool lowers to the bottom of the shape the tool sweeps. From +Z a 3-axis tool reaches only a column's top,
so a z-map holds what a 3-axis machine can make, exactly at each centre: the sweep's height is solved in closed form
for flat and ball end mills (a drill's cone is swept point by point), not stamped.

Checks: gouges (the tool below the part's surface beyond the tolerance), the stock left on the part, the holder and
shank against the stock as it stands at every move, flutes too short for the cut, rapids through material, cuts below
the stock, and the cycle time with the machine's acceleration (a trapezoid per move, corners slowed by the junction
deviation, as Highland's site checker does). Depths are exact at the centres (to 1e-6 mm); sideways a z-map knows a
wall only to the cell, so a cut that reaches one cell into a wall is counted apart as below the resolution.
"""
from __future__ import annotations

import math
import struct
import zlib

import numpy as np

INF = np.inf


class Grid:
    """Cell centres x0 + i h, y0 + j h; arrays are [j, i]."""

    def __init__(self, x0, y0, x1, y1, h, cells_max=6e6):
        area = (x1 - x0) * (y1 - y0)
        self.h = h = max(h, math.sqrt(area / cells_max))
        self.nx, self.ny = int(math.ceil((x1 - x0) / h)), int(math.ceil((y1 - y0) / h))
        self.x0, self.y0 = x0 + h / 2, y0 + h / 2
        self.xs = self.x0 + h * np.arange(self.nx)
        self.ys = self.y0 + h * np.arange(self.ny)

    def window(self, x0, y0, x1, y1):
        i0 = max(0, int(math.floor((x0 - self.x0) / self.h)))
        i1 = min(self.nx, int(math.ceil((x1 - self.x0) / self.h)) + 1)
        j0 = max(0, int(math.floor((y0 - self.y0) / self.h)))
        j1 = min(self.ny, int(math.ceil((y1 - self.y0) / self.h)) + 1)
        return j0, j1, i0, i1


def heightmap(tris, g: Grid):
    """The part's top at each centre (-inf where no part): the highest triangle over it. tris: (n, 3, 3) mm."""
    H = np.full((g.ny, g.nx), -INF)
    t = np.asarray(tris, float)
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    den = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    keep = np.abs(den) > 1e-12                      # a wall's triangle has no area seen from above
    lo, hi = t[keep, :, :2].min(1), t[keep, :, :2].max(1)
    for k, (tri, l, u, d) in enumerate(zip(t[keep], lo, hi, den[keep])):
        j0, j1, i0, i1 = g.window(l[0] - g.h, l[1] - g.h, u[0] + g.h, u[1] + g.h)
        if j0 >= j1 or i0 >= i1:
            continue
        X, Y = np.meshgrid(g.xs[i0:i1], g.ys[j0:j1])
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri
        w0 = ((by - cy) * (X - cx) + (cx - bx) * (Y - cy)) / d
        w1 = ((cy - ay) * (X - cx) + (ax - cx) * (Y - cy)) / d
        w2 = 1 - w0 - w1
        e = -1e-9
        inside = (w0 >= e) & (w1 >= e) & (w2 >= e)
        if inside.any():
            z = w0 * az + w1 * bz + w2 * cz
            win = H[j0:j1, i0:i1]
            win[inside] = np.maximum(win[inside], z[inside])
    return H


# ------------------------------------------------------------------------------------------------ the swept shape
def profile(tool, d):
    """How far the tool's bottom stands above its tip at distance d from its axis (inf outside it)."""
    R = tool["d"] / 2
    out = np.full(np.shape(d), INF)
    m = d <= R + 1e-12
    if tool["kind"] == "ball":
        out[m] = R - np.sqrt(np.maximum(R * R - d[m] ** 2, 0))
    elif tool["kind"] == "drill":
        out[m] = d[m] / math.tan(math.radians(tool.get("angle", 140)) / 2)
    else:
        out[m] = 0.0
    return out


def sweep(tool, p0, p1, X, Y, h):
    """The lowest the tool's bottom reaches over each (X, Y) as its tip runs straight from p0 to p1 (inf: not over it)."""
    R = tool["d"] / 2
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    PX, PY = X - x0, Y - y0
    if L < 1e-9:
        return min(z0, z1) + profile(tool, np.hypot(PX, PY))
    kind = tool["kind"]
    if kind not in ("flat", "face", "ball"):          # point by point, half a cell apart
        n = int(math.ceil(L / (h / 2))) + 1
        best = np.full(X.shape, INF)
        for t in np.linspace(0, 1, n):
            best = np.minimum(best, z0 + (z1 - z0) * t + profile(tool, np.hypot(X - x0 - dx * t, Y - y0 - dy * t)))
        return best
    ux, uy = dx / L, dy / L
    s = PX * ux + PY * uy
    q = R * R - (PX * PX + PY * PY - s * s)          # R^2 - (distance from the line)^2
    ok = q >= 0
    w = np.sqrt(np.where(ok, q, 0))
    a, b = np.maximum(s - w, 0), np.minimum(s + w, L)
    ok &= a <= b + 1e-12
    k = (z1 - z0) / L
    if kind == "ball":                               # z0 + k t + R - sqrt(q - (t - s)^2): convex in t, so clip its minimum
        t = np.clip(s - k * np.sqrt(np.where(ok, q, 0) / (1 + k * k)), a, np.maximum(a, b))
        z = z0 + k * t + R - np.sqrt(np.maximum(q - (t - s) ** 2, 0))
    else:                                            # flat: the lower end of the stretch over the point
        z = z0 + k * np.where(k >= 0, a, b)
    return np.where(ok, z, INF)


# --------------------------------------------------------------------------------------------------------- the sim
class Stock:
    """The stock's z-map and the part's, cut move by move; what went wrong is gathered as it goes."""

    def __init__(self, g: Grid, top, bottom, part_top=None, tol=0.01):
        self.g, self.top, self.bottom, self.tol = g, top, bottom, tol
        self.S = np.full((g.ny, g.nx), float(top))
        self.H = part_top
        self.gouge = np.zeros_like(self.S)              # the deepest the tool went under the part, per cell
        self.gouge_op = np.full(self.S.shape, -1, int)
        self.k = max(1, int(round(0.5 / g.h)))          # the holder's check runs on 0.5 mm blocks, each its highest cell
        self.pool = self._pool(slice(0, g.ny), slice(0, g.nx))
        self.events = []

    def _pool(self, js, is_):
        k, S = self.k, self.S
        ny, nx = -(-S.shape[0] // k), -(-S.shape[1] // k)
        P = np.full((ny * k, nx * k), -INF)
        P[:S.shape[0], :S.shape[1]] = S
        return P.reshape(ny, k, nx, k).max(axis=(1, 3))

    def _repool(self, j0, j1, i0, i1):
        k = self.k
        b0, b1, a0, a1 = j0 // k, -(-j1 // k), i0 // k, -(-i1 // k)
        blk = self.S[b0 * k:b1 * k, a0 * k:a1 * k]
        P = np.full(((b1 - b0) * k, (a1 - a0) * k), -INF)
        P[:blk.shape[0], :blk.shape[1]] = blk
        self.pool[b0:b1, a0:a1] = P.reshape(b1 - b0, k, a1 - a0, k).max(axis=(1, 3))

    def highest(self, x, y, r):
        """The highest stock within r of (x, y), from the 0.5 mm blocks (so up to a block's diagonal wider)."""
        g, k = self.g, self.k
        hb = g.h * k
        r2 = r + hb * 0.71
        i0, i1 = max(0, int((x - r2 - g.x0) / hb)), min(self.pool.shape[1], int((x + r2 - g.x0) / hb) + 1)
        j0, j1 = max(0, int((y - r2 - g.y0) / hb)), min(self.pool.shape[0], int((y + r2 - g.y0) / hb) + 1)
        if i0 >= i1 or j0 >= j1:
            return -INF
        cx = g.x0 + hb * (np.arange(i0, i1) + 0.5) - g.h / 2
        cy = g.y0 + hb * (np.arange(j0, j1) + 0.5) - g.h / 2
        m = (cx[None, :] - x) ** 2 + (cy[:, None] - y) ** 2 <= r2 * r2
        v = self.pool[j0:j1, i0:i1][m]
        return float(v.max()) if v.size else -INF

    def cut(self, tool, p0, p1, rapid=False, op=-1, line=0):
        """One straight move of the tool's tip. Returns the volume it took (mm3)."""
        g, R = self.g, tool["d"] / 2
        j0, j1, i0, i1 = g.window(min(p0[0], p1[0]) - R, min(p0[1], p1[1]) - R, max(p0[0], p1[0]) + R, max(p0[1], p1[1]) + R)
        if j0 >= j1 or i0 >= i1 or min(p0[2], p1[2]) >= self.top:
            return 0.0
        X, Y = np.meshgrid(g.xs[i0:i1], g.ys[j0:j1])
        Z = sweep(tool, p0, p1, X, Y, g.h)
        S = self.S[j0:j1, i0:i1]
        took = Z < S - 1e-9
        if not took.any():
            return 0.0
        depth = np.where(took, S - Z, 0)
        if rapid and depth.max() > 0.01:
            self.event("rapid_through_stock", op, line, tool, p1, round(float(depth.max()), 3))
        elif not rapid and tool.get("lcf") and (S[took] > Z[took] + tool["lcf"] + 0.01).any():
            self.event("flutes_too_short", op, line, tool, p1, round(float((S[took] - Z[took]).max() - tool["lcf"]), 3))
        if (Z[took] < self.bottom - 0.01).any():
            self.event("below_stock", op, line, tool, p1, round(float(self.bottom - Z[took].min()), 3))
        if self.H is not None:
            Hw = self.H[j0:j1, i0:i1]
            under = np.where(np.isfinite(Hw), Hw - Z, -INF)
            deep = under > self.gouge[j0:j1, i0:i1]
            if (deep & (under > self.tol)).any():
                gw, ow = self.gouge[j0:j1, i0:i1], self.gouge_op[j0:j1, i0:i1]
                gw[deep] = under[deep]
                ow[deep & (under > self.tol)] = op
        vol = float(depth.sum()) * g.h * g.h
        S[took] = Z[took]
        self._repool(j0, j1, i0, i1)
        return vol

    def holder(self, tool, at, op=-1, line=0):
        """The shank and holder against the stock as it stands, with the tip at `at`."""
        R, x, y, z = tool["d"] / 2, *at
        sr = tool.get("shank_d", tool["d"]) / 2
        if sr > R + 0.05 and self.highest(x, y, sr) > z + tool["lcf"] + 0.01:
            self.event("shank_hits_stock", op, line, tool, at, round(self.highest(x, y, sr) - z - tool["lcf"], 3))
        top = self.highest(x, y, tool.get("holder_d", 40) / 2)
        if top > z + tool["stick"] - 0.5:            # half a mm of room, as the block check is a little wide
            self.event("holder_hits_stock", op, line, tool, at, round(top - z - tool["stick"], 3))

    def event(self, code, op, line, tool, at, by):
        self.events.append(dict(code=code, op=op, line=line, tool=tool.get("n"), at=[round(float(v), 3) for v in at], by_mm=by))


def run(stock: Stock, moves, tools, op_of_line=None):
    """Cut a parsed program (gcode.parse) into the stock. op_of_line: {line: op index} to say which operation did it."""
    took = []
    tools = {t["n"]: t for t in tools}
    for m in moves:
        if m["k"] not in ("rapid", "feed") or m["tool"] not in tools:
            took.append(0.0)
            continue
        t, op = tools[m["tool"]], (op_of_line or {}).get(m["line"], -1)
        took.append(stock.cut(t, m["frm"], m["to"], rapid=m["k"] == "rapid", op=op, line=m["line"]))
        if m["k"] == "feed" or m["to"][2] < m["frm"][2]:
            stock.holder(t, m["to"], op, m["line"])
    return took


def gouges(stock: Stock):
    """Cells the tool went under the part by more than the tolerance, square to the surface (the depth over
    sqrt(1 + slope^2)). A cell whose neighbour column stands no higher than the cut is at a wall: the z-map can't
    tell how far past the wall the cut went (less than a cell), so it is counted apart; one two or more cells in is a
    gouge at least (cells - 1) h deep."""
    g, S, H, tol = stock.g, stock.S, stock.H, stock.tol
    T = np.where(np.isfinite(H), H, np.nanmin(np.where(np.isfinite(H), H, np.nan)) if np.isfinite(H).any() else 0)
    gy, gx = np.gradient(T, g.h)
    normal = stock.gouge / np.sqrt(1 + gx * gx + gy * gy)
    bad = normal > tol
    js, is_ = np.nonzero(bad)
    deep, edge = [], 0
    for j, i in zip(js[:20000], is_[:20000]):
        z = S[j, i] + tol
        found = None
        for r in range(1, 6):
            win = H[max(0, j - r):j + r + 1, max(0, i - r):i + r + 1]
            if (~(win > z)).any():
                found = r
                break
        if found == 1:
            edge += 1
            continue
        depth = normal[j, i] if found is None else min(normal[j, i], (found - 1) * g.h)
        if depth > tol:                                   # (a cut two cells into a wall but less than tol deep is fine)
            deep.append((float(depth), j, i))
    stock.gouged = np.zeros(S.shape, bool)
    for _, j, i in deep:
        stock.gouged[j, i] = True
    out = dict(cells=len(deep), area_mm2=round(len(deep) * g.h * g.h, 3), at_walls_below_resolution=edge)
    if deep:
        d, j, i = max(deep)
        out.update(max_mm=round(d, 4), worst_at=[round(float(g.xs[i]), 3), round(float(g.ys[j]), 3), round(float(S[j, i]), 3)],
                   op=int(stock.gouge_op[j, i]))
    return out


def remaining(stock: Stock, floor_z, allowance):
    """Stock left on the part, square to its surface: the height left over each cell over sqrt(1 + slope^2) (above
    floor_z where there is no part). Beside a wall the slope is the step's over a cell, so what's left there is
    measured to the cell, as a gouge is."""
    T = np.where(np.isfinite(stock.H), stock.H, floor_z)
    gy, gx = np.gradient(T, stock.g.h)
    left = np.maximum(stock.S - T, 0) / np.sqrt(1 + gx * gx + gy * gy)
    on = np.isfinite(stock.H)
    v = left[on]
    out = dict(max_mm=round(float(v.max()), 4) if v.size else 0.0, p99_mm=round(float(np.percentile(v, 99)), 4) if v.size else 0.0,
               over_allowance_mm2=round(float((v > allowance + 1e-6).sum()) * stock.g.h ** 2, 3),
               off_part_left_mm3=round(float(left[~on].sum()) * stock.g.h ** 2, 2))
    if v.size and v.max() > allowance:
        j, i = np.unravel_index(np.argmax(np.where(on, left, -1)), left.shape)
        out["worst_at"] = [round(float(stock.g.xs[i]), 3), round(float(stock.g.ys[j]), 3)]
    return out, left


# ------------------------------------------------------------------------------------------------------ cycle time
def trap(L, v0, v1, vm, a):
    if L <= 0:
        return 0.0
    da, dd = max(0.0, (vm * vm - v0 * v0) / (2 * a)), max(0.0, (vm * vm - v1 * v1) / (2 * a))
    if da + dd <= L:
        return (vm - v0) / a + (vm - v1) / a + (L - da - dd) / vm
    vp = math.sqrt(max(v0 * v0, v1 * v1, (2 * a * L + v0 * v0 + v1 * v1) / 2))
    return max(0.0, (vp - v0) / a) + max(0.0, (vp - v1) / a)


def timing(moves, mc):
    """Seconds the program runs on machine mc {rapid, max_feed (mm/min), accel (mm/s2), jd (corner deviation, mm),
    tool_change_s, spindle_ramp_s, max_rpm}: Highland's cam-core.js timing(), in Python."""
    a, jd = mc.get("accel", 3900), mc.get("jd", 0.02)
    total, cut, rapid, changes, chain, spin, s = 0.0, 0.0, 0.0, 0, [], False, 0

    def flush():
        nonlocal total
        if not chain:
            return
        N = len(chain)
        vmax = [max(1, min(c[0] or mc["max_feed"], mc["max_feed"]) / 60) for c in chain]
        vin = [0.0] * (N + 1)
        for k in range(1, N):
            u, w = chain[k - 1][2], chain[k][2]
            sh = math.sqrt(max(0, 0.5 * (1 + sum(p * q for p, q in zip(u, w)))))
            vin[k] = min(vmax[k - 1], vmax[k]) if sh > 0.9999 else min(vmax[k - 1], vmax[k], math.sqrt(a * jd * sh / max(1e-6, 1 - sh)))
        for k in range(N - 1, -1, -1):
            vin[k] = min(vin[k], math.sqrt(vin[k + 1] ** 2 + 2 * a * chain[k][1]))
        for k in range(N):
            vin[k + 1] = min(vin[k + 1], math.sqrt(vin[k] ** 2 + 2 * a * chain[k][1]))
        total += sum(trap(c[1], vin[k], vin[k + 1], vmax[k], a) for k, c in enumerate(chain))
        chain.clear()

    for m in moves:
        if m["k"] == "tool":
            flush()
            total += mc.get("tool_change_s", 4)
            changes += 1
            continue
        if m["k"] == "dwell":
            flush()
            total += m["sec"]
            continue
        if m["k"] not in ("rapid", "feed"):
            continue
        if m["spin"] and (not spin or m["s"] != s):
            flush()
            total += mc.get("spindle_ramp_s", 1.5) * min(1, abs(m["s"] - (s if spin else 0)) / mc.get("max_rpm", 12000))
        spin, s = m["spin"], m["s"]
        d = [q - p for p, q in zip(m["frm"], m["to"])]
        L = math.hypot(*d)
        if L < 1e-9:
            continue
        if m["k"] == "rapid":
            flush()
            rapid += L
            total += max(trap(abs(d[0]), 0, 0, mc["rapid"] / 60, a), trap(abs(d[1]), 0, 0, mc["rapid"] / 60, a),
                         trap(abs(d[2]), 0, 0, mc.get("rapid_z", mc["rapid"]) / 60, a))
        else:
            cut += L
            chain.append((m["f"], L, [v / L for v in d]))
    flush()
    return dict(minutes=round(total / 60, 2), cut_m=round(cut / 1000, 2), rapid_m=round(rapid / 1000, 2), tool_changes=changes)


# ------------------------------------------------------------------------------------------------------------ PNG
def png(path, rgb):
    """An 8-bit RGB PNG from an (h, w, 3) array of 0-1 floats."""
    a = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    raw = b"".join(b"\x00" + a[r].tobytes() for r in range(a.shape[0]))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", a.shape[1], a.shape[0], 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def shade(Z, h):
    """Hillshade of a height grid, lit from the upper left."""
    Zf = np.where(np.isfinite(Z), Z, np.nanmin(np.where(np.isfinite(Z), Z, np.nan)))
    gy, gx = np.gradient(Zf, h)
    n = np.stack([-gx, -gy, np.ones_like(Zf)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return np.clip(n @ np.array([-0.5, 0.5, 0.7]) / np.linalg.norm([-0.5, 0.5, 0.7]), 0, 1)


LEGEND = dict(left="the stock against the part: grey = at the part (within the tolerance), yellow = up to the allowance "
              "left, red = more, blue = gouge, dark = cut away off the part, orange = stock left off the part; cells beside a "
              "wall that are within a cell of it (below the grid's resolution, not gouges) are left grey",
              right="the tool paths over the cut stock: one colour per operation, rapids thin white")
PALETTE = [(0.2, 0.6, 1.0), (1.0, 0.55, 0.1), (0.3, 0.85, 0.35), (0.85, 0.3, 0.85), (1.0, 0.85, 0.2), (0.3, 0.9, 0.9),
           (1.0, 0.35, 0.35), (0.7, 0.7, 1.0)]


def preview(path, stock: Stock, left, allowance, floor_z, moves, op_of_line, width=1000):
    """Two panels side by side, top view, +Y up: the stock against the part, and the tool paths."""
    g, S, H = stock.g, stock.S, stock.H
    step = max(1, int(math.ceil((2 * g.nx) / width)))
    sub = lambda a: a[::-1][::step, ::step]
    sh, on, lf, gz = sub(shade(S, g.h)), sub(np.isfinite(H)), sub(left), sub(getattr(stock, "gouged", stock.gouge > stock.tol))
    base = 0.35 + 0.6 * sh
    img = base[..., None] * np.array([0.8, 0.8, 0.82])
    some = on & (lf > stock.tol)
    img[some] = base[some][:, None] * np.array([1.0, 0.85, 0.2])
    img[on & (lf > allowance)] = (0.9, 0.15, 0.1)
    off = ~on
    img[off] = (0.15 + 0.25 * sh[off])[:, None] * np.ones(3)
    img[off & (lf > stock.tol + 1e-3)] = (1.0, 0.5, 0.1)
    img[gz] = (0.15, 0.35, 1.0)
    ny, nx = sh.shape
    paths = (0.2 + 0.3 * sh)[..., None] * np.ones(3)
    px = g.h * step
    for m in moves:
        if m["k"] not in ("rapid", "feed"):
            continue
        (x0, y0, _), (x1, y1, _) = m["frm"], m["to"]
        n = int(max(abs(x1 - x0), abs(y1 - y0)) / px) + 2
        i = np.round((np.linspace(x0, x1, n) - g.x0) / px).astype(int)
        j = ny - 1 - np.round((np.linspace(y0, y1, n) - g.y0) / px).astype(int)
        ok = (i >= 0) & (i < nx) & (j >= 0) & (j < ny)
        if m["k"] == "rapid":
            ok &= (np.arange(n) // 4) % 2 == 0
        paths[j[ok], i[ok]] = (1, 1, 1) if m["k"] == "rapid" else PALETTE[op_of_line.get(m["line"], 0) % len(PALETTE)]
    gap = np.full((ny, max(4, nx // 40), 3), 0.08)
    png(path, np.concatenate([img, gap, paths], axis=1))
    return dict(png=str(path), px=[2 * nx + gap.shape[1], ny], legend=LEGEND)
