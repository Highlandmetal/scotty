"""A small grey picture of a mesh for the AI to look at: four views (front, side, top, iso) at one scale in one PNG.
Drawn with numpy alone: a scanline z-buffer, flat shading by face normal, dark lines at outlines and creases. No GPU,
no Blender, no image library."""
import struct
import zlib

SIZE = 768                              # px, wide and high: about 800 tokens to the model that reads it
SS = 2                                  # drawn at twice the size and averaged down, so edges are smooth
CHUNK = 400_000                         # pixels filled at a time: keeps the memory small on the hosted server
BUDGET = 60_000_000                     # pixels to fill over the four views before it gives up (a stack of big sheets)
TONES = (0.80, 0.56, 0.92, 0.68, 0.46, 0.86)   # each part's grey, in turn
# each view's rows: screen right, screen up, towards the eye (z up, as the 3D viewer)
VIEWS = (("front", ((1, 0, 0), (0, 0, 1), (0, -1, 0))), ("side", ((0, 1, 0), (0, 0, 1), (1, 0, 0))),
         ("top", ((1, 0, 0), (0, 1, 0), (0, 0, 1))),
         ("iso", ((0.7071, 0.7071, 0), (-0.4082, 0.4082, 0.8165), (0.5774, -0.5774, 0.5774))))
LIGHT = (-0.35, 0.50, 0.79)             # from the upper left, in front


def png(grey) -> bytes:
    """An 8-bit grey image (h, w) as a PNG file."""
    import numpy as np
    h, w = grey.shape
    rows = np.hstack([np.full((h, 1), 2, np.uint8), np.diff(grey, axis=0, prepend=np.zeros((1, w), np.uint8))])  # filter: up
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows.tobytes(), 9)) + chunk(b"IEND", b""))


def spread(count):
    """For counts (3, 0, 2): which item each slot belongs to (0, 0, 0, 2, 2) and its place in the item (0, 1, 2, 0, 1)."""
    import numpy as np
    item = np.repeat(np.arange(len(count), dtype=np.int32), count)
    return item, np.arange(len(item), dtype=np.int32) - np.repeat(np.cumsum(count) - count, count).astype(np.int32)


