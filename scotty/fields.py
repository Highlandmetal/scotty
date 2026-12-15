"""Field geometry: shapes as distance fields on a grid, for parts a boundary-representation kernel can't hold
(lattices, two fluids wound through each other). A build_cad script does `import fields` and sets a part to a Mesh.

A field is a numpy array over a Grid holding the signed distance to a shape's surface in mm, negative inside. Shapes
combine by minimum (union) and maximum (intersect), and grow by subtraction: offset(f, 1.5) is the shape with 1.5 mm
added all round. That is how walls are made here: say where the fluid goes, then grow it by the wall.

    g = fields.Grid((-20, -20, -20), (20, 20, 20), 0.3)
    water = fields.intersect(fields.gyroid(g, 6) - 0.25, fields.box(g, (-15,) * 3, (15,) * 3))
    parts = {"block": fields.mesh(g, fields.subtract(fields.offset(water, 1.5), water))}

What holds and what doesn't:
- box, cylinder and halfspace are exact distances. union is exact outside the shapes, intersect and subtract never
  read more than the true distance, so a wall made by offset is never thinner than asked (it is thicker at corners).
- gyroid is the distance to the gyroid's surface, exact to a few microns within `band` of it and held at +-band beyond.
- A wall needs a grid point inside it: keep the voxel at or under 0.8 x the thinnest wall. Surfaces sit where the field
  crosses zero between grid points, so a smooth face is placed far finer than the voxel.
- The mesh is every voxel's worth of triangles: a 100 mm lattice part at 0.3 mm is millions of them. lighter() thins
  it and keeps the result only if it is still closed and measured within a few hundredths of a millimetre of the
  field; a part is written as binary STL and as 3MF (the same triangles, a fifth of the bytes).

Runs in the CAD Python (numpy and scipy come with build123d there; lighter() needs fast-simplification).
"""
from __future__ import annotations

import struct

import numpy as np

F = np.float32


class Grid:
    """A box of points `voxel` mm apart covering lo..hi, with `pad` voxels to spare so surfaces close inside it."""

    def __init__(self, lo, hi, voxel: float, pad: int = 2):
        self.h = float(voxel)
        self.lo = np.asarray(lo, float) - pad * self.h
        self.shape = tuple(int(n) for n in np.ceil((np.asarray(hi, float) - self.lo) / self.h).astype(int) + pad + 1)
        ax = [(self.lo[i] + self.h * np.arange(self.shape[i])).astype(F) for i in range(3)]
        self.x, self.y, self.z = np.meshgrid(*ax, indexing="ij", sparse=True)

    @property
    def points(self) -> int:
        return self.shape[0] * self.shape[1] * self.shape[2]

    def full(self, f):
        return np.broadcast_to(f, self.shape)


def union(*f):
    return np.minimum.reduce(f)


def intersect(*f):
    return np.maximum.reduce(f)


def subtract(f, *cut):
    return np.maximum.reduce([f, *(-c for c in cut)])


def offset(f, by: float):
    """The shape grown by `by` mm all round (shrunk when negative)."""
    return f - F(by)


def halfspace(g: Grid, point, normal):
    """Everything behind the plane through `point`: `normal` points out of the shape."""
    n = np.asarray(normal, float)
    n = n / np.linalg.norm(n)
    p = np.asarray(point, float)
    return (F(n[0]) * (g.x - F(p[0])) + F(n[1]) * (g.y - F(p[1])) + F(n[2]) * (g.z - F(p[2]))).astype(F)


def box(g: Grid, lo, hi, square: bool = False):
    """A box. Its true distance rounds the edges of anything grown from it; square=True keeps them square (the
    distance to the nearest face's plane, which under-reads off the edges)."""
    c, half = (np.asarray(lo, float) + np.asarray(hi, float)) / 2, (np.asarray(hi, float) - np.asarray(lo, float)) / 2
    q = [np.abs(a - F(c[i])) - F(half[i]) for i, a in enumerate((g.x, g.y, g.z))]
    far = np.maximum(np.maximum(q[0], q[1]), q[2])
    if square:
        return far.astype(F)
    return (np.sqrt(sum(np.maximum(a, 0) ** 2 for a in q)) + np.minimum(far, 0)).astype(F)


