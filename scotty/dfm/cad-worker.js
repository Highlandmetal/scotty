/* Highland CAD reader for the quote page's 3D view (part-viewer.js), off the main thread. Drawing only: prices come
   from quote-engine.js.
   - STEP and IGES: meshed by OpenCascade (vendor/occt-import-js) with the model's own B-rep edges. Round holes are
     found (findHoles) and checked for breaking into another feature or thin metal (holeWalls); flat faces are listed.
   - STL: the triangles, with feature edges where facets fold.
   - DXF: closed loops (outline and holes), extruded on the page.
   In:  { id, ext, buf: ArrayBuffer }
   Out: { id, ok: true, kind: 'mesh', pos, nor, idx, edges, tris, planes, holesLater } (typed arrays, transferred),
        then for a STEP or IGES { id, part: 'holes', holes }, then { id, part: 'dfm', measured } (RNKDFM.measure)
        { id, ok: true, kind: 'flat', loops: [Float32Array x,y,...], segs: Float32Array }
        { id, ok: false, error } */
'use strict';
// The design checks (cad-dfm.js): the server runs this file with them already loaded, and no importScripts.
if (typeof RNKDFM === 'undefined') importScripts('/cad-dfm.js');
var OCCT = '/vendor/occt-import-js-0.0.23';
var occtP = null;
function occt() {
  if (!occtP) {
    importScripts(OCCT + '.js');
    occtP = self.occtimportjs({ locateFile: function () { return OCCT + '.wasm'; } });
  }
  return occtP;
}

onmessage = async function (ev) {
  var m = ev.data, out;
  try {
    if (m.ext === 'step' || m.ext === 'stp' || m.ext === 'iges' || m.ext === 'igs') out = await readBrep(m.ext, m.buf);
    else if (m.ext === 'meshes') out = fromMeshes(decodeMeshes(m.buf));
    else if (m.ext === 'stl') out = readStl(m.buf);
    else if (m.ext === 'dxf') out = readDxf(new TextDecoder().decode(new Uint8Array(m.buf)));
    else throw new Error('unsupported');
    var later = out.later, measure = out.measure; delete out.later; delete out.measure;
    if (out.kind === 'mesh') { var st = meshStats(out.pos, out.idx); out.vol = st.vol; out.area = st.area; out.box = st.box; }
    out.id = m.id; out.ok = true; out.holesLater = !!later;
    var t = [];
    ['pos', 'nor', 'idx', 'edges', 'segs'].forEach(function (k) { if (out[k]) t.push(out[k].buffer); });
    if (out.loops) out.loops.forEach(function (l) { t.push(l.buffer); });
    // The model first, so the view shows it straight away.
    postMessage(out, t);
    if (later) {
      var holes = [];
      try { holes = later(); } catch (e) { console.error('holes failed', e); }
      postMessage({ id: m.id, part: 'holes', holes: holes });
      var measured = null;
      try { measured = measure(holes); } catch (e) { console.error('design checks failed', e); }
      postMessage({ id: m.id, part: 'dfm', measured: measured });
    }
  } catch (e) {
    postMessage({ id: m.id, ok: false, error: String(e && e.message || e) });
  }
};

// Positions within eps of each other are one point (faces meet at shared edges).
function welder(eps) {
  var ids = new Map(), n = 0;
  return function (x, y, z) {
    var k = Math.round(x / eps) + ',' + Math.round(y / eps) + ',' + Math.round(z / eps), v = ids.get(k);
    if (v === undefined) { v = n++; ids.set(k, v); }
    return v;
  };
}
// The model's volume (mm³, signed tetrahedra to the origin), surface (mm²) and size (mm), for the price: measured,
// where the STEP text alone only gives an outline to guess from.
function meshStats(pos, idx) {
  var vol = 0, area = 0, n = idx ? idx.length : pos.length / 3, mn = [Infinity, Infinity, Infinity], mx = [-Infinity, -Infinity, -Infinity];
  for (var t = 0; t < n; t += 3) {
    var a = (idx ? idx[t] : t) * 3, b = (idx ? idx[t + 1] : t + 1) * 3, c = (idx ? idx[t + 2] : t + 2) * 3;
    var ax = pos[a], ay = pos[a + 1], az = pos[a + 2], bx = pos[b], by = pos[b + 1], bz = pos[b + 2], cx = pos[c], cy = pos[c + 1], cz = pos[c + 2];
    vol += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx);
    var ux = bx - ax, uy = by - ay, uz = bz - az, vx = cx - ax, vy = cy - ay, vz = cz - az;
    area += Math.hypot(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx) / 2;
  }
  for (var i = 0; i < pos.length; i += 3) for (var k = 0; k < 3; k++) { if (pos[i + k] < mn[k]) mn[k] = pos[i + k]; if (pos[i + k] > mx[k]) mx[k] = pos[i + k]; }
  return { vol: Math.abs(vol) / 6, area: area, box: [mx[0] - mn[0], mx[1] - mn[1], mx[2] - mn[2]] };
}

function span(pos) {
  var mn = [Infinity, Infinity, Infinity], mx = [-Infinity, -Infinity, -Infinity];
  for (var i = 0; i < pos.length; i += 3) for (var k = 0; k < 3; k++) { var v = pos[i + k]; if (v < mn[k]) mn[k] = v; if (v > mx[k]) mx[k] = v; }
  return Math.max(mx[0] - mn[0], mx[1] - mn[1], mx[2] - mn[2]) || 1;
}