def draw(p, tris, tone, scale, n):
    """One view, n x n px, as greys 0..1 on white. p: the vertices as right, up, towards the eye."""
    import numpy as np
    mid = (p.min(0) + p.max(0)) / 2
    q = np.stack([(p[:, 0] - mid[0]) * scale + n / 2, n / 2 - (p[:, 1] - mid[1]) * scale, (p[:, 2] - mid[2]) * scale], 1)
    t = q[tris]                                                          # (m, 3, 3): x, row, depth in px
    t = np.take_along_axis(t, np.argsort(t[:, :, 1], 1)[:, :, None], 1)  # each triangle's corners from the top row down
    (x0, y0, z0), (x1, y1, _), (x2, y2, _) = (t[:, i].T for i in range(3))
    nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    flat = np.abs(nrm[:, 2]) < 1e-12                                     # seen edge on: nothing to fill
    nz = np.where(flat, 1, nrm[:, 2])
    dzdx, dzdy = -nrm[:, 0] / nz, -nrm[:, 1] / nz
    top, bot = np.clip(np.ceil(y0), 0, n), np.clip(np.floor(y2), -1, n - 1)
    rows = np.where(flat, 0, np.maximum(bot - top + 1, 0)).astype(np.int64)
    area = np.abs(nrm[:, 2]) / 2 + rows                                  # about the pixels each one fills
    if area.sum() > BUDGET / len(VIEWS):
        raise ValueError("too many layers to draw")
    depth = np.full(n * n, -np.inf, np.float32)
    ident = np.full(n * n, -1, np.int32)
    inv = lambda a, b: 1 / np.where(b - a > 1e-9, b - a, np.inf)         # a flat edge has no slope to follow
    ia, ib, ic = inv(y0, y2), inv(y0, y1), inv(y1, y2)
    cut = np.searchsorted(np.cumsum(area), np.arange(CHUNK, area.sum(), CHUNK))
    for a, b in zip(np.r_[0, cut], np.r_[cut, len(tris)]):
        k, i = spread(rows[a:b])
        k += a
        y = (top[k] + i)
        xa = x0[k] + (y - y0[k]) * (x2[k] - x0[k]) * ia[k]               # the long edge, then whichever short one
        xb = np.where(y < y1[k], x0[k] + (y - y0[k]) * (x1[k] - x0[k]) * ib[k], x1[k] + (y - y1[k]) * (x2[k] - x1[k]) * ic[k])
        left = np.clip(np.ceil(np.minimum(xa, xb)), 0, n)
        j, i = spread(np.maximum(np.clip(np.floor(np.maximum(xa, xb)), -1, n - 1) - left + 1, 0).astype(np.int64))
        k, x, y = k[j], left[j] + i, y[j]
        z = (z0[k] + dzdx[k] * (x - x0[k]) + dzdy[k] * (y - y0[k])).astype(np.float32)
        px = (y * n + x).astype(np.int64)
        np.maximum.at(depth, px, z)
        won = z >= depth[px]
        ident[px[won]] = k[won]
    hit = ident >= 0
    unit = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-30)
    unit = unit * np.where(unit[:, 2:] < 0, -1, 1) * (1, -1, 1)          # facing the eye; rows run down, up is +
    shade = tone * (0.55 + 0.45 * np.clip(unit @ np.array(LIGHT), 0, 1))
    grey = np.where(hit, shade[ident], 1.0).reshape(n, n)
    # dark lines: where the part changes (the outline too), the depth jumps, or the face turns by more than ~30 degrees
    part = np.where(hit, tone[ident], -1.0).reshape(n, n)
    d = np.where(hit, depth, 0).reshape(n, n)
    face = np.where(hit[:, None], unit[ident], 0).reshape(n, n, 3)
    solid = hit.reshape(n, n)
    line = np.zeros((n, n), bool)
    for ax in (0, 1):
        was = lambda a: np.roll(a, 1, ax)                                # the pixel above, then the one to the left
        s = (part != was(part)) | solid & was(solid) & ((np.abs(d - was(d)) > 0.02 * n) | ((face * was(face)).sum(2) < 0.86))
        s[(0,) if ax == 0 else (slice(None), 0)] = False                 # roll wraps round: the first has no neighbour
        line |= s | np.roll(s, -1, ax)
    grey[line] = 0.18
    return grey


def render(pos, tris, part=None, size=SIZE) -> bytes:
    """A mesh as a PNG of four views at one scale: front (from -y) top left, side (from +x) top right, top (from +z)
    bottom left, iso bottom right. pos (n, 3), tris (m, 3); part: each vertex's part (any labels), told apart by grey."""
    import numpy as np
    pos, tris = np.asarray(pos, float), np.asarray(tris, np.int64)
    if not len(tris) or not np.isfinite(pos).all() or tris.min() < 0 or tris.max() >= len(pos):
        raise ValueError("no mesh to draw")
    tone = np.full(len(tris), TONES[0])
    if part is not None:
        _, first, of = np.unique(np.asarray(part, str), return_index=True, return_inverse=True)
        order = np.argsort(np.argsort(first))                            # parts in the order they come, not by name
        tone = np.array(TONES)[order[of.ravel()][tris[:, 0]] % len(TONES)]
    cell = size // 2
    n = cell * SS
    turned = [pos @ np.array(r, float).T for _, r in VIEWS]
    scale = 0.88 * n / max(max(float(np.ptp(p[:, :2], 0).max()) for p in turned), 1e-9)
    sheet = np.ones((2 * cell, 2 * cell))
    for i, p in enumerate(turned):
        g = draw(p, tris, tone, scale, n).reshape(cell, SS, cell, SS).mean((1, 3))
        sheet[i // 2 * cell:(i // 2 + 1) * cell, i % 2 * cell:(i % 2 + 1) * cell] = g
    sheet[cell, :] = sheet[:, cell] = 0.8                                # a thin cross between the views
    return png((sheet * 255).round().astype(np.uint8))