def cylinder(g: Grid, a, b, radius: float):
    """A round bar from point a to point b, flat ends."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    ba = b - a
    L = float(np.linalg.norm(ba))
    u = ba / L
    px, py, pz = g.x - F(a[0]), g.y - F(a[1]), g.z - F(a[2])
    along = F(u[0]) * px + F(u[1]) * py + F(u[2]) * pz
    r2 = px * px + py * py + pz * pz - along * along
    dx = np.sqrt(np.maximum(r2, 0)) - F(radius)
    dy = np.abs(along - F(L / 2)) - F(L / 2)
    return (np.minimum(np.maximum(dx, dy), 0) + np.sqrt(np.maximum(dx, 0) ** 2 + np.maximum(dy, 0) ** 2)).astype(F)


def _gyroid(p, k):
    s, c = np.sin(k * p), np.cos(k * p)
    val = s[:, 0] * c[:, 1] + s[:, 1] * c[:, 2] + s[:, 2] * c[:, 0]
    grad = k * np.stack([c[:, 0] * c[:, 1] - s[:, 2] * s[:, 0], c[:, 1] * c[:, 2] - s[:, 0] * s[:, 1],
                         c[:, 2] * c[:, 0] - s[:, 1] * s[:, 2]], axis=1)
    return val, grad


GYROID_DEPTH = 0.227      # x cell: the farthest any point of a gyroid's channel is from its surface (measured, 60^3 points)


def gyroid(g: Grid, cell: float, band: float = 1.0, lo=None, hi=None):
    """Signed distance to the gyroid surface sin x cos y + sin y cos z + sin z cos x = 0 of period `cell` mm: the surface
    splits space into two channels that never meet, one where the field is positive and one where it is negative.
    Within `band` of the surface the distance is found by walking each point onto the surface (Newton steps along the
    gradient, then squaring up to the nearest point); beyond it the field is held at +-band, or at the deepest a channel
    goes if that is less. Ask for no wider a band than you use: toward a channel's middle it may read deep. lo, hi: the box the
    lattice is used in; outside it the cheaper first-order distance stands."""
    k, band = 2 * np.pi / cell, min(band, GYROID_DEPTH * cell)
    sx, cx, sy, cy, sz, cz = (f(F(k) * a) for a in (g.x, g.y, g.z) for f in (np.sin, np.cos))
    val = sx * cy + sy * cz + sz * cx
    grad = F(k) * np.sqrt((cx * cy - sz * sx) ** 2 + (cy * cz - sx * sy) ** 2 + (cz * cx - sy * sz) ** 2)
    first = val / np.maximum(grad, F(0.3 * k))           # first order: good to a few percent near the surface
    del sx, cx, sy, cy, sz, cz, val, grad
    out = np.clip(first, -band, band).astype(F)
    close = np.abs(first) < 1.5 * band
    if lo is not None:
        close &= ((g.x >= lo[0]) & (g.x <= hi[0])) & ((g.y >= lo[1]) & (g.y <= hi[1])) & ((g.z >= lo[2]) & (g.z <= hi[2]))
    near = np.flatnonzero(close)
    del first, close
    i, j, l = np.unravel_index(near, g.shape)
    x = g.lo + g.h * np.stack([i, j, l], axis=1)         # float64 from here: the walk needs it
    q = x.copy()
    for _ in range(3):                                   # onto the surface, then to the foot of x on its tangent plane
        for _ in range(3):
            v, dv = _gyroid(q, k)
            q -= (v / np.maximum((dv * dv).sum(1), 1e-12))[:, None] * dv
        v, dv = _gyroid(q, k)
        n = dv / np.maximum(np.linalg.norm(dv, axis=1), 1e-12)[:, None]
        q = x - ((x - q) * n).sum(1)[:, None] * n
    for _ in range(3):
        v, dv = _gyroid(q, k)
        q -= (v / np.maximum((dv * dv).sum(1), 1e-12))[:, None] * dv
    d = np.linalg.norm(x - q, axis=1)
    d[np.abs(_gyroid(q, k)[0]) > 1e-3] = band            # a walk from mid-channel that never reached the surface: far from it
    d *= np.sign(_gyroid(x, k)[0])
    out.reshape(-1)[near] = np.clip(d, -band, band)
    return out


# ------------------------------------------------------------------------------------------------ field to surface
def _table():
    """Marching cubes' triangles for each of the 256 corner patterns, worked out and not copied: on every face of the
    cube the inside corners are fenced off one run at a time (so two cubes always agree on the face they share and the
    surface closes), the fences link into loops, and each loop is cut into a fan."""
    corner = lambda c: (c & 1, (c >> 1) & 1, (c >> 2) & 1)
    edges = [(a, a | (1 << ax)) for ax in range(3) for a in range(8) if not a & (1 << ax)]
    eid = {frozenset(e): n for n, e in enumerate(edges)}
    faces = []
    for ax in range(3):
        u, v = (ax + 1) % 3, (ax + 2) % 3
        for side in (0, 1):
            ring = [(side << ax) | (a << u) | (b << v) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))]
            faces.append(ring if side else ring[::-1])   # anticlockwise seen from outside the cube
    tris = np.full((256, 5, 3), -1, np.int8)
    for case in range(1, 255):
        inside = lambda c: (case >> c) & 1
        nxt = {}
        for ring in faces:
            for i in range(4):
                if not inside(ring[i]) and inside(ring[(i + 1) % 4]):         # the boundary enters the inside here
                    j = (i + 1) % 4
                    while inside(ring[(j + 1) % 4]):
                        j = (j + 1) % 4
                    nxt[eid[frozenset((ring[j], ring[(j + 1) % 4]))]] = eid[frozenset((ring[i], ring[(i + 1) % 4]))]
        n = 0
        while nxt:
            start, loop = next(iter(nxt)), []
            e = start
            while True:
                loop.append(e)
                e = nxt.pop(e)
                if e == start:
                    break
            for i in range(1, len(loop) - 1):
                tris[case, n] = loop[0], loop[i + 1], loop[i]
                n += 1
    return tris, np.array([corner(a) for a, _ in edges]), np.array([(a ^ b).bit_length() - 1 for a, b in edges])


class Mesh:
    """A closed triangle surface: verts (n, 3) in mm and tris (m, 3) of indices, normals pointing out of the metal."""

    def __init__(self, verts, tris):
        self.verts, self.tris = np.asarray(verts, float), np.asarray(tris, np.int64)
        self.moved = 0.0                                     # mm from the mesh it was thinned from (lighter)
        self.outside = None                                  # a build123d solid of the part's outside, for a STEP file

    @property
    def volume(self) -> float:
        a, b, c = (self.verts[self.tris[:, i]] for i in range(3))
        return float((a * np.cross(b, c)).sum() / 6)

    @property
    def box(self):
        return self.verts.min(0), self.verts.max(0)

    def closed(self) -> bool:
        """Every edge is used by exactly two triangles, once each way: the surface has no hole and one outside."""
        n = len(self.verts)
        fwd = np.concatenate([self.tris[:, i] * n + self.tris[:, (i + 1) % 3] for i in range(3)])
        back = np.concatenate([self.tris[:, (i + 1) % 3] * n + self.tris[:, i] for i in range(3)])
        fwd.sort()
        back.sort()
        return bool(len(fwd) and (fwd[1:] != fwd[:-1]).all() and (fwd == back).all())

    def normals(self):
        a, b, c = (self.verts[self.tris[:, i]] for i in range(3))
        n = np.cross(b - a, c - a)
        area = np.linalg.norm(n, axis=1)
        return n / np.maximum(area, 1e-30)[:, None]

    def write_stl(self, path) -> None:
        n = self.normals()
        rec = np.zeros(len(self.tris), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
        rec["n"], rec["v"] = n, self.verts[self.tris]
        with open(path, "wb") as f:
            f.write(b"Scotty field part".ljust(80, b" ") + struct.pack("<I", len(rec)))
            rec.tofile(f)


    def write_3mf(self, path) -> None:
        """The same triangles as a 3MF file in millimetres (3MF core: one mesh object, shared vertices, zipped): about
        a fifth of the STL's bytes. Coordinates to a micron. Written here, with no library: the lines are laid
        out as fixed-width digits in numpy (leading zeros are valid numbers in 3MF), which takes seconds for millions."""
        import zipfile

        def digits(x, n):                                    # (m,) whole numbers -> (m, n) ASCII digits
            return (x[:, None] // 10 ** np.arange(n - 1, -1, -1, dtype=np.int64) % 10 + 48).astype(np.uint8)

        def lines(template: bytes, cols):                    # one line per row: the template with each '#' run filled
            row = np.frombuffer(template, np.uint8)
            out = np.tile(row, (len(cols[0]), 1))
            at = np.flatnonzero(row == ord("#"))
            starts = at[np.r_[True, np.diff(at) > 1]]
            for a, c in zip(starts, cols):
                out[:, a:a + c.shape[1]] = c
            return out.tobytes()

        q = np.rint(np.abs(self.verts) * 1e3).astype(np.int64)
        whole = len(str(int(q.max() // 10 ** 3)))
        num = b"#" * (1 + whole) + b"." + b"#" * 3
        coords = []
        for i in range(3):
            d = digits(q[:, i], whole + 3)
            sign = np.where(self.verts[:, i] < 0, ord("-"), ord("0")).astype(np.uint8)[:, None]
            coords += [np.hstack([sign, d[:, :whole]]), d[:, whole:]]
        wide = len(str(len(self.verts)))
        ref = b"#" * wide
        parts = {
            "[Content_Types].xml": [b'<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/'
                                    b'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.'
                                    b'openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="'
                                    b'application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'],
            "_rels/.rels": [b'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/'
                            b'package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://'
                            b'schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'],
            "3D/3dmodel.model": [
                b'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.'
                b'microsoft.com/3dmanufacturing/core/2015/02">\n<resources><object id="1" type="model"><mesh><vertices>\n',
                lines(b'<vertex x="' + num + b'" y="' + num + b'" z="' + num + b'"/>\n', coords),
                b"</vertices><triangles>\n",
                lines(b'<triangle v1="' + ref + b'" v2="' + ref + b'" v3="' + ref + b'"/>\n',
                      [digits(self.tris[:, i], wide) for i in range(3)]),
                b'</triangles></mesh></object></resources><build><item objectid="1"/></build></model>\n'],
        }
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for name, chunks in parts.items():
                with z.open(name, "w", force_zip64=True) as f:
                    for c in chunks:
                        f.write(c)


def mesh(g: Grid, f) -> Mesh:
    """The surface where field f crosses zero, as a closed mesh (f must be positive on the grid's outer layer, which
    Grid's padding gives any shape built inside lo..hi)."""
    f = np.ascontiguousarray(g.full(f), F)
    tris, e_corner, e_axis = _table()
    inside = f < 0
    if inside[0].any() or inside[-1].any() or inside[:, 0].any() or inside[:, -1].any() or inside[:, :, 0].any() or inside[:, :, -1].any():
        raise ValueError("the shape reaches the edge of the grid: build it inside the Grid's lo..hi")
    nx, ny, nz = g.shape
    case = np.zeros((nx - 1, ny - 1, nz - 1), np.uint8)
    for c in range(8):
        i, j, l = c & 1, (c >> 1) & 1, (c >> 2) & 1
        case |= inside[i:nx - 1 + i, j:ny - 1 + j, l:nz - 1 + l].astype(np.uint8) << c
    cells = np.flatnonzero((case != 0) & (case != 255))
    t = tris[case.reshape(-1)[cells]]                    # (cells, 5, 3) edge numbers, -1 where a pattern has fewer
    del case
    has = t[:, :, 0] >= 0
    edge = t[has].astype(np.int64)                       # (triangles, 3)
    ci, cj, cl = np.unravel_index(cells[np.nonzero(has)[0]], (nx - 1, ny - 1, nz - 1))
    node = ((ci[:, None] + e_corner[edge, 0]) * ny + cj[:, None] + e_corner[edge, 1]) * nz + cl[:, None] + e_corner[edge, 2]
    axis = e_axis[edge]
    step = np.array([ny * nz, nz, 1])
    flat, out, verts, base = f.reshape(-1), np.empty_like(node), [], 0
    for ax in range(3):                                  # one vertex on each grid edge the surface crosses, by axis
        a = np.swapaxes(inside, 0, ax)
        cross = np.zeros_like(a)
        cross[:-1] = a[:-1] != a[1:]
        at = np.flatnonzero(np.swapaxes(cross, 0, ax))   # sorted: the edge's lower node
        f0, f1 = flat[at].astype(float), flat[at + step[ax]].astype(float)
        s = np.clip(f0 / (f0 - f1), 0.01, 0.99)          # never on a grid point: no triangle shrinks to nothing
        p = np.stack(np.unravel_index(at, g.shape), axis=1).astype(float)
        p[:, ax] += s
        verts.append(g.lo + g.h * p)
        pick = axis == ax
        out[pick] = base + np.searchsorted(at, node[pick])
        base += len(at)
    return Mesh(np.concatenate(verts), out)


def _strays(g: Grid, f, m: Mesh):
    """|f| read between the grid points at m's vertices, edge middles and triangle centres, and the grid point by each."""
    from scipy import ndimage
    a, b, c = (m.verts[m.tris[:, i]] for i in range(3))
    at = ((np.concatenate([m.verts, (a + b) / 2, (b + c) / 2, (c + a) / 2, (a + b + c) / 3]) - g.lo) / g.h).T
    cell = tuple(np.clip(np.rint(at).astype(np.int64), 0, np.array(g.shape)[:, None] - 1))
    return np.abs(ndimage.map_coordinates(f, at, order=1, mode="nearest")), cell


def reads(g: Grid, f, pts):
    """Field f at points (n, 3) in mm, read between the grid points."""
    from scipy import ndimage
    return ndimage.map_coordinates(np.ascontiguousarray(g.full(f), F), ((np.asarray(pts, float) - g.lo) / g.h).T,
                                   order=1, mode="nearest")


def _welded(v, t) -> Mesh:
    """The mesh with its corners on a 1 micron grid and those that fall together made one, as a reader of the STL makes
    them (it has no corner numbers, only coordinates); triangles that lose a corner go, and their two sides meet."""
    at, t2 = np.unique(np.rint(np.asarray(v, float) * 1e3).astype(np.int64), axis=0, return_inverse=True)
    t = t2.reshape(-1)[np.asarray(t, np.int64)]
    return Mesh(at / 1e3, t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])])