/* ---------- STEP / IGES ---------- */
async function readBrep(ext, buf, fine) {
  var lib = await occt();
  // fine: a closer mesh for the CAM planner (api/_lib/cad.js readCam): a wall's facets within microns of its arc.
  var params = fine ? { linearUnit: 'millimeter', linearDeflectionType: 'absolute_value', linearDeflection: fine.linear || 0.004, angularDeflection: fine.angular || 0.08 }
    : { linearUnit: 'millimeter', linearDeflectionType: 'bounding_box_ratio', linearDeflection: 0.0008, angularDeflection: 0.3 };
  var r = ext === 'iges' || ext === 'igs' ? lib.ReadIgesFile(new Uint8Array(buf), params) : lib.ReadStepFile(new Uint8Array(buf), params);
  if (!r || !r.success || !r.meshes || !r.meshes.length) throw new Error('no-geometry');
  return fromMeshes(r);
}
// The studio's edited model (cad-edit.js encode): a JSON head, then each part's positions, normals and indices, read
// into the reader's own shape so it's drawn and checked as a file is.
function decodeMeshes(buf) {
  var n = new DataView(buf).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  var o = 4 + n + (4 - (n % 4)) % 4;
  var take = function (C, k) { var a = new C(buf.slice(o, o + k * 4)); o += k * 4; return a; };
  return { meshes: head.parts.map(function (p) {
    var pos = take(Float32Array, p.nv * 3), nor = take(Float32Array, p.nv * 3), idx = take(Uint32Array, p.nt * 3);
    return { name: p.name, color: p.color, attributes: { position: { array: pos }, normal: { array: nor } }, index: { array: idx },
      brep_faces: p.faces.map(function (f) { return { first: f[0], last: f[1] }; }) };
  }) };
}
// Meshes per solid ({ name, color, attributes, index, brep_faces }, occt-import-js's shape) to the model to draw.
function fromMeshes(r) {
  var nv = 0, nt = 0;
  r.meshes.forEach(function (m) { nv += m.attributes.position.array.length / 3; nt += m.index.array.length / 3; });
  if (!nt) throw new Error('no-geometry');
  var pos = new Float32Array(nv * 3), nor = new Float32Array(nv * 3), idx = new Uint32Array(nt * 3), hasNor = true, vo = 0, to = 0;
  r.meshes.forEach(function (m) {
    var p = m.attributes.position.array, n = m.attributes.normal && m.attributes.normal.array, ix = m.index.array;
    pos.set(p, vo * 3);
    if (n && n.length === p.length) nor.set(n, vo * 3); else hasNor = false;
    for (var i = 0; i < ix.length; i++) idx[to * 3 + i] = ix[i] + vo;
    m._vo = vo; m._to = to;
    vo += p.length / 3; to += ix.length / 3;
  });
  // Each solid in the file, as its run of triangles: checks look at one body at a time (an assembly's parts touch).
  var bodyOf = new Int32Array(nt);
  r.meshes.forEach(function (m, bi) { bodyOf.fill(bi, m._to, m._to + m.index.array.length / 3); });
  // edgeAt: where each solid's edges start in `edges` (floats), and the end, so a page can hide one solid's lines.
  var weld = welder(span(pos) * 1e-5), out = [], seen = new Set(), faces = [], edgeAt = [];
  r.meshes.forEach(function (m) {
    edgeAt.push(out.length);
    var fs = m.brep_faces && m.brep_faces.length ? m.brep_faces : [{ first: 0, last: m.index.array.length / 3 - 1 }];
    fs.forEach(function (f) { faces.push({ t0: m._to + f.first, t1: m._to + f.last }); faceBoundary(pos, idx, m._to + f.first, m._to + f.last, weld, seen, out); });
  });
  // Worked out after the model is sent, on copies: the originals go to the page.
  var keep = hasNor ? { pos: pos.slice(), nor: nor.slice(), idx: idx.slice() } : null;
  var planes = hasNor ? flatFaces(pos, nor, idx, faces) : [];
  edgeAt.push(out.length);
  // A solid with no name of its own is called what the file calls the product that holds it (a part made of several
  // solids names the part, not each solid); never an assembly further up.
  var held = {}; (function walk(n) { (n.meshes || []).forEach(function (k) { held[k] = String(n.name || ''); }); (n.children || []).forEach(walk); })(r.root || {});
  return { kind: 'mesh', pos: pos, nor: hasNor ? nor : null, idx: idx, edges: new Float32Array(out), tris: nt, planes: planes, faces: faces, bodyOf: bodyOf,
    edgeAt: edgeAt, names: r.meshes.map(function (m, k) { return String(m.name || held[k] || ''); }),
    colors: r.meshes.map(function (m) { return m.color && m.color.length === 3 ? m.color : null; }),   // the file's own colour per solid, when it has one
    later: keep && function () { var hs = findHoles(keep.pos, keep.nor, keep.idx, faces); if (hs.length) holeWalls(keep.pos, keep.idx, hs, bodyOf); return hs; },
    measure: keep && function (hs) { return RNKDFM.measure({ pos: keep.pos, nor: keep.nor, idx: keep.idx, faces: faces, holes: hs, planes: planes, open: RNKDFM.openEdges(keep.pos, keep.idx), bodies: r.meshes.length, bodyOf: bodyOf }); } };
}

