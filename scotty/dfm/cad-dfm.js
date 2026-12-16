/* Highland design checks: what a machinist looks for before cutting, run on the model's triangles by the quote page's
   worker (cad-worker.js) and the server on every upload (api/_lib/cad.js), so everyone sees the same findings.

   RNKDFM.run({ pos, nor, idx, faces: [{t0, t1}], holes (cad-worker.js findHoles), planes (flatFaces),
                material: 'Aluminum 6061 T6', open (edges used once), bodies })
     → { summary: {pass, warn, fail}, findings: [finding], setups, stock, casting: {summary, findings} }
   A finding: { rule, level: pass|warn|fail, title, value, limit, unit, why, fix, where: {faces, holes, points}, count }.
   Faces are B-rep face indexes, holes hole ids, points [x, y, z] in the file's mm. Every limit comes from the design
   guides of Protolabs, Hubs, Xometry, Fictiv and JLCCNC (listed on /guidelines). */
var RNKDFM = (function () {
  'use strict';

  // ---------- limits, by material ----------
  var FAMILIES = [['ss', /stainless|304|316|17-4/i], ['ti', /titan/i], ['al7', /7075/i], ['al', /alumin|6061|5052|2024/i], ['cu', /copper|brass|bronze|c110|c360/i], ['steel', /steel|1018|4140|a36/i], ['plastic', /acetal|delrin|pom|peek|nylon|plastic|uhmw|pvc|acrylic|abs|polycarb/i]];
  function family(m) { for (var i = 0; i < FAMILIES.length; i++) if (FAMILIES[i][1].test(m || '')) return FAMILIES[i][0]; return 'al'; }
  // Thread engagement needed, in diameters of the thread: what holds the screw's full strength.
  var ENGAGE = { steel: 1.2, ss: 1.2, ti: 1.2, al: 1.5, al7: 1.5, cu: 1.6, plastic: 2.5 };
  function limits(fam) {
    var plastic = fam === 'plastic', tough = fam === 'ti' || fam === 'ss';
    return { wallWarn: plastic ? 1.5 : tough ? 1.0 : 0.8, wallFail: plastic ? 1.0 : tough ? 0.6 : 0.5, engage: ENGAGE[fam] || 1.5, plastic: plastic };
  }
  // Common tap drills and the thread each makes: metric coarse and UNC (mm). A hole this size is taken as tapped.
  var TAPS = [[1.6, 2, 'M2'], [2.05, 2.5, 'M2.5'], [2.5, 3, 'M3'], [3.3, 4, 'M4'], [4.2, 5, 'M5'], [5.0, 6, 'M6'], [6.8, 8, 'M8'], [8.5, 10, 'M10'], [10.2, 12, 'M12'],
    [2.69, 3.51, '#6-32'], [3.26, 4.17, '#8-32'], [3.8, 4.83, '#10-24'], [4.04, 4.83, '#10-32'], [5.11, 6.35, '1/4-20'], [6.53, 7.94, '5/16-18'], [7.94, 9.53, '3/8-16'], [10.72, 12.7, '1/2-13']];
  function tapOf(d) { for (var i = 0; i < TAPS.length; i++) if (Math.abs(TAPS[i][0] - d) <= 0.06) return { major: TAPS[i][1], name: TAPS[i][2] }; return null; }

  // ---------- vectors ----------
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function unit(v) { var l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; }
  var DIRS = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
  var GRAZE = 0.1; // reach rays pass facets within about 6 degrees of lying along them (Grid.cast)
  // Reach rays start this far off the surface: past the facets a tessellated curved wall has tilted around holes
  // (their sag is under 0.2 mm at the reader's tolerance), and smaller than any cutter, so no real undercut hides.
  var REACH_OFF = 0.2;
  var DIR_NAMES = ['+X', '−X', '+Y', '−Y', '+Z', '−Z'];

  // ---------- a grid of triangles, for casting rays through the part ----------
  function Grid(pos, idx) {
    var nt = idx.length / 3, bb = new Float32Array(nt * 6), lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity], t, k;
    for (t = 0; t < nt; t++) {
      var a = idx[t * 3] * 3, b = idx[t * 3 + 1] * 3, c = idx[t * 3 + 2] * 3;
      for (k = 0; k < 3; k++) { var mn = Math.min(pos[a + k], pos[b + k], pos[c + k]), mx = Math.max(pos[a + k], pos[b + k], pos[c + k]); bb[t * 6 + k] = mn; bb[t * 6 + 3 + k] = mx; if (mn < lo[k]) lo[k] = mn; if (mx > hi[k]) hi[k] = mx; }
    }
    var ext = [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]], cs = Math.max(Math.max(ext[0], ext[1], ext[2]) / 48, 0.2);
    var n = [0, 1, 2].map(function (i) { return Math.max(1, Math.ceil(ext[i] / cs) + 1); }), cells = new Map(), big = [];
    var cell = function (v, i) { return Math.min(n[i] - 1, Math.max(0, Math.floor((v - lo[i]) / cs))); };
    for (t = 0; t < nt; t++) {
      var x0 = cell(bb[t * 6], 0), x1 = cell(bb[t * 6 + 3], 0), y0 = cell(bb[t * 6 + 1], 1), y1 = cell(bb[t * 6 + 4], 1), z0 = cell(bb[t * 6 + 2], 2), z1 = cell(bb[t * 6 + 5], 2);
      if ((x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1) > 512) { big.push(t); continue; }
      for (var x = x0; x <= x1; x++) for (var y = y0; y <= y1; y++) for (var z = z0; z <= z1; z++) { var key = (x * n[1] + y) * n[2] + z, l = cells.get(key); if (l) l.push(t); else cells.set(key, [t]); }
    }
    this.pos = pos; this.idx = idx; this.lo = lo; this.hi = hi; this.cs = cs; this.n = n; this.cells = cells; this.big = big; this.stamp = new Int32Array(nt); this.ray = 0;
  }
  // |cos| of the angle between direction d (unit) and triangle t's normal.
  Grid.prototype.cosTo = function (t, d) {
    var p = this.pos, i = this.idx, a = i[t * 3] * 3, b = i[t * 3 + 1] * 3, c = i[t * 3 + 2] * 3;
    var ux = p[b] - p[a], uy = p[b + 1] - p[a + 1], uz = p[b + 2] - p[a + 2], vx = p[c] - p[a], vy = p[c + 1] - p[a + 1], vz = p[c + 2] - p[a + 2];
    var nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, ln = Math.hypot(nx, ny, nz);
    return ln ? Math.abs(nx * d[0] + ny * d[1] + nz * d[2]) / ln : 1;
  };
  // Möller–Trumbore: distance along the ray to triangle t, or -1.
  Grid.prototype.hit = function (t, o, d) {
    var p = this.pos, i = this.idx, a = i[t * 3] * 3, b = i[t * 3 + 1] * 3, c = i[t * 3 + 2] * 3;
    var e1x = p[b] - p[a], e1y = p[b + 1] - p[a + 1], e1z = p[b + 2] - p[a + 2], e2x = p[c] - p[a], e2y = p[c + 1] - p[a + 1], e2z = p[c + 2] - p[a + 2];
    var px = d[1] * e2z - d[2] * e2y, py = d[2] * e2x - d[0] * e2z, pz = d[0] * e2y - d[1] * e2x, det = e1x * px + e1y * py + e1z * pz;
    if (det > -1e-12 && det < 1e-12) return -1;
    var inv = 1 / det, sx = o[0] - p[a], sy = o[1] - p[a + 1], sz = o[2] - p[a + 2], u = (sx * px + sy * py + sz * pz) * inv;
    if (u < -1e-7 || u > 1 + 1e-7) return -1;
    var qx = sy * e1z - sz * e1y, qy = sz * e1x - sx * e1z, qz = sx * e1y - sy * e1x, v = (d[0] * qx + d[1] * qy + d[2] * qz) * inv;
    if (v < -1e-7 || u + v > 1 + 1e-7) return -1;
    var s = (e2x * qx + e2y * qy + e2z * qz) * inv;
    return s > 1e-5 ? s : -1;
  };
  // The nearest triangle the ray o + s·d (d unit) meets before maxS: {s, t} or null, walking the grid cell by cell.
  // graze: ignore triangles the ray runs nearly along (|cos| to their normal under it). A tool moving along a curved
  // wall isn't stopped by the wall, but a tessellated wall broken up by holes has facets tilted a few degrees off
  // the axis, and a ray skimming it clips them.
  Grid.prototype.cast = function (o, d, maxS, skip, graze) {
    var r = ++this.ray, best = null, st = this.stamp, self = this, bo = this.bodyOf, only = bo && skip >= 0 ? bo[skip] : -1;
    var test = function (t) { if (st[t] === r || t === skip) return; st[t] = r; if (only >= 0 && bo[t] !== only) return; if (graze && self.cosTo(t, d) < graze) return; var s = self.hit(t, o, d); if (s > 0 && s < maxS && (!best || s < best.s)) best = { s: s, t: t }; };
    this.big.forEach(test);
    var cs = this.cs, lo = this.lo, n = this.n, i, cellIdx = [], step = [], tMax = [], tDelta = [];
    // Enter the grid's box, if the ray starts outside it.
    var t0 = 0, t1 = maxS;
    for (i = 0; i < 3; i++) {
      var bmin = lo[i], bmax = lo[i] + n[i] * cs;
      if (Math.abs(d[i]) < 1e-12) { if (o[i] < bmin || o[i] > bmax) return best; continue; }
      var ta = (bmin - o[i]) / d[i], tb = (bmax - o[i]) / d[i]; if (ta > tb) { var tmp = ta; ta = tb; tb = tmp; }
      t0 = Math.max(t0, ta); t1 = Math.min(t1, tb);
    }
    if (t0 > t1) return best;
    for (i = 0; i < 3; i++) {
      var p = o[i] + d[i] * (t0 + 1e-9);
      cellIdx[i] = Math.min(n[i] - 1, Math.max(0, Math.floor((p - lo[i]) / cs)));
      step[i] = d[i] > 0 ? 1 : d[i] < 0 ? -1 : 0;
      var edge = lo[i] + (cellIdx[i] + (step[i] > 0 ? 1 : 0)) * cs;
      tMax[i] = step[i] ? (edge - o[i]) / d[i] : Infinity; tDelta[i] = step[i] ? cs / Math.abs(d[i]) : Infinity;
    }
    for (var guard = 0; guard < 4096; guard++) {
      var l = this.cells.get((cellIdx[0] * n[1] + cellIdx[1]) * n[2] + cellIdx[2]);
      if (l) for (var j = 0; j < l.length; j++) test(l[j]);
      var ax = tMax[0] < tMax[1] ? (tMax[0] < tMax[2] ? 0 : 2) : (tMax[1] < tMax[2] ? 1 : 2);
      if (best && best.s <= tMax[ax]) return best; // nothing past this cell can be nearer
      if (tMax[ax] > t1) return best;
      cellIdx[ax] += step[ax];
      if (cellIdx[ax] < 0 || cellIdx[ax] >= n[ax]) return best;
      tMax[ax] += tDelta[ax];
    }
    return best;
  };

  // ---------- per triangle: centroid, normal, area; per face: which triangles ----------
  function triangles(pos, idx) {
    var nt = idx.length / 3, C = new Float32Array(nt * 3), N = new Float32Array(nt * 3), A = new Float32Array(nt);
    for (var t = 0; t < nt; t++) {
      var a = idx[t * 3] * 3, b = idx[t * 3 + 1] * 3, c = idx[t * 3 + 2] * 3;
      var ux = pos[b] - pos[a], uy = pos[b + 1] - pos[a + 1], uz = pos[b + 2] - pos[a + 2], vx = pos[c] - pos[a], vy = pos[c + 1] - pos[a + 1], vz = pos[c + 2] - pos[a + 2];
      var nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, l = Math.hypot(nx, ny, nz);
      A[t] = l / 2; if (l) { N[t * 3] = nx / l; N[t * 3 + 1] = ny / l; N[t * 3 + 2] = nz / l; }
      for (var k = 0; k < 3; k++) C[t * 3 + k] = (pos[a + k] + pos[b + k] + pos[c + k]) / 3;
    }
    return { C: C, N: N, A: A, nt: nt };
  }
  // Triangles to sample, area weighted, at most max (all of them when there are few).
  function sample(T, max) {
    if (T.nt <= max) { var all = []; for (var i = 0; i < T.nt; i++) if (T.A[i] > 0) all.push(i); return all; }
    var total = 0, t; for (t = 0; t < T.nt; t++) total += T.A[t];
    var stepA = total / max, acc = stepA / 2, out = [];
    for (t = 0; t < T.nt; t++) { acc += T.A[t]; while (acc >= stepA) { out.push(t); acc -= stepA; } }
    return out;
  }
  function faceOf(faces, nt) { var f = new Int32Array(nt).fill(-1); faces.forEach(function (x, i) { for (var t = x.t0; t <= x.t1 && t < nt; t++) f[t] = i; }); return f; }

  // ---------- wall thickness: from each sample, straight into the metal to the far side ----------
  function thickness(G, T, samples) {
    var out = new Float32Array(samples.length).fill(Infinity);
    samples.forEach(function (t, i) {
      var n = [T.N[t * 3], T.N[t * 3 + 1], T.N[t * 3 + 2]], d = [-n[0], -n[1], -n[2]], o = [T.C[t * 3] + d[0] * 1e-4, T.C[t * 3 + 1] + d[1] * 1e-4, T.C[t * 3 + 2] + d[2] * 1e-4];
      var h = G.cast(o, d, 1e6, t);
      // The far side of a wall faces out along the ray; anything else (a crack in the mesh) isn't a wall.
      if (h && T.N[h.t * 3] * d[0] + T.N[h.t * 3 + 1] * d[1] + T.N[h.t * 3 + 2] * d[2] > 0.2) out[i] = h.s;
    });
    return out;
  }

  // ---------- reach: which of the six tool directions sees each sample ----------
  function reach(G, T, samples) {
    var mask = new Uint8Array(samples.length);
    samples.forEach(function (t, i) {
      var n = [T.N[t * 3], T.N[t * 3 + 1], T.N[t * 3 + 2]], c = [T.C[t * 3] + n[0] * REACH_OFF, T.C[t * 3 + 1] + n[1] * REACH_OFF, T.C[t * 3 + 2] + n[2] * REACH_OFF];
      for (var k = 0; k < 6; k++) { var d = DIRS[k]; if (dot(n, d) < -0.02) continue; if (!G.cast(c, d, 1e6, t, GRAZE)) mask[i] |= 1 << k; }
    });
    return mask;
  }
  // The fewest directions that reach (nearly) everything reachable: a greedy cover, by area.
  function cover(mask, samples, T) {
    var left = [], chosen = [], total = 0;
    samples.forEach(function (t, i) { if (mask[i] & 63) { left.push(i); total += T.A[t]; } }); // bit 64: a hole wall reached along its own axis
    while (left.length && chosen.length < 6) {
      var best = -1, bestA = 0;
      for (var k = 0; k < 6; k++) { if (chosen.indexOf(k) >= 0) continue; var a = 0; left.forEach(function (i) { if (mask[i] & (1 << k)) a += T.A[samples[i]]; }); if (a > bestA) { bestA = a; best = k; } }
      if (best < 0 || bestA < total * 0.002) break;
      chosen.push(best); left = left.filter(function (i) { return !(mask[i] & (1 << best)); });
    }
    return chosen;
  }

  // ---------- round faces that aren't holes: internal corners and slot ends ----------
  // A cylinder face (cad-worker.js findHoles' test), concave and under half round: a corner a cutter leaves, of
  // the cutter's radius. outside: the convex ones up to R12 instead, rounded outside edges, each a corner-rounding
  // cutter of its radius (a chamfer mill does any chamfer).
  function fillets(pos, nor, idx, faces, holes, outside) {
    if (!nor) return [];
    var inHole = {}; (holes || []).forEach(function (h) { for (var i = 0; i < h.tris.length; i += 2) inHole[h.tris[i]] = 1; });
    var out = [];
    faces.forEach(function (f, fi) {
      if (inHole[f.t0]) return;
      var vs = {}, V = [];
      for (var t = f.t0; t <= f.t1; t++) for (var k = 0; k < 3; k++) { var v = idx[t * 3 + k]; if (!vs[v]) { vs[v] = 1; V.push(v); } }
      if (V.length < 6) return;
      var N = function (v) { return [nor[v * 3], nor[v * 3 + 1], nor[v * 3 + 2]]; }, P = function (v) { return [pos[v * 3], pos[v * 3 + 1], pos[v * 3 + 2]]; };
      var n0 = N(V[0]), a = null, best = 0;
      V.forEach(function (v) { var c = cross(n0, N(v)), l = Math.hypot(c[0], c[1], c[2]); if (l > best) { best = l; a = c; } });
      if (best < 0.15) return; // flat, or nearly
      a = unit(a);
      for (var i = 0; i < V.length; i++) if (Math.abs(dot(N(V[i]), a)) > 0.03) return;
      var u = unit(cross(a, Math.abs(a[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0])), w = cross(a, u);
      // The axis: where the normals, followed back, meet (least squares in the plane square to it).
      var sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, bx = 0, by = 0, lo = Infinity, hi = -Infinity;
      V.forEach(function (v) {
        var p = P(v), n = N(v), px = dot(p, u), py = dot(p, w), nx = dot(n, u), ny = dot(n, w), m00 = 1 - nx * nx, m01 = -nx * ny, m11 = 1 - ny * ny;
        sxx += m00; sxy += m01; syy += m11; bx += m00 * px + m01 * py; by += m01 * px + m11 * py;
        var z = dot(p, a); if (z < lo) lo = z; if (z > hi) hi = z;
      });
      var det = sxx * syy - sxy * sxy; if (Math.abs(det) < 1e-9) return;
      var cx = (bx * syy - by * sxy) / det, cy = (by * sxx - bx * sxy) / det, rs = 0, concave = 0, angs = [], arc = [];
      V.forEach(function (v) {
        var p = P(v), n = N(v), dx = dot(p, u) - cx, dy = dot(p, w) - cy, r = Math.hypot(dx, dy); rs += r;
        concave += (dot(n, u) * dx + dot(n, w) * dy) < 0 ? 1 : -1; angs.push(Math.atan2(dy, dx)); arc.push([angs[angs.length - 1], dot(p, u), dot(p, w)]);
      });
      var r = rs / V.length; if (!(r > 0.05) || r > 200) return;
      // How far round it goes: 2π less the largest gap between its points, seen down the axis.
      angs.sort(function (p, q) { return p - q; }); var gap = angs[0] + Math.PI * 2 - angs[angs.length - 1], from = angs[0];
      for (var j = 1; j < angs.length; j++) if (angs[j] - angs[j - 1] > gap) { gap = angs[j] - angs[j - 1]; from = angs[j]; }
      var sweep = Math.PI * 2 - gap;
      if ((outside ? concave >= 0 || r > 12 : concave <= 0) || sweep > Math.PI * 1.05) return;
      var mid = [0, 0, 0]; V.forEach(function (v) { var p = P(v); mid[0] += p[0]; mid[1] += p[1]; mid[2] += p[2]; });
      out.push({ face: fi, r: r, len: hi - lo, axis: a, at: [mid[0] / V.length, mid[1] / V.length, mid[2] / V.length], sweep: sweep,
        tri: f.t0, u: u, w: w, lo: lo, hi: hi, arc: arc.map(function (q) { return [(q[0] - from + Math.PI * 4) % (Math.PI * 2), q[1], q[2]]; }).sort(function (p, q) { return p[0] - q[0]; }) });
    });
    return out;
  }

  // ---------- a floor radius: the fillet along a pocket's floor or a rib, cut from the side ----------
  // A bull nose or ball cutter coming square to the fillet's axis, down the normal of one of the two faces it joins (or
  // down the middle of a round-bottomed groove), leaves the radius as it moves along, however long the fillet is. What
  // limits it is how deep it works and how wide a cutter the space takes. { deep, d } in mm for the easier way in, or
  // null when both are shut: a pocket's upright corner, cut along its axis.
  var CUTTER = 20, HOLDER = 25; // the widest end mill a shop stocks, and half a holder: metal nearer than that makes the cutter longer
  function fromSide(G, x) {
    // The circle through the arc's ends and middle: the vertices lie on it, where their normals lean with the facets.
    var A = x.arc[0], B = x.arc[x.arc.length >> 1], C = x.arc[x.arc.length - 1];
    var bx = B[1] - A[1], by = B[2] - A[2], cx = C[1] - A[1], cy = C[2] - A[2], D = 2 * (bx * cy - by * cx); if (Math.abs(D) < 1e-9) return null;
    var b2 = bx * bx + by * by, c2 = cx * cx + cy * cy, ox = (cy * b2 - by * c2) / D, oy = (bx * c2 - cx * b2) / D, r = Math.hypot(ox, oy);
    var add = function (p, d, s) { return [p[0] + d[0] * s, p[1] + d[1] * s, p[2] + d[2] * s]; };
    var flat = function (a, b) { return add([x.u[0] * a, x.u[1] * a, x.u[2] * a], x.w, b); }, o = flat(A[1] + ox, A[2] + oy);
    var nA = flat(ox / r, oy / r), nC = flat((ox - cx) / r, (oy - cy) / r), nM = unit(flat(-cy, cx)); // out of the metal at each end, and square to the chord
    if (dot(nM, flat(bx, by)) > 0) nM = [-nM[0], -nM[1], -nM[2]];
    var Z = [0.07, 0.21, 0.36, 0.5, 0.64, 0.79, 0.93].map(function (k) { return add(o, x.axis, x.lo + (x.hi - x.lo) * k); }), best = null;
    (x.sweep > 1.75 ? [nM] : [nA, nC]).forEach(function (d) { // past 100° the faces lean over each other: in between them
      if (Z.some(function (c) { return [nA, nM, nC].some(function (n) { return G.cast(add(c, n, Math.min(REACH_OFF, r / 2) - r), d, 1e6, x.tri, GRAZE); }); })) return;
      var across = unit(cross(x.axis, d)), top = 0, i;
      for (i = 0; i < 3; i++) top += d[i] * ((d[i] > 0 ? G.hi[i] : G.lo[i]) - Z[3][i]);
      var way = null;
      Z.forEach(function (c) {
        var deep = r, wide = Math.max(CUTTER, 2 * r), n = 24;
        for (i = 0; i < n; i++) [across, x.axis].forEach(function (s) {
          var p = add(c, d, top * i / n), a = G.cast(p, s, HOLDER, x.tri), b = G.cast(p, [-s[0], -s[1], -s[2]], HOLDER, x.tri);
          if (a && b) wide = Math.min(wide, a.s + b.s);
          if (a || b) deep = r + top * (i + 1) / n;
        });
        if (!way || deep / wide > way.deep / way.d) way = { deep: deep, d: wide };
      });
      if (!best || way.deep / way.d < best.deep / best.d) best = way;
    });
    return best;
  }

  // Welding: vertices at the same point (to a millionth of the part's size) share one id.
  function weld(pos) {
    var lo = Infinity, hi = -Infinity; for (var i = 0; i < pos.length; i++) { if (pos[i] < lo) lo = pos[i]; if (pos[i] > hi) hi = pos[i]; }
    var eps = ((hi - lo) || 1) * 1e-6, ids = new Map(), W = new Int32Array(pos.length / 3);
    for (var v = 0; v < W.length; v++) { var k = Math.round(pos[v * 3] / eps) + ',' + Math.round(pos[v * 3 + 1] / eps) + ',' + Math.round(pos[v * 3 + 2] / eps), id = ids.get(k); if (id === undefined) { id = ids.size; ids.set(k, id); } W[v] = id; }
    return { W: W, n: ids.size };
  }

  // ---------- sharp internal edges: two flat faces meeting in a valley no round cutter makes ----------
  function sharpCorners(pos, idx, faceIx, planes, faces) {
    var flat = {}; (planes || []).forEach(function (p) { for (var t = p.t[0]; t <= p.t[1]; t++) flat[t] = 1; });
    var W = weld(pos).W;
    var edges = new Map(), nt = idx.length / 3;
    for (var t = 0; t < nt; t++) for (var e = 0; e < 3; e++) {
      var a = idx[t * 3 + e], b = idx[t * 3 + (e + 1) % 3], wa = W[a], wb = W[b]; if (wa === wb) continue;
      var key = wa < wb ? wa * 4194304 + wb : wb * 4194304 + wa, x = edges.get(key);
      if (x) x.push(t, a, b, idx[t * 3 + (e + 2) % 3]); else edges.set(key, [t, a, b, idx[t * 3 + (e + 2) % 3]]);
    }
    var P = function (q) { return [pos[q * 3], pos[q * 3 + 1], pos[q * 3 + 2]]; }, runs = new Map();
    edges.forEach(function (x) {
      if (x.length !== 8) return;
      var t1 = x[0], t2 = x[4]; if (faceIx[t1] === faceIx[t2] || !flat[t1] || !flat[t2]) return;
      var A = P(x[1]), B = P(x[2]), C1 = P(x[3]), C2 = P(x[7]);
      var n1 = unit(cross([B[0] - A[0], B[1] - A[1], B[2] - A[2]], [C1[0] - A[0], C1[1] - A[1], C1[2] - A[2]]));
      var n2 = unit(cross([A[0] - B[0], A[1] - B[1], A[2] - B[2]], [C2[0] - B[0], C2[1] - B[1], C2[2] - B[2]]));
      var dirE = unit([B[0] - A[0], B[1] - A[1], B[2] - A[2]]);
      // A valley (the second face rises in front of the first), 60 to 120 degrees, along a principal axis with both
      // faces square to it: an inside corner a cutter along that axis leaves round.
      if (dot(n1, [C2[0] - A[0], C2[1] - A[1], C2[2] - A[2]]) <= 1e-6) return;
      var along = -1; for (var q = 0; q < 3; q++) if (Math.abs(dirE[q]) > 0.996) along = q;
      if (along < 0 || Math.abs(n1[along]) > 0.02 || Math.abs(n2[along]) > 0.02 || Math.abs(dot(n1, n2)) > 0.5) return;
      var len = Math.hypot(B[0] - A[0], B[1] - A[1], B[2] - A[2]);
      // Segments along the same line join into one corner.
      var o = [0, 1, 2].filter(function (i2) { return i2 !== along; }), rk = along + ':' + Math.round(A[o[0]] * 100) + ':' + Math.round(A[o[1]] * 100), run = runs.get(rk);
      if (!run) runs.set(rk, run = { along: along, len: 0, lo: Infinity, hi: -Infinity, at: A, n1: n1, n2: n2 });
      run.len += len; run.lo = Math.min(run.lo, A[along], B[along]); run.hi = Math.max(run.hi, A[along], B[along]);
    });
    var out = []; runs.forEach(function (x) { if (x.hi - x.lo >= 0.5) { var at = x.at.slice(); at[x.along] = (x.lo + x.hi) / 2; out.push({ along: x.along, len: x.hi - x.lo, at: at, n1: x.n1, n2: x.n2 }); } });
    return out;
  }

  // ---------- edges to break: two faces meeting at a sharp edge, outside (a burr to take off, a chamfer mill's
  // pass) or inside. Faces meeting under 25° are a blend running into a face, not an edge. mm of each. ----------
  function edgeLengths(pos, idx, faceIx, T) {
    var W = weld(pos).W, first = new Map(), nt = idx.length / 3, out = 0, inside = 0;
    for (var t = 0; t < nt; t++) for (var e = 0; e < 3; e++) {
      var a = idx[t * 3 + e], b = idx[t * 3 + (e + 1) % 3], wa = W[a], wb = W[b]; if (wa === wb) continue;
      var key = wa < wb ? wa * 4194304 + wb : wb * 4194304 + wa, t1 = first.get(key);
      if (t1 === undefined) { first.set(key, t); continue; }
      first.delete(key);
      if (faceIx[t1] === faceIx[t]) continue;
      var n1 = [T.N[t1 * 3], T.N[t1 * 3 + 1], T.N[t1 * 3 + 2]], n2 = [T.N[t * 3], T.N[t * 3 + 1], T.N[t * 3 + 2]];
      if (dot(n1, n2) > 0.906) continue;
      var len = Math.hypot(pos[b * 3] - pos[a * 3], pos[b * 3 + 1] - pos[a * 3 + 1], pos[b * 3 + 2] - pos[a * 3 + 2]);
      // Outside when the second face falls away behind the first.
      if (dot(n1, [T.C[t * 3] - pos[a * 3], T.C[t * 3 + 1] - pos[a * 3 + 1], T.C[t * 3 + 2] - pos[a * 3 + 2]]) < 0) out += len; else inside += len;
    }
    return { out: f1(out), in: f1(inside) };
  }

  // ---------- shells: an enclosed void is a shell whose normals point in ----------
  function shells(pos, idx) {
    var wd = weld(pos), W = wd.W, i;
    var par = new Int32Array(wd.n); for (i = 0; i < par.length; i++) par[i] = i;
    var root = function (x) { while (par[x] !== x) x = par[x] = par[par[x]]; return x; };
    var nt = idx.length / 3, t;
    for (t = 0; t < nt; t++) { var a = root(W[idx[t * 3]]), b = root(W[idx[t * 3 + 1]]), c = root(W[idx[t * 3 + 2]]); if (a !== b) par[b] = a; var a2 = root(a), c2 = root(c); if (a2 !== c2) par[c2] = a2; }
    var vol = new Map(), at = new Map();
    for (t = 0; t < nt; t++) {
      var ia = idx[t * 3] * 3, ib = idx[t * 3 + 1] * 3, ic = idx[t * 3 + 2] * 3, r = root(W[idx[t * 3]]);
      var s = pos[ia] * (pos[ib + 1] * pos[ic + 2] - pos[ib + 2] * pos[ic + 1]) - pos[ia + 1] * (pos[ib] * pos[ic + 2] - pos[ib + 2] * pos[ic]) + pos[ia + 2] * (pos[ib] * pos[ic + 1] - pos[ib + 1] * pos[ic]);
      vol.set(r, (vol.get(r) || 0) + s / 6); if (!at.has(r)) at.set(r, [pos[ia], pos[ia + 1], pos[ia + 2]]);
    }
    var out = []; vol.forEach(function (V, r) { out.push({ vol: V, at: at.get(r) }); });
    return out;
  }

  // ---------- the checks ----------
  var f1 = function (v) { return Math.round(v * 10) / 10; }, f2 = function (v) { return Math.round(v * 100) / 100; };
  function F(rule, level, title, o) { var x = { rule: rule, level: level, title: title }; for (var k in o) x[k] = o[k]; return x; }

  // Edges used once over the welded mesh: an open shell, a surface model, a bad export.
  function openEdges(pos, idx) {
    var W = weld(pos).W;
    var count = new Map();
    for (var t = 0; t < idx.length; t += 3) for (var e = 0; e < 3; e++) {
      var a = W[idx[t + e]], b = W[idx[t + (e + 1) % 3]]; if (a === b) continue;
      var key = a < b ? a * 4194304 + b : b * 4194304 + a; count.set(key, (count.get(key) || 0) + 1);
    }
    var open = 0; count.forEach(function (n) { if (n === 1) open++; });
    return open;
  }

  // ---------- a turned part: nearly every face's normal lies in a plane through one axis ----------
  // The same test as cam-lathe.js revolveInfo, here because the price needs it where no CAM is loaded (keep the two
  // alike: tests/price.test.mjs holds them to each other). { axis, dia, len, share } in the file's mm, or null.
  // min: the share that counts (0.97); a mostly round part (a sleeve with cross holes) is asked for at 0.9 (turnMill).
  function turnOf(pos, idx, lo, hi, min) {
    var best = null;
    for (var k = 0; k < 3; k++) {
      var ij = [0, 1, 2].filter(function (x) { return x !== k; }), i = ij[0], j = ij[1], si = hi[i] - lo[i], sj = hi[j] - lo[j];
      if (Math.abs(si - sj) > 0.02 * Math.max(si, sj) + 0.05) continue; // a turned part is round across its axis
      var ci = (hi[i] + lo[i]) / 2, cj = (hi[j] + lo[j]) / 2, all = 0, on = 0;
      for (var t = 0; t < idx.length; t += 3) {
        var a = idx[t] * 3, b = idx[t + 1] * 3, c = idx[t + 2] * 3;
        var n = cross([pos[b] - pos[a], pos[b + 1] - pos[a + 1], pos[b + 2] - pos[a + 2]], [pos[c] - pos[a], pos[c + 1] - pos[a + 1], pos[c + 2] - pos[a + 2]]), ln = Math.hypot(n[0], n[1], n[2]);
        if (ln < 1e-12) continue;
        var ri = (pos[a + i] + pos[b + i] + pos[c + i]) / 3 - ci, rj = (pos[a + j] + pos[b + j] + pos[c + j]) / 3 - cj, rl = Math.hypot(ri, rj);
        all += ln / 2;
        if (rl < 1e-6 || Math.abs((n[i] * -rj + n[j] * ri) / (ln * rl)) < 0.06) on += ln / 2; // the normal's share along the circle there
      }
      var share = all ? on / all : 0;
      if (!best || share > best.share) best = { axis: 'XYZ'[k], dia: Math.max(si, sj), len: hi[k] - lo[k], share: share };
    }
    return best && best.share >= (min || 0.97) ? { axis: best.axis, dia: f2(best.dia), len: f2(best.len), share: Math.round(best.share * 1000) / 1000 } : null;
  }

  // ---------- measure: the geometry, once per file (heavy: rays through the part) ----------
  // Everything the checks need, material aside, so the page can judge again when the material changes.
  function measure(m) {
    var t0 = Date.now(), pos = m.pos, idx = m.idx, faces = m.faces && m.faces.length ? m.faces : [{ t0: 0, t1: idx.length / 3 - 1 }];
    var T = triangles(pos, idx), G = new Grid(pos, idx), faceIx = faceOf(faces, T.nt), smp = sample(T, 9000);
    if (m.bodyOf && (m.bodies || 1) > 1) G.bodyOf = m.bodyOf; // rays stay in their own body
    var box = { lo: G.lo, hi: G.hi }, sorted = [0, 1, 2].map(function (k) { return box.hi[k] - box.lo[k]; }).sort(function (a, b) { return b - a; });
    var voids = shells(pos, idx).filter(function (s) { return s.vol < -1e-3; }).map(function (s) { return { vol: -s.vol, at: s.at.map(f2) }; });
    var th = thickness(G, T, smp), perFace = {}, allT = [], thin = [];
    smp.forEach(function (t, i) {
      var v = th[i]; if (!isFinite(v)) return; allT.push(v); var f = faceIx[t]; if (!(f in perFace) || v < perFace[f]) perFace[f] = f2(v);
      // Thin spots by triangle, so the model lights the spot, not the whole face (under 2 mm: casting's limit, the thickest).
      if (v < 2) thin.push([t, f2(v), f1(T.C[t * 3]), f1(T.C[t * 3 + 1]), f1(T.C[t * 3 + 2])]);
    });
    thin.sort(function (a, b) { return a[1] - b[1]; }); thin = thin.slice(0, 3000);
    allT.sort(function (a, b) { return a - b; });
    var holes = (m.holes || []).filter(function (h) { return !h.cut; }).map(function (h) { var tap = tapOf(h.d); return { id: h.id, d: h.d, len: h.len, cbore: !!h.cbore, wall: h.wall ? h.wall[0] : null, tap: tap }; });
    var fl = fillets(pos, m.nor, idx, faces, m.holes).map(function (x) {
      var o = { face: x.face, r: f2(x.r), len: f2(x.len) }, s = x.len > 8 * x.r && fromSide(G, x);
      if (s && s.deep / s.d < x.len / (2 * x.r)) o.side = { deep: f2(s.deep), d: f2(s.d) };
      return o;
    });
    var rounds = fillets(pos, m.nor, idx, faces, m.holes, true).map(function (x) { return { face: x.face, r: f2(x.r), len: f2(x.len) }; });
    var edge = edgeLengths(pos, idx, faceIx, T);
    // Every valley matters to a casting; to a cutter only those it can't reach. A flat end mill coming in along either
    // face's normal leaves the edge sharp (a pocket's floor to its wall), so a valley counts only when both ways are shut.
    var valleys = sharpCorners(pos, idx, faceIx, m.planes, faces), small = function (s) { return { along: s.along, len: f1(s.len), at: s.at.map(f2) }; };
    var sharp = valleys.filter(function (s) {
      var b = unit([s.n1[0] + s.n2[0], s.n1[1] + s.n2[1], s.n1[2] + s.n2[2]]), c = [s.at[0] + b[0] * REACH_OFF, s.at[1] + b[1] * REACH_OFF, s.at[2] + b[2] * REACH_OFF];
      return G.cast(c, s.n1, 1e6, -1, GRAZE) && G.cast(c, s.n2, 1e6, -1, GRAZE);
    }).map(small);
    valleys = valleys.map(small);
    var mask = reach(G, T, smp), dirs = cover(mask, smp, T), blindA = 0, allA = 0, blindFaces = {};
    // A drill reaches a round hole's wall along the hole's own axis, which the six directions miss when the hole is
    // at an angle (radial holes round a tube, a hole drilled at 30 degrees): those walls count as reached, and the
    // holes at an angle are counted, because each needs the 5 axis (or a setup of its own on the 3 axis).
    var axisOf = {}, angled = 0;
    (m.holes || []).forEach(function (h) {
      if (!h.tris || !h.a) return;
      for (var k = 0; k + 1 < h.tris.length; k += 2) for (var t = h.tris[k]; t <= h.tris[k + 1]; t++) axisOf[t] = h.a; // tris: [t0, t1, ...] ranges
      if (!h.cut && Math.max(Math.abs(h.a[0]), Math.abs(h.a[1]), Math.abs(h.a[2])) < 0.999) angled++;
    });
    smp.forEach(function (t, i) {
      var a = axisOf[t]; if (mask[i] || !a) return;
      var c = [T.C[t * 3] + T.N[t * 3] * REACH_OFF, T.C[t * 3 + 1] + T.N[t * 3 + 1] * REACH_OFF, T.C[t * 3 + 2] + T.N[t * 3 + 2] * REACH_OFF];
      if (!G.cast(c, a, 1e6, t, GRAZE) || !G.cast(c, [-a[0], -a[1], -a[2]], 1e6, t, GRAZE)) mask[i] |= 64;
    });
    smp.forEach(function (t, i) { allA += T.A[t]; if (!mask[i]) { blindA += T.A[t]; blindFaces[faceIx[t]] = 1; } });
    // A pocket's floor: flat, facing along an axis, open straight up, walled round. Its width: between the walls
    // just above it, the narrower way.
    var floors = [];
    (m.planes || []).forEach(function (p) {
      var k = -1; for (var q = 0; q < 3; q++) if (Math.abs(p.n[q]) > 0.999) k = q; if (k < 0) return;
      var c = [0, 0, 0], a = 0, t;
      for (t = p.t[0]; t <= p.t[1]; t++) { c[0] += T.C[t * 3] * T.A[t]; c[1] += T.C[t * 3 + 1] * T.A[t]; c[2] += T.C[t * 3 + 2] * T.A[t]; a += T.A[t]; }
      if (!a) return; c = [c[0] / a, c[1] / a, c[2] / a];
      var sgn = p.n[k] > 0 ? 1 : -1, top = sgn > 0 ? box.hi[k] : box.lo[k], depth = (top - c[k]) * sgn;
      if (depth < 1) return;
      var up = [c[0] + p.n[0] * 0.2, c[1] + p.n[1] * 0.2, c[2] + p.n[2] * 0.2];
      if (G.cast([c[0] + p.n[0] * 1e-3, c[1] + p.n[1] * 1e-3, c[2] + p.n[2] * 1e-3], p.n, 1e6, p.t[0])) return; // covered: an undercut, not a pocket
      var side = function (d) { var h = G.cast(up, d, 1e6, p.t[0]); return h ? h.s : Infinity; };
      var axes = [0, 1, 2].filter(function (i) { return i !== k; }), widths = axes.map(function (i) { var d = [0, 0, 0]; d[i] = 1; var e = [0, 0, 0]; e[i] = -1; return side(d) + side(e); });
      var width = Math.min(widths[0], widths[1]);
      // Open at a side, as the end of a channel milled from its flank is: the cutter comes in there, and only that far.
      axes.forEach(function (i) { [1, -1].forEach(function (s) { var d = [0, 0, 0]; d[i] = s; if (!isFinite(side(d))) depth = Math.min(depth, 2 * (s > 0 ? box.hi[i] - c[i] : c[i] - box.lo[i])); }); });
      if (isFinite(width) && width > 0.1 && depth / width > 4) floors.push({ face: faceIx[p.t[0]], depth: f2(depth), width: f2(width) });
    });
    var vol = 0;
    for (var t2 = 0; t2 < T.nt; t2++) { var ia = idx[t2 * 3] * 3, ib = idx[t2 * 3 + 1] * 3, ic = idx[t2 * 3 + 2] * 3; vol += pos[ia] * (pos[ib + 1] * pos[ic + 2] - pos[ib + 2] * pos[ic + 1]) - pos[ia + 1] * (pos[ib] * pos[ic + 2] - pos[ib + 2] * pos[ic]) + pos[ia + 2] * (pos[ib] * pos[ic + 1] - pos[ib + 1] * pos[ic]); }
    // turn: a lathe part, as CAM plans it. turnMill: nearly one (90% round or more): turned, then its few off-axis
    // features (cross holes, a flat) on the mill; the price takes it so, CAM doesn't.
    var turn = turnOf(pos, idx, G.lo, G.hi), near = turn ? null : turnOf(pos, idx, G.lo, G.hi, 0.9); // cheap: an axis not round across is skipped
    return { v: 1, turn: turn, turnMill: near, open: m.open || 0, edges: Math.round(T.nt * 1.5), bodies: m.bodies || 1, sorted: sorted.map(f2), voids: voids, perFace: perFace, thin: thin,
      t02: allT.length ? f2(allT[Math.floor(allT.length * 0.02)]) : null, t98: allT.length ? f2(allT[Math.floor(allT.length * 0.98)]) : null,
      holes: holes, fillets: fl, rounds: rounds, edge: edge, sharp: sharp, valleys: valleys, dirs: dirs, angled: angled, blind: allA ? blindA / allA : 0, blindFaces: Object.keys(blindFaces).map(Number), floors: floors, vol: Math.abs(vol) / 6, ms: Date.now() - t0 };
  }

  // ---------- judge: the findings for a material (light: the page reruns it on each material change) ----------
  function judge(M, material, travel) {
    var fam = family(material), L = limits(fam), findings = [], cast = [], sorted = M.sorted;
    // 1. Closed solid, one body.
    if (M.open > Math.max(4, M.edges * 0.001)) findings.push(F('closed', 'fail', 'The model isn’t a closed solid', { value: M.open, unit: 'open edges', why: 'Surfaces with gaps don’t say where the metal is, so there’s nothing to machine yet.', fix: 'Export the part as a solid body (sew or knit the surfaces first).' }));
    else findings.push(F('closed', 'pass', 'A closed solid', {}));
    if (M.bodies > 1) findings.push(F('bodies', 'warn', M.bodies + ' bodies in one file', { value: M.bodies, why: 'Each body is a separate part to cut, but the file prices as one.', fix: 'Send each body as its own file, or tell us if they’re one part.' }));
    // 2. Enclosed voids.
    if (M.voids.length) {
      var vv = M.voids.reduce(function (a, s) { return a + s.vol; }, 0), pts = M.voids.map(function (s) { return s.at; });
      findings.push(F('voids', 'fail', (M.voids.length === 1 ? 'A sealed hollow' : M.voids.length + ' sealed hollows') + ' inside the part', { value: f1(vv / 1000), unit: 'cm³', where: { points: pts }, why: 'No tool reaches a cavity closed on every side.', fix: 'Open it to the outside, split the part, or fill it.' }));
      cast.push(F('voids', 'fail', 'Sealed hollows need a vent', { where: { points: pts }, why: 'Shell slurry can’t get in or drain out of a closed cavity.', fix: 'Add a vent or drain hole of at least 3 mm to each.' }));
    }
    // 3. Size.
    travel = travel || [1016, 508, 508];
    if (sorted[0] > travel[0] || sorted[1] > travel[1] || sorted[2] > travel[2]) findings.push(F('envelope', 'fail', 'Bigger than our mills take', { value: sorted.map(f1).join(' × '), limit: travel.join(' × '), unit: 'mm', why: 'The part doesn’t fit the largest machine’s travel.', fix: 'Split it into pieces that bolt or weld together.' }));
    else findings.push(F('envelope', 'pass', 'Fits our mills', { value: sorted.map(f1).join(' × '), unit: 'mm' }));
    // Long for its width (a plate is held flat, so its thickness doesn't count here).
    var aspect = sorted[1] > 0 ? sorted[0] / sorted[1] : 0;
    if (aspect > 8) findings.push(F('aspect', 'warn', 'Long and slender, ' + f1(aspect) + ' to 1', { value: f1(aspect), limit: 8, why: 'A part this long for its width bends under the cutter and is hard to hold.', fix: 'Widen it where you can, or add a rib; we may leave stock to support it.' }));
    // 4. Walls.
    var minWall = Infinity, thinFaces = [], failFaces = [], f7 = [];
    Object.keys(M.perFace).forEach(function (f) { var v = M.perFace[f]; if (v < minWall) minWall = v; if (v < L.wallWarn) thinFaces.push(+f); if (v < L.wallFail) failFaces.push(+f); if (v < 1.5) f7.push(+f); });
    var wallLabel = L.plastic ? 'plastic' : fam === 'ti' ? 'titanium' : fam === 'ss' ? 'stainless' : 'metal';
    var thinAt = function (lim) { var t = (M.thin || []).filter(function (x) { return x[1] < lim; }); return t.length ? { tris: t.map(function (x) { return x[0]; }), points: t.slice(0, 8).map(function (x) { return [x[2], x[3], x[4]]; }) } : { faces: Object.keys(M.perFace).filter(function (f) { return M.perFace[f] < lim; }).map(Number) }; };
    if (thinFaces.length) findings.push(F('thin_wall', failFaces.length ? 'fail' : 'warn', 'Walls down to ' + f2(minWall) + ' mm', { value: f2(minWall), limit: L.wallWarn, unit: 'mm', where: thinAt(L.wallWarn),
      why: 'In ' + wallLabel + ', walls under ' + L.wallWarn + ' mm chatter and bend under the cutter' + (failFaces.length ? ', and under ' + L.wallFail + ' mm they may not survive it.' : '.'), fix: 'Thicken them to ' + L.wallWarn + ' mm or more, or tell us they can be thicker.' }));
    else if (isFinite(minWall)) findings.push(F('thin_wall', 'pass', 'Walls ' + f1(minWall) + ' mm and up', { value: f1(minWall), unit: 'mm' }));
    if (fam === 'al7' && f7.length && !thinFaces.length) findings.push(F('stress_7075', 'warn', 'Thin 7075 may move after cutting', { value: 1.5, unit: 'mm', where: thinAt(1.5), why: '7075 plate holds stress; floors and walls under 1.5 mm can bow 0.1 to 0.5 mm once cut free.', fix: 'Thicken them, or let us stress relieve and finish in two passes.' }));
    // 5. Holes.
    var deep = M.holes.filter(function (h) { return h.len / h.d > 6; }), deepFail = deep.filter(function (h) { return h.len / h.d > 12; });
    if (deep.length) {
      var worst = deep.reduce(function (a, h) { return Math.max(a, h.len / h.d); }, 0);
      findings.push(F('hole_depth', deepFail.length ? 'fail' : 'warn', deep.length + ' deep ' + (deep.length === 1 ? 'hole' : 'holes') + ', up to ' + f1(worst) + '× diameter', { value: f1(worst), limit: 6, unit: '× Ø', where: { holes: deep.map(function (h) { return h.id; }) },
        why: 'Past 6 diameters a drill has to peck and wander; past 12, standard drills don’t reach.', fix: 'Make them shallower or wider, or drill from both sides if they go through.' }));
    } else if (M.holes.length) findings.push(F('hole_depth', 'pass', 'Hole depths a standard drill reaches', {}));
    var shallow = M.holes.filter(function (h) { return h.tap && !h.cbore && h.len < L.engage * h.tap.major - 0.05; });
    if (shallow.length) findings.push(F('thread_engage', 'warn', shallow.length + ' tapped ' + (shallow.length === 1 ? 'hole' : 'holes') + ' too shallow to hold', { value: f1(Math.min.apply(null, shallow.map(function (h) { return h.len / h.tap.major; }))), limit: L.engage, unit: '× thread Ø', where: { holes: shallow.map(function (h) { return h.id; }) },
      why: 'In this material a thread needs about ' + L.engage + '× its diameter of engagement to hold a screw’s full strength (' + shallow.map(function (h) { return h.tap.name; }).filter(function (v, i, a) { return a.indexOf(v) === i; }).join(', ') + ').', fix: 'Deepen them, use a coarser thread, or ask for threaded inserts.' }));
    var thinHoles = M.holes.filter(function (h) { return h.wall != null && h.wall < L.wallWarn; });
    if (thinHoles.length) findings.push(F('hole_wall', 'warn', thinHoles.length + ' ' + (thinHoles.length === 1 ? 'hole has' : 'holes have') + ' thin metal round ' + (thinHoles.length === 1 ? 'it' : 'them'), { value: f2(Math.min.apply(null, thinHoles.map(function (h) { return h.wall; }))), limit: L.wallWarn, unit: 'mm', where: { holes: thinHoles.map(function (h) { return h.id; }) },
      why: 'Too close to an edge or another feature, the wall bulges when the hole is drilled or a screw is torqued.', fix: 'Move them in: at least 1.5× the hole’s diameter from its centre to the edge.' }));
    if (fam === 'ss' && M.holes.some(function (h) { return h.tap; })) findings.push(F('galling', 'info', 'Stainless screws in stainless threads gall', { why: 'Two stainless threads cold weld when tightened dry.', fix: 'Use anti-seize, or a screw of a different material or hardness.' }));
    // 6. Inside corners.
    var cuts = M.fillets.map(function (x) { var s = x.side; return { face: x.face, r: x.r, side: !!s, deep: s ? s.deep : x.len, d: s ? s.d : 2 * x.r }; });
    var tight = cuts.filter(function (x) { return x.deep / x.d > 4; }), impossible = tight.filter(function (x) { return x.deep / x.d > 10; });
    if (tight.length) {
      var wc = tight.reduce(function (a, x) { return x.deep / x.d > a.deep / a.d ? x : a; });
      findings.push(F('corner_radius', impossible.length ? 'fail' : 'warn', 'Inside corners of R' + f2(wc.r) + ' at ' + f1(wc.deep) + ' mm deep', { value: f2(wc.r), limit: wc.side ? undefined : f2(wc.deep / 8), unit: 'mm', where: { faces: tight.map(function (x) { return x.face; }) },
        why: 'A Ø' + f2(wc.d) + ' mm cutter reaching ' + f1(wc.deep) + ' mm is ' + f1(wc.deep / wc.d) + '× its diameter: slow, and past 10× it breaks.',
        fix: wc.side ? 'Leave more room beside them for a wider cutter, or make the pocket shallower: 4× the cutter’s diameter cuts cleanly.' : 'Open these corners to R' + f1(Math.max(wc.deep / 8, wc.r * 1.5)) + ' or more, or make the pocket shallower.' }));
    } else if (M.fillets.length) findings.push(F('corner_radius', 'pass', 'Inside corners a cutter reaches', {}));
    if (M.sharp.length) findings.push(F('sharp_corner', 'warn', M.sharp.length + ' sharp inside ' + (M.sharp.length === 1 ? 'corner' : 'corners'), { value: M.sharp.length, where: { points: M.sharp.map(function (s) { return s.at; }) },
      why: 'A round cutter leaves its radius in an inside corner that runs along it; a sharp one needs EDM.', fix: 'Add a radius of 1 mm or more, or accept the cutter’s radius (we leave about R1.5 unless you say).' }));
    // 7. Reach.
    if (M.blind > 0.003) findings.push(F('reach', M.blind > 0.03 ? 'fail' : 'warn', Math.round(M.blind * 1000) / 10 + '% of the surface no tool reaches', { value: Math.round(M.blind * 1000) / 10, unit: '%', where: { faces: M.blindFaces },
      why: 'Undercuts and faces hidden on every side need a 5 axis mill, a special cutter, or can’t be cut at all.', fix: 'Open them to one side, or split the part.' }));
    else findings.push(F('reach', 'pass', 'Every face reachable from ' + M.dirs.length + ' ' + (M.dirs.length === 1 ? 'side' : 'sides') +
      (M.angled ? ', and ' + M.angled + (M.angled === 1 ? ' hole' : ' holes') + ' at an angle along ' + (M.angled === 1 ? 'its' : 'their') + ' own axis' : ''), {}));
    // 8. Deep narrow floors.
    if (M.floors.length) {
      var wf = M.floors.reduce(function (a, x) { return x.depth / x.width > a.depth / a.width ? x : a; });
      findings.push(F('pocket_depth', wf.depth / wf.width > 10 ? 'fail' : 'warn', 'Narrow pockets ' + f1(wf.depth / wf.width) + '× deeper than wide', { value: f1(wf.depth / wf.width), limit: 4, where: { faces: M.floors.map(function (x) { return x.face; }) },
        why: 'A ' + f1(wf.width) + ' mm wide pocket ' + f1(wf.depth) + ' mm deep needs a long thin cutter that deflects and chatters.', fix: 'Widen it or make it shallower: depth up to 4× the width cuts cleanly.' }));
    }
    // 9. Stock.
    var stockDims = sorted.map(function (v) { return f1(v + 6); }), stockVol = stockDims.reduce(function (a, v) { return a * v; }, 1);
    var stock = { dims: stockDims, removal: stockVol ? Math.round((1 - M.vol / stockVol) * 100) : null };
    var setups = { count: Math.max(1, M.dirs.length), dirs: M.dirs.map(function (k) { return DIR_NAMES[k]; }), angled: M.angled || 0, blind: Math.round(M.blind * 10000) / 100 };
    // ---------- the casting preview ----------
    if (M.t02 != null) {
      if (M.t02 < 2) cast.push(F('cast_wall', M.t02 < 1.2 ? 'fail' : 'warn', 'Walls down to ' + f1(M.t02) + ' mm', { value: f1(M.t02), limit: 2, unit: 'mm', where: thinAt(2), why: 'Metal freezes before it fills walls much under 2 mm.', fix: 'Thicken them to 2 mm or more, or machine them after casting.' }));
      else cast.push(F('cast_wall', 'pass', 'Walls thick enough to fill', {}));
    }
    var vy = M.valleys || M.sharp; // records analysed before valleys were kept
    if (vy.length) cast.push(F('cast_corner', 'warn', vy.length + ' sharp inside ' + (vy.length === 1 ? 'corner' : 'corners'), { where: { points: vy.map(function (s) { return s.at; }) }, why: 'Sharp inside corners crack the shell and the metal as it shrinks.', fix: 'Round them to R1 or more.' }));
    var small = M.holes.filter(function (h) { return h.d < 3; });
    if (small.length) cast.push(F('cast_holes', 'info', small.length + (small.length === 1 ? ' hole' : ' holes') + ' under Ø3 mm drilled after', { where: { holes: small.map(function (h) { return h.id; }) }, why: 'Shell slurry won’t coat holes this small.', fix: 'We cast them solid and drill them.' }));

    var summary = function (list) { var s = { pass: 0, warn: 0, fail: 0 }; list.forEach(function (f) { if (s[f.level] != null) s[f.level]++; }); return s; };
    var order = { fail: 0, warn: 1, info: 2, pass: 3 }, byLevel = function (a, b) { return order[a.level] - order[b.level]; };
    findings.sort(byLevel); cast.sort(byLevel);
    return { v: 1, family: fam, summary: summary(findings), findings: findings, setups: setups, stock: stock, wall: isFinite(minWall) ? f2(minWall) : null, casting: { summary: summary(cast), findings: cast } };
  }
  function run(m) { var M = measure(m), out = judge(M, m.material, m.travel); out.measured = M; out.ms = M.ms; return out; }

  return { run: run, measure: measure, judge: judge, openEdges: openEdges, family: family, tapOf: tapOf, Grid: Grid };
})();