def _unfinned(v, t) -> Mesh:
    """The mesh without its fins: two triangles back to back on the same three corners, which hold no metal and are
    what edge collapse leaves behind where it flattens a sliver. Each pass can bare another pair; unused corners go."""
    v, t = np.asarray(v, float), np.asarray(t, np.int64)
    while len(t):
        low = np.take_along_axis(t, (t.argmin(1)[:, None] + np.arange(3)) % 3, 1)        # turned, not flipped
        n = len(v)
        key = low[:, 0] * n + np.minimum(low[:, 1], low[:, 2])
        order = np.lexsort((np.maximum(low[:, 1], low[:, 2]), key))
        a, b = low[order[:-1]], low[order[1:]]
        pair = np.flatnonzero((a[:, 0] == b[:, 0]) & (a[:, 1] == b[:, 2]) & (a[:, 2] == b[:, 1]))
        pair = pair[np.r_[True, np.diff(pair) > 1]] if len(pair) else pair               # a triangle goes once
        if not len(pair):
            break
        t = np.delete(t, np.r_[order[pair], order[pair + 1]], 0)
    used, t = np.unique(t, return_inverse=True)
    return Mesh(v[used], t.reshape(-1, 3))


def _unpinched(m: Mesh, apart: float = 0.003, most: int = 2000) -> Mesh:
    """The mesh with no edge shared by more than two triangles. Edge collapse leaves a few in a million, where two sheets
    come to run between the same two corners: the triangles are paired off round the edge with the metal between them,
    and every pair but the first gets a corner of its own on the middle of it, `apart` mm into its sheet. More than
    `most` is a mesh not worth mending: returned as is, for closed() to refuse."""
    v, t = m.verts, m.tris
    for _ in range(6):                                       # a triangle with two such edges is mended one at a time
        n = len(v)
        half = np.concatenate([t[:, i] * n + t[:, (i + 1) % 3] for i in range(3)])
        u, count = np.unique(half, return_counts=True)
        if not 0 < (count > 1).sum() <= most:
            break
        sides = {}
        for at in np.flatnonzero(np.isin(half, u[count > 1])).tolist():
            i, k = divmod(at, len(t))
            sides.setdefault((int(t[k, i]), int(t[k, (i + 1) % 3])), []).append((k, int(t[k, (i + 2) % 3])))
        done, verts, tris = set(), [], []
        for (a, b), out in sides.items():
            back = list(sides.get((b, a), []))
            if len(out) != len(back):
                return m                                     # not closed to begin with
            if a > b:
                continue
            e = (v[b] - v[a]) / max(np.linalg.norm(v[b] - v[a]), 1e-30)
            x = np.cross(e, np.eye(3)[np.abs(e).argmin()])
            y = np.cross(e, x)
            turn = lambda c: np.arctan2((v[c] - v[a]) @ y, (v[c] - v[a]) @ x)
            for i, (k, c) in enumerate(out):                 # turning back from a triangle, its metal ends at the next
                o, d = back.pop(min(range(len(back)), key=lambda j: (turn(c) - turn(back[j][1])) % (2 * np.pi)))
                if i == 0 or k in done or o in done:
                    continue
                done |= {k, o}
                mid, to = (v[a] + v[b]) / 2, (v[c] + v[d]) / 2
                new = n + len(verts)
                verts.append(mid + apart * (to - mid) / max(np.linalg.norm(to - mid), apart))
                tris += [(a, new, c), (new, b, c), (b, new, d), (new, a, d)]
        if not done:
            break
        v, t = np.concatenate([v, verts]), np.concatenate([np.delete(t, sorted(done), 0), tris])
    return Mesh(v, t)