/* ---------- round holes ----------
   A face is part of a cylinder when every normal is square to one axis and every point sits one radius from it; a
   hole when the normals point in at the axis. Faces of one cylinder (CAD often splits a hole in halves) join, and
   only cylinders most of the way round count, so a pocket-corner fillet is not a hole. A hole that steps down into a
   smaller one on its axis is cbore, into the smaller (a counterbore, a clearance hole over a tapped one, a port into
   a passage). Part of a hole on a whole one's axis is kept, marked cut: another feature cuts it open. Each hole:
   { id, d, len, a (axis), p0, p1 (its ends), open (the end at the outside), out (pointing out), tris [t0, t1, ...],
     cbore, into, cut?, round? (the share of it there), brk?, wall? (from holeWalls) } */
function findHoles(pos, nor, idx, faces) {
  var cyl = [], k;
  var dot = function (a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; };
  var cross = function (a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; };
  var unit = function (v) { var l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
  var P = function (v) { return [pos[v * 3], pos[v * 3 + 1], pos[v * 3 + 2]]; }, N = function (v) { return [nor[v * 3], nor[v * 3 + 1], nor[v * 3 + 2]]; };
  faces.forEach(function (f) {
    var vs = new Set();
    for (var t = f.t0; t <= f.t1; t++) for (k = 0; k < 3; k++) vs.add(idx[t * 3 + k]);
    var V = Array.from(vs); if (V.length < 8) return;
    var n0 = N(V[0]), best = 0, a = null;
    V.forEach(function (v) { var c = cross(n0, N(v)), l = Math.hypot(c[0], c[1], c[2]); if (l > best) { best = l; a = c; } });
    if (best < 0.2) return;
    a = unit(a);
    for (k = 0; k < V.length; k++) if (Math.abs(dot(N(V[k]), a)) > 0.03) return;
    // Fit a circle to the points as seen down the axis (least squares).
    var u = unit(cross(a, Math.abs(a[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0])), w = cross(a, u);
    var sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, sxz = 0, syz = 0, sz = 0, n = V.length, xy = [];
    V.forEach(function (v) { var p = P(v), x = dot(p, u), y = dot(p, w), z = x * x + y * y; xy.push([x, y, dot(p, a)]); sx += x; sy += y; sxx += x * x; syy += y * y; sxy += x * y; sxz += x * z; syz += y * z; sz += z; });
    var S = solve3([[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]], [-sxz, -syz, -sz]); if (!S) return;
    var cx = -S[0] / 2, cy = -S[1] / 2, r = Math.sqrt(Math.max(0, cx * cx + cy * cy - S[2])); if (!(r > 0.05)) return;
    var tol = Math.max(0.01, r * 0.01), inward = 0, bins = new Array(36).fill(0), lo = Infinity, hi = -Infinity;
    for (k = 0; k < V.length; k++) {
      var dx = xy[k][0] - cx, dy = xy[k][1] - cy, dist = Math.hypot(dx, dy);
      if (Math.abs(dist - r) > tol) return;
      var nn = N(V[k]); inward += (dot(nn, u) * dx + dot(nn, w) * dy) / dist < 0 ? 1 : -1;
      bins[Math.min(35, Math.floor((Math.atan2(dy, dx) + Math.PI) / (Math.PI * 2) * 36))] = 1;
      if (xy[k][2] < lo) lo = xy[k][2];
      if (xy[k][2] > hi) hi = xy[k][2];
    }
    cyl.push({ a: a, c: [cx * u[0] + cy * w[0], cx * u[1] + cy * w[1], cx * u[2] + cy * w[2]], r: r, lo: lo, hi: hi, bins: bins, hole: inward > 0, t: [f.t0, f.t1] });
  });
  // Faces of one cylinder: the same axis line, the same radius, touching along it.
  var coaxial = function (A, B) {
    if (Math.abs(dot(A.a, B.a)) < 0.999) return false;
    var d = [B.c[0] - A.c[0], B.c[1] - A.c[1], B.c[2] - A.c[2]], along = dot(d, A.a);
    return Math.hypot(d[0] - along * A.a[0], d[1] - along * A.a[1], d[2] - along * A.a[2]) < Math.max(0.02, A.r * 0.01);
  };
  // X's extent along ref's axis.
  var along = function (X, ref) { var s = dot(X.a, ref.a), off = dot(X.c, ref.a) - dot(ref.c, ref.a), p = X.lo * s + off, q = X.hi * s + off; return [Math.min(p, q), Math.max(p, q)]; };
  var par = cyl.map(function (x, i) { return i; }), root = function (i) { while (par[i] !== i) i = par[i] = par[par[i]]; return i; };
  for (var i = 0; i < cyl.length; i++) for (var j = i + 1; j < cyl.length; j++) {
    var A = cyl[i], B = cyl[j];
    if (A.hole !== B.hole || Math.abs(A.r - B.r) > Math.max(0.01, A.r * 0.005) || !coaxial(A, B)) continue;
    var ra = along(A, A), rb = along(B, A);
    if (rb[0] <= ra[1] + 0.05 && ra[0] <= rb[1] + 0.05) par[root(j)] = root(i);
  }
  var groups = {};
  cyl.forEach(function (x, i) { (groups[root(i)] = groups[root(i)] || []).push(x); });
  var mn = [Infinity, Infinity, Infinity], mx = [-Infinity, -Infinity, -Infinity];
  for (var q = 0; q < pos.length; q += 3) for (k = 0; k < 3; k++) { if (pos[q + k] < mn[k]) mn[k] = pos[q + k]; if (pos[q + k] > mx[k]) mx[k] = pos[q + k]; }
  // How far an end is from the outside of the part, looking out along the hole.
  var toSkin = function (p, dir) { var m = Infinity; for (var k2 = 0; k2 < 3; k2++) { if (dir[k2] > 1e-6) m = Math.min(m, (mx[k2] - p[k2]) / dir[k2]); else if (dir[k2] < -1e-6) m = Math.min(m, (mn[k2] - p[k2]) / dir[k2]); } return m; };
  var holes = [], part = [];
  Object.keys(groups).forEach(function (g) {
    var G = groups[g], A = G[0]; if (!A.hole) return;
    var bins = new Array(36).fill(0), lo = Infinity, hi = -Infinity, tris = [];
    G.forEach(function (x) { x.bins.forEach(function (b, k2) { if (b) bins[k2] = 1; }); var s = along(x, A); lo = Math.min(lo, s[0]); hi = Math.max(hi, s[1]); tris.push(x.t[0], x.t[1]); });
    var round = bins.reduce(function (s, b) { return s + b; }, 0);
    if (round < 12) return; // a fillet in a pocket corner
    var at = function (t) { return [A.c[0] + A.a[0] * t, A.c[1] + A.a[1] * t, A.c[2] + A.a[2] * t]; };
    var p0 = at(lo), p1 = at(hi), neg = [-A.a[0], -A.a[1], -A.a[2]];
    (round < 30 ? part : holes).push({ d: A.r * 2, r: A.r, len: hi - lo, a: A.a, c: A.c, lo: lo, hi: hi, p0: p0, p1: p1, lo0: toSkin(p0, neg) <= toSkin(p1, A.a), tris: tris, first: Math.min.apply(null, tris), round: round / 36 });
  });
  // Part of a round hole on a whole one's axis (a tapped hole under a clearance hole that a pocket cuts open, say).
  // One on its own is a slot end or a big fillet, so those stay out.
  var cut = part.filter(function (P) {
    return holes.some(function (H) { if (!coaxial(H, P)) return false; var rp = along(P, H); return rp[0] <= H.hi + 0.05 && rp[1] >= H.lo - 0.05; });
  });
  cut.forEach(function (P) { P.cut = true; });
  var all = holes.concat(cut);
  all.forEach(function (H) {
    H.cbore = false;
    all.forEach(function (K) {
      if (K === H || K.d >= H.d - 0.02 || !coaxial(H, K)) return;
      var rk = along(K, H); if (rk[0] > H.hi + 0.05 || rk[1] < H.lo - 0.05) return;
      H.cbore = true; H.intoRef = K;
      var kh = along(H, K); K.lo0 = Math.abs(kh[1] - K.lo) < Math.abs(kh[0] - K.hi); // K opens at the end H sits on
    });
  });
  all.forEach(function (H) { var o = H.lo0 ? H.p0 : H.p1, x = H.lo0 ? H.p1 : H.p0; H.open = o; H.out = unit([o[0] - x[0], o[1] - x[1], o[2] - x[2]]); });
  // Whole holes first, so their ids stay stable (saved taps are by id).
  var first = function (x, y) { return x.first - y.first; };
  holes.sort(first); cut.sort(first); all = holes.concat(cut);
  var r3 = function (v) { return v.map(function (x) { return Math.round(x * 1000) / 1000; }); };
  return all.map(function (H, i) {
    var o = { id: i, d: Math.round(H.d * 1000) / 1000, len: Math.round(H.len * 100) / 100, a: r3(H.a), p0: r3(H.p0), p1: r3(H.p1), open: r3(H.open), out: r3(H.out), tris: H.tris, cbore: H.cbore, into: H.intoRef ? all.indexOf(H.intoRef) : null };
    if (H.cut) { o.cut = true; o.round = Math.round(H.round * 100) / 100; }
    return o;
  });
}

/* ---------- the metal round each hole ----------
   Rays go out from a hole's axis through its wall, every 10° and every 0.4 mm down it. No wall at the hole's size:
   it breaks into something there. Otherwise the next surface out says how much metal is left. Each hole gains
   brk [from, to, share] (mm down from its opening, the share of wall missing) and wall [mm, at] (the thinnest metal
   under REACH mm, and how far down). A big model stops checking after four seconds. */
function holeWalls(pos, idx, holes, bodyOf) {
  var REACH = 3, t0 = Date.now(), nt = idx.length / 3, bb = new Float32Array(nt * 6), t, k;
  var lo3 = [Infinity, Infinity, Infinity], hi3 = [-Infinity, -Infinity, -Infinity];
  for (t = 0; t < nt; t++) {
    var a0 = idx[t * 3] * 3, b0 = idx[t * 3 + 1] * 3, c0 = idx[t * 3 + 2] * 3;
    for (k = 0; k < 3; k++) {
      var mn = Math.min(pos[a0 + k], pos[b0 + k], pos[c0 + k]), mx = Math.max(pos[a0 + k], pos[b0 + k], pos[c0 + k]);
      bb[t * 6 + k] = mn; bb[t * 6 + 3 + k] = mx; if (mn < lo3[k]) lo3[k] = mn; if (mx > hi3[k]) hi3[k] = mx;
    }
  }
  // A grid of the triangles in each cell, so a hole looks only at those round it. Triangles over many cells (big flat
  // faces) go on a short list every hole checks.
  var cs = Math.max(Math.max(hi3[0] - lo3[0], hi3[1] - lo3[1], hi3[2] - lo3[2]) / 64, 0.25), grid = new Map(), bigTris = [];
  var cellOf = function (v, k2) { return Math.max(0, Math.floor((v - lo3[k2]) / cs)); };
  for (t = 0; t < nt; t++) {
    var x0 = cellOf(bb[t * 6], 0), x1 = cellOf(bb[t * 6 + 3], 0), y0 = cellOf(bb[t * 6 + 1], 1), y1 = cellOf(bb[t * 6 + 4], 1), z0 = cellOf(bb[t * 6 + 2], 2), z1 = cellOf(bb[t * 6 + 5], 2);
    if ((x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1) > 256) { bigTris.push(t); continue; }
    for (var gx = x0; gx <= x1; gx++) for (var gy = y0; gy <= y1; gy++) for (var gz = z0; gz <= z1; gz++) {
      var gk = (gx * 1024 + gy) * 1024 + gz, list = grid.get(gk); if (list) list.push(t); else grid.set(gk, [t]);
    }
  }
  var stamp = new Int32Array(nt), hn = 0;
  var unit = function (v) { var l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
  holes.forEach(function (H) {
    hn++;
    if (Date.now() - t0 > 4000 || H.len < 0.8) return;
    var r = H.d / 2, len = H.len, tol = Math.max(0.05, r * 0.03), far = r + REACH;
    var ax = unit([H.p1[0] - H.p0[0], H.p1[1] - H.p0[1], H.p1[2] - H.p0[2]]);
    var u = unit(Math.abs(ax[0]) < 0.9 ? [0, ax[2], -ax[1]] : [-ax[2], 0, ax[0]]), w = [ax[1] * u[2] - ax[2] * u[1], ax[2] * u[0] - ax[0] * u[2], ax[0] * u[1] - ax[1] * u[0]];
    var fromP0 = Math.hypot(H.open[0] - H.p0[0], H.open[1] - H.p0[1], H.open[2] - H.p0[2]) < 1e-3;
    // The triangles near enough to matter, as a corner and two edges each.
    var near = [], blo = [], bhi = [];
    for (k = 0; k < 3; k++) { blo[k] = Math.min(H.p0[k], H.p1[k]) - far; bhi[k] = Math.max(H.p0[k], H.p1[k]) + far; }
    var body = bodyOf ? bodyOf[H.tris[0]] : -1;
    var take = function (tt) {
      if (stamp[tt] === hn) return; stamp[tt] = hn;
      if (body >= 0 && bodyOf[tt] !== body) return; // another part of an assembly isn't this hole's metal
      for (var k3 = 0; k3 < 3; k3++) if (bb[tt * 6 + 3 + k3] < blo[k3] || bb[tt * 6 + k3] > bhi[k3]) return;
      var A = idx[tt * 3] * 3, B = idx[tt * 3 + 1] * 3, C = idx[tt * 3 + 2] * 3;
      near.push(pos[A], pos[A + 1], pos[A + 2], pos[B] - pos[A], pos[B + 1] - pos[A + 1], pos[B + 2] - pos[A + 2], pos[C] - pos[A], pos[C + 1] - pos[A + 1], pos[C + 2] - pos[A + 2]);
    };
    bigTris.forEach(take);
    for (var cx = cellOf(blo[0], 0), cx1 = cellOf(bhi[0], 0); cx <= cx1; cx++) for (var cy = cellOf(blo[1], 1), cy1 = cellOf(bhi[1], 1); cy <= cy1; cy++) for (var cz = cellOf(blo[2], 2), cz1 = cellOf(bhi[2], 2); cz <= cz1; cz++) {
      var cl = grid.get((cx * 1024 + cy) * 1024 + cz); if (cl) cl.forEach(take);
    }
    var hits = [], n = Math.max(2, Math.min(40, Math.ceil((len - 0.4) / 0.4) + 1)), open = 0, total = 0, dLo = Infinity, dHi = -Infinity, thin = Infinity, thinAt = 0, above = [], fine = (len - 0.4) / (n - 1) <= 0.5;
    for (var i = 0; i < n; i++) {
      var s = 0.2 + (len - 0.4) * i / (n - 1), down = fromP0 ? s : len - s;
      var ox = H.p0[0] + ax[0] * s, oy = H.p0[1] + ax[1] * s, oz = H.p0[2] + ax[2] * s;
      for (var j = 0; j < 36; j++) {
        var th = j / 36 * Math.PI * 2, cs = Math.cos(th), sn = Math.sin(th);
        var dx = cs * u[0] + sn * w[0], dy = cs * u[1] + sn * w[1], dz = cs * u[2] + sn * w[2];
        hits.length = 0;
        for (var q = 0; q < near.length; q += 9) {
          // Möller–Trumbore: where the ray meets this triangle, if it does.
          var e1x = near[q + 3], e1y = near[q + 4], e1z = near[q + 5], e2x = near[q + 6], e2y = near[q + 7], e2z = near[q + 8];
          var px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x, det = e1x * px + e1y * py + e1z * pz;
          if (det > -1e-12 && det < 1e-12) continue;
          var inv = 1 / det, sx = ox - near[q], sy = oy - near[q + 1], sz = oz - near[q + 2], uu = (sx * px + sy * py + sz * pz) * inv;
          if (uu < -1e-6 || uu > 1 + 1e-6) continue;
          var qx = sy * e1z - sz * e1y, qy = sz * e1x - sx * e1z, qz = sx * e1y - sy * e1x, vv = (dx * qx + dy * qy + dz * qz) * inv;
          if (vv < -1e-6 || uu + vv > 1 + 1e-6) continue;
          var x = (e2x * qx + e2y * qy + e2z * qz) * inv;
          if (x > 1e-4 && x < far) hits.push(x);
        }
        // The first surface out is the hole's own wall, or else it opens there; the next one out is past the metal.
        hits.sort(function (p, q2) { return p - q2; });
        total++;
        var wx = hits[0];
        if (wx == null || Math.abs(wx - r) > tol) { open++; if (down < dLo) dLo = down; if (down > dHi) dHi = down; above[j] = null; continue; }
        for (var h = 1; h < hits.length; h++) if (hits[h] > wx + 0.01) break;
        var mt = h < hits.length ? hits[h] - wx : Infinity, at = mt, up = above[j];
        // A hole through a sloped or round face tapers to nothing at its lip: thin there is thin two steps running (0.4 mm).
        above[j] = at;
        if (fine && up === undefined && i < n - 1) continue;
        if (fine && up === null) continue;
        if (fine && up !== undefined) mt = Math.max(mt, up);
        if (mt < thin - 1e-3 || (mt < thin + 1e-3 && down < thinAt)) { thin = mt; thinAt = down; } // the one nearest the opening, of equals
      }
    }
    var r1 = function (v) { return Math.round(v * 10) / 10; };
    if (open >= 2) H.brk = [r1(Math.max(0, dLo - 0.2)), r1(Math.min(len, dHi + 0.2)), Math.round(open / total * 100) / 100];
    if (thin < REACH) H.wall = [Math.round(thin * 100) / 100, r1(thinAt)];
  });
}
/* ---------- flat faces, for the editor to push out or in (cad-edit.js) ----------
   A face whose normals all agree. Each: { t: [t0, t1] (its triangles), n (out of the part), w, h (its size, mm) } */
function flatFaces(pos, nor, idx, faces) {
  var out = [];
  faces.forEach(function (f) {
    var a = idx[f.t0 * 3], n = [nor[a * 3], nor[a * 3 + 1], nor[a * 3 + 2]], flat = true, lo = [Infinity, Infinity], hi = [-Infinity, -Infinity];
    var u = Math.abs(n[0]) < 0.9 ? [0, n[2], -n[1]] : [-n[2], 0, n[0]], ul = Math.hypot(u[0], u[1], u[2]) || 1;
    u = [u[0] / ul, u[1] / ul, u[2] / ul];
    var w = [n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]];
    for (var t = f.t0; t <= f.t1 && flat; t++) for (var k = 0; k < 3; k++) {
      var v = idx[t * 3 + k];
      if (nor[v * 3] * n[0] + nor[v * 3 + 1] * n[1] + nor[v * 3 + 2] * n[2] < 0.9999) { flat = false; break; }
      var x = pos[v * 3] * u[0] + pos[v * 3 + 1] * u[1] + pos[v * 3 + 2] * u[2], y = pos[v * 3] * w[0] + pos[v * 3 + 1] * w[1] + pos[v * 3 + 2] * w[2];
      if (x < lo[0]) lo[0] = x; if (x > hi[0]) hi[0] = x; if (y < lo[1]) lo[1] = y; if (y > hi[1]) hi[1] = y;
    }
    if (flat) out.push({ t: [f.t0, f.t1], n: n.map(function (x) { return Math.round(x * 1e4) / 1e4; }), w: Math.round((hi[0] - lo[0]) * 100) / 100, h: Math.round((hi[1] - lo[1]) * 100) / 100 });
  });
  return out;
}
// Gaussian elimination for a 3 × 3 system; null when it has no single answer.
function solve3(M, R) {
  var m = M.map(function (row, i) { return row.concat([R[i]]); });
  for (var c = 0; c < 3; c++) {
    var p = c; for (var r = c + 1; r < 3; r++) if (Math.abs(m[r][c]) > Math.abs(m[p][c])) p = r;
    if (Math.abs(m[p][c]) < 1e-12) return null;
    var tmp = m[c]; m[c] = m[p]; m[p] = tmp;
    for (var r2 = 0; r2 < 3; r2++) { if (r2 === c) continue; var f = m[r2][c] / m[c][c]; for (var k = c; k < 4; k++) m[r2][k] -= f * m[c][k]; }
  }
  return [m[0][3] / m[0][0], m[1][3] / m[1][1], m[2][3] / m[2][2]];
}
// A face's boundary: triangle edges used once inside the face. An edge used twice
// at the same place is the face's own seam (a cylinder wrapping round), not an edge.
function faceBoundary(pos, idx, t0, t1, weld, seen, out) {
  var local = new Map(), rep = new Map(), W = new Map();
  var w = function (v) { var id = W.get(v); if (id === undefined) { id = weld(pos[v * 3], pos[v * 3 + 1], pos[v * 3 + 2]); W.set(v, id); } return id; };
  for (var t = t0; t <= t1; t++) for (var e = 0; e < 3; e++) {
    var a = idx[t * 3 + e], b = idx[t * 3 + (e + 1) % 3], ka = w(a), kb = w(b);
    if (ka === kb) continue;
    var key = ka < kb ? ka * 67108864 + kb : kb * 67108864 + ka;
    local.set(key, (local.get(key) || 0) + 1);
    if (!rep.has(key)) rep.set(key, [a, b]);
  }
  local.forEach(function (c, key) {
    if (c !== 1 || seen.has(key)) return;
    seen.add(key);
    var ab = rep.get(key);
    out.push(pos[ab[0] * 3], pos[ab[0] * 3 + 1], pos[ab[0] * 3 + 2], pos[ab[1] * 3], pos[ab[1] * 3 + 1], pos[ab[1] * 3 + 2]);
  });
}

/* ---------- STL ---------- */
function readStl(buf) {
  var dv = new DataView(buf), len = buf.byteLength, tri = null, n = 0, i, j;
  if (len >= 84) { var cnt = dv.getUint32(80, true); if (84 + cnt * 50 === len && cnt > 0) { n = cnt; tri = new Float32Array(n * 9); for (i = 0; i < n; i++) { var o = 84 + i * 50 + 12; for (j = 0; j < 9; j++) tri[i * 9 + j] = dv.getFloat32(o + j * 4, true); } } }
  if (!tri) {
    var txt = new TextDecoder().decode(new Uint8Array(buf)), re = /vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)/g, arr = [], mm;
    while ((mm = re.exec(txt))) arr.push(+mm[1], +mm[2], +mm[3]);
    n = Math.floor(arr.length / 9); tri = Float32Array.from(arr.slice(0, n * 9));
  }
  if (!n) throw new Error('no-geometry');
  var nor = new Float32Array(n * 9), fn = new Float32Array(n * 3), sized = false;
  for (i = 0; i < tri.length; i++) if (!isFinite(tri[i])) throw new Error('no-geometry');
  for (i = 0; i < n; i++) {
    var b = i * 9, ux = tri[b + 3] - tri[b], uy = tri[b + 4] - tri[b + 1], uz = tri[b + 5] - tri[b + 2], vx = tri[b + 6] - tri[b], vy = tri[b + 7] - tri[b + 1], vz = tri[b + 8] - tri[b + 2];
    var nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, l = Math.hypot(nx, ny, nz) || 1;
    if (nx || ny || nz) sized = true;
    nx /= l; ny /= l; nz /= l; fn[i * 3] = nx; fn[i * 3 + 1] = ny; fn[i * 3 + 2] = nz;
    for (j = 0; j < 3; j++) { nor[b + j * 3] = nx; nor[b + j * 3 + 1] = ny; nor[b + j * 3 + 2] = nz; }
  }
  if (!sized) throw new Error('no-geometry');
  // Feature edges (folds over 28 degrees, and open borders), skipped on very dense meshes where they'd be noise.
  var edges = new Float32Array(0);
  if (n <= 400000) {
    var weld = welder(span(tri) * 1e-5), first = new Map(), keep = new Map(), cos = Math.cos(28 * Math.PI / 180), ids = new Int32Array(n * 3);
    for (i = 0; i < n * 3; i++) ids[i] = weld(tri[i * 3], tri[i * 3 + 1], tri[i * 3 + 2]);
    for (i = 0; i < n; i++) for (j = 0; j < 3; j++) {
      var a = i * 3 + j, c = i * 3 + (j + 1) % 3, ka = ids[a], kb = ids[c];
      if (ka === kb) continue;
      var key = ka < kb ? ka * 67108864 + kb : kb * 67108864 + ka, f = first.get(key);
      if (f === undefined) { first.set(key, i); keep.set(key, [a, c]); continue; }
      var d = fn[f * 3] * fn[i * 3] + fn[f * 3 + 1] * fn[i * 3 + 1] + fn[f * 3 + 2] * fn[i * 3 + 2];
      if (d >= cos) keep.delete(key);
    }
    var out = new Float32Array(keep.size * 6), k = 0;
    keep.forEach(function (ac) { out.set(tri.subarray(ac[0] * 3, ac[0] * 3 + 3), k); out.set(tri.subarray(ac[1] * 3, ac[1] * 3 + 3), k + 3); k += 6; });
    edges = out;
  }
  return { kind: 'mesh', pos: tri, nor: nor, idx: null, edges: edges, tris: n };
}

/* ---------- DXF: closed loops from lines, arcs, circles and polylines (with bulges) ---------- */
function readDxf(text) {
  var L = text.split(/\r\n|\r|\n/), i, ents = [], cur = null, inEnt = false;
  for (i = 0; i + 1 < L.length; i += 2) {
    var c = L[i].trim(), v = L[i + 1].trim();
    if (c === '2' && v === 'ENTITIES') { inEnt = true; continue; }
    if (!inEnt) continue;
    if (c === '0') { if (cur) ents.push(cur); if (v === 'ENDSEC') { cur = null; break; } cur = { t: v, g: [] }; continue; }
    if (cur) cur.g.push([+c, v]);
  }
  if (cur) ents.push(cur);
  var paths = [], poly = null;
  var arcPts = function (cx, cy, r, a0, a1) { if (a1 < a0) a1 += Math.PI * 2; var n = Math.max(6, Math.ceil((a1 - a0) / (Math.PI / 36))), p = []; for (var s = 0; s <= n; s++) { var a = a0 + (a1 - a0) * s / n; p.push(cx + Math.cos(a) * r, cy + Math.sin(a) * r); } return p; };
  // A polyline's vertices with bulges: a bulge b bends the segment to the next vertex into an arc of 4·atan(b).
  var withBulges = function (vs, closed) {
    var p = [], n = vs.length;
    for (var k = 0; k < n; k++) {
      var A = vs[k], B = vs[(k + 1) % n];
      p.push(A[0], A[1]);
      if (k === n - 1 && !closed) break;
      if (A[2]) {
        var th = 4 * Math.atan(A[2]), dx = B[0] - A[0], dy = B[1] - A[1], d = Math.hypot(dx, dy); if (!d) continue;
        var r = d / (2 * Math.sin(th / 2)), h = r * Math.cos(th / 2), mx = (A[0] + B[0]) / 2, my = (A[1] + B[1]) / 2;
        var cx = mx - h * dy / d, cy = my + h * dx / d, a0 = Math.atan2(A[1] - cy, A[0] - cx), steps = Math.max(4, Math.ceil(Math.abs(th) / (Math.PI / 36)));
        for (var s = 1; s < steps; s++) { var a = a0 + th * s / steps; p.push(cx + Math.cos(a) * Math.abs(r), cy + Math.sin(a) * Math.abs(r)); }
      }
    }
    if (closed) p.push(vs[0][0], vs[0][1]);
    return p;
  };
  var num = function (e, code) { for (var k = 0; k < e.g.length; k++) if (e.g[k][0] === code) return parseFloat(e.g[k][1]); return NaN; };
  ents.forEach(function (e) {
    if (e.t === 'LINE') paths.push([num(e, 10), num(e, 20), num(e, 11), num(e, 21)]);
    else if (e.t === 'CIRCLE') paths.push(arcPts(num(e, 10), num(e, 20), num(e, 40), 0, Math.PI * 2));
    else if (e.t === 'ARC') paths.push(arcPts(num(e, 10), num(e, 20), num(e, 40), num(e, 50) * Math.PI / 180, num(e, 51) * Math.PI / 180));
    else if (e.t === 'LWPOLYLINE') {
      var vs = [], closed = (num(e, 70) | 0) & 1;
      e.g.forEach(function (g) { if (g[0] === 10) vs.push([+g[1], 0, 0]); else if (g[0] === 20 && vs.length) vs[vs.length - 1][1] = +g[1]; else if (g[0] === 42 && vs.length) vs[vs.length - 1][2] = +g[1]; });
      if (vs.length > 1) paths.push(withBulges(vs, closed));
    }
    else if (e.t === 'POLYLINE') poly = { closed: (num(e, 70) | 0) & 1, vs: [] };
    else if (e.t === 'VERTEX' && poly) poly.vs.push([num(e, 10), num(e, 20), num(e, 42) || 0]);
    else if (e.t === 'SEQEND' && poly) { if (poly.vs.length > 1) paths.push(withBulges(poly.vs, poly.closed)); poly = null; }
    else if (e.t === 'SPLINE') {
      var fit = [], ctl = [];
      e.g.forEach(function (g) { if (g[0] === 11) fit.push([+g[1]]); else if (g[0] === 21 && fit.length) fit[fit.length - 1][1] = +g[1]; else if (g[0] === 10) ctl.push([+g[1]]); else if (g[0] === 20 && ctl.length) ctl[ctl.length - 1][1] = +g[1]; });
      var src = fit.length > 1 ? fit : ctl, p = [];
      src.forEach(function (q) { p.push(q[0], q[1]); });
      if (p.length >= 4) paths.push(p);
    }
    else if (e.t === 'ELLIPSE') {
      var cx = num(e, 10), cy = num(e, 20), ax = num(e, 11), ay = num(e, 21), ra = num(e, 40), t0 = num(e, 41) || 0, t1 = isNaN(num(e, 42)) ? Math.PI * 2 : num(e, 42);
      if (t1 < t0) t1 += Math.PI * 2;
      var pe = [], ns = 72;
      for (var s = 0; s <= ns; s++) { var t = t0 + (t1 - t0) * s / ns; pe.push(cx + ax * Math.cos(t) - ay * ra * Math.sin(t), cy + ay * Math.cos(t) + ax * ra * Math.sin(t)); }
      paths.push(pe);
    }
  });
  paths = paths.filter(function (p) { for (var k = 0; k < p.length; k++) if (!isFinite(p[k])) return false; return p.length >= 4; });
  if (!paths.length) throw new Error('no-geometry');
  var all = []; paths.forEach(function (p) { for (var k = 0; k < p.length; k += 2) all.push(p[k], p[k + 1], 0); });
  var eps = span(all) * 1e-4, segs = [];
  paths.forEach(function (p) { for (var k = 0; k + 3 < p.length; k += 2) segs.push(p[k], p[k + 1], p[k + 2], p[k + 3]); });
  return { kind: 'flat', loops: chain(paths, eps).map(function (l) { return new Float32Array(l); }), segs: new Float32Array(segs) };
}
// Joins open paths into closed loops; paths that never close are left out (drawn as lines only).
function chain(paths, eps) {
  var near = function (ax, ay, bx, by) { return Math.abs(ax - bx) <= eps && Math.abs(ay - by) <= eps; };
  var closed = function (p) { return p.length >= 8 && near(p[0], p[1], p[p.length - 2], p[p.length - 1]); };
  var loops = [], open = [];
  paths.forEach(function (p) { (closed(p) ? loops : open).push(p.slice()); });
  var rev = function (p) { var r = []; for (var k = p.length - 2; k >= 0; k -= 2) r.push(p[k], p[k + 1]); return r; };
  while (open.length) {
    var cur = open.pop(), grew = true;
    while (grew && !closed(cur)) {
      grew = false;
      for (var k = 0; k < open.length; k++) {
        var q = open[k], ex = cur[cur.length - 2], ey = cur[cur.length - 1];
        if (near(ex, ey, q[0], q[1])) cur = cur.concat(q.slice(2));
        else if (near(ex, ey, q[q.length - 2], q[q.length - 1])) cur = cur.concat(rev(q).slice(2));
        else if (near(cur[0], cur[1], q[q.length - 2], q[q.length - 1])) cur = q.concat(cur.slice(2));
        else if (near(cur[0], cur[1], q[0], q[1])) cur = rev(q).concat(cur.slice(2));
        else continue;
        open.splice(k, 1); grew = true; break;
      }
    }
    if (closed(cur)) loops.push(cur);
  }
  return loops;
}