def lighter(g: Grid, f, m: Mesh, within: float = 0.03, keep=(0.3, 0.35, 0.4, 0.5, 0.65)) -> Mesh:
    """Mesh m with about `keep` of its triangles (quadric edge collapse, the fast-simplification package), the shares
    tried in order and the first taken that is still closed, holds m's volume to 0.1 % and is nowhere more than
    `within` mm further from field f's surface than m itself is within a voxel of the same place (m sits a few
    microns off a smooth face and more along a sharp edge, which the grid rounds). Its .moved is that measured
    distance. If none passes, m: the measurement decides, not the simplifier, which can leave fins and pinched edges
    (mended above) or fold a thin wall. `within` far under the thinnest wall keeps a wall's two faces apart."""
    import fast_simplification
    from scipy import ndimage
    f = np.ascontiguousarray(g.full(f), F)
    d, cell = _strays(g, f, m)
    base = np.zeros(g.shape, F)
    np.maximum.at(base, cell, d.astype(F))
    base = ndimage.maximum_filter(base, size=3)
    for share in keep:
        v, t = fast_simplification.simplify(m.verts.astype(F), m.tris.astype(np.int32), target_reduction=1 - share)
        new = _welded(v, t)
        new = _unpinched(_unfinned(new.verts, new.tris))
        new = _welded(new.verts, new.tris)                   # closed as a reader of the STL will see it
        if not (len(new.tris) and new.closed() and abs(new.volume / m.volume - 1) < 1e-3):
            continue
        d, cell = _strays(g, f, new)
        new.moved = max(float((d - base[cell]).max()), 0.0)
        if new.moved <= within:
            new.outside = m.outside
            return new
    return m


# ---------------------------------------------------------------------------------------- measured on the result
def pieces(mask, voxel: float) -> list[float]:
    """The separate regions of a true/false grid, as volumes in mm3, largest first (regions touching by a face)."""
    from scipy import ndimage
    lab, n = ndimage.label(mask)
    return sorted((np.bincount(lab.reshape(-1))[1:] * voxel ** 3).tolist(), reverse=True) if n else []


def joined(f, to, voxel: float):
    """(shape f without the parts of it that do not touch shape `to`, the volume left out in mm3). For a fluid: the
    pockets no port reaches, which would trap powder, are filled with metal."""
    from scipy import ndimage
    lab, _ = ndimage.label(f < 0)
    keep = np.unique(lab[(to < 0) & (lab > 0)])
    lost = (lab > 0) & ~np.isin(lab, keep)
    return np.where(lost, F(voxel), f), float(lost.sum() * voxel ** 3)


def unsupported(solid, voxel: float, bridge: float = 1.0, up: int = 2):
    """Where a solid starts in mid-air when printed layer by layer along axis `up`. A grid point is carried when the
    layer below has solid within one voxel of it, diagonals included (a face at 45 degrees or steeper), or when solid
    that is carried lies within `bridge` mm of it in its own layer (a short ledge or bridge; 1 mm is an estimate for
    laser powder bed). The lowest layer rests on the build plate. Returns a true/false grid of what is left: a wide
    flat ceiling, the crown of a round hole, the underside of anything hung out. Its count x voxel^2 is an area."""
    from scipy import ndimage
    s = np.moveaxis(np.asarray(solid, bool), up, 2)
    under = ndimage.binary_dilation(s, structure=np.ones((3, 3, 1), bool))
    carried = s.copy()
    carried[:, :, 1:] &= under[:, :, :-1]
    carried[:, :, :np.argmax(s.any((0, 1))) + 1] = s[:, :, :np.argmax(s.any((0, 1))) + 1]
    n = int(round(bridge / voxel))
    if n:
        a = np.arange(-n, n + 1)
        disc = (a[:, None] ** 2 + a[None, :] ** 2 <= n * n)[:, :, None]
        carried = s & ndimage.binary_dilation(carried, structure=disc)
    return np.moveaxis(s & ~carried, 2, up)


def gap(a, b) -> float:
    """The least metal between shapes a and b in mm: the smallest sum of the two distances over the grid (no point
    can be nearer both than they are to each other)."""
    return float((np.maximum(a, 0) + np.maximum(b, 0)).min())
