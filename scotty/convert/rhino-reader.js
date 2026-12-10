/* Highland Rhino reader: a customer's .3dm read with rhino3dm (McNeel's openNURBS, vendor/rhino3dm-8.35.0) into the
   neutral B-rep described at the top of sat-reader.js, which cad-convert.js builds into a STEP.
   - Polysurfaces (Breps), extrusions (as their Brep), single surfaces, and block instances (their objects, moved by
     the instance's transform, nested blocks too). Meshes and SubD have no exact surfaces and are left out, said so.
   - Each face's surface comes out analytic when it is one: rhino3dm has no surface fitting of its own (and isPlanar
     says yes to a cylinder), so the surface is sampled and a plane, cylinder, cone or sphere is fitted and checked at
     every sample. Anything else stays NURBS. That matters: the STEP's B-spline faces count as freeform, at the 5-axis
     rate, so a plain plate must come out PLANE and CYLINDRICAL_SURFACE.
   - Edges are lines, circular arcs or NURBS, the same check deciding; each edge is shared by its two faces (id).
   A closed polysurface is its own body; open ones share one, so cad-convert.js can sew unjoined surfaces together. */

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const mul = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const len = (v) => Math.hypot(v[0], v[1], v[2]);
const unit = (v) => { const l = len(v) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
const perp = (n) => unit(cross(n, Math.abs(n[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));

// Millimetres per model unit, by rhino3dm's UnitSystem name.
const MM = { Millimeters: 1, Centimeters: 10, Decimeters: 100, Meters: 1000, Kilometers: 1e6, Microns: 0.001, Nanometers: 1e-6,
  Inches: 25.4, Feet: 304.8, Yards: 914.4, Mils: 0.0254, Microinches: 0.0000254 };

/** Reads a .3dm's bytes with an initialised rhino3dm into the neutral description. */
export function readRhino(rhino, bytes) {
  const notes = [], said = new Map();
  const note = (m) => said.set(m, (said.get(m) || 0) + 1);
  const trash = []; // rhino3dm objects to free when done
  const keep = (o) => { if (o && typeof o.delete === 'function') trash.push(o); return o; };
  const doc = rhino.File3dm.fromByteArray(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes));
  if (!doc) return { unit: 1, bodies: [], notes: ['Not a Rhino file rhino3dm can read.'] };
  try {
    const st = keep(doc.settings());
    const us = st.modelUnitSystem;
    const name = Object.keys(rhino.UnitSystem).find((k) => rhino.UnitSystem[k] && us && rhino.UnitSystem[k].value === us.value);
    let unitMm = MM[name];
    if (!unitMm) { unitMm = 1; notes.push(name === 'None' || !name ? 'The file has no unit; it was read as millimetres.' : 'The file\'s unit (' + name + ') isn\'t known here; it was read as millimetres.'); }
    const tolerance = st.modelAbsoluteTolerance > 0 ? st.modelAbsoluteTolerance : 0.001;
    const T = rhino.ObjectType;
    const is = (g, t) => g && g.objectType && T[t] && g.objectType.value === T[t].value;
    const bodies = [], loose = { faces: [] };
    let brepNo = 0, dropped = 0;
    const objects = keep(doc.objects()), defs = keep(doc.instanceDefinitions());

    // One geometry object, moved by xf (a block's transform) when there is one.
    function take(g, xf, depth) {
      if (!g) return;
      if (is(g, 'InstanceReference')) {
        if (depth > 8) { note('Blocks nested more than 8 deep were left out.'); return; }
        const def = keep(defs.findId(g.parentIdefId));
        if (!def) { note('A block instance whose definition is missing was left out.'); return; }
        const m = keep(g.xform);
        const both = xf ? keep(rhino.Transform.multiply ? rhino.Transform.multiply(xf, m) : m) : m;
        const ids = def.getObjectIds();
        for (const id of ids) { const o = keep(objects.findId(id)); if (o) take(keep(o.geometry()), both, depth + 1); }
        return;
      }
      let brep = null;
      if (is(g, 'Brep')) brep = keep(g.duplicate());
      else if (is(g, 'Extrusion')) brep = keep(g.toBrep(true));
      else if (is(g, 'Surface')) brep = keep(rhino.Brep.createFromSurface(g));
      else if (is(g, 'Mesh')) { note('A mesh has no exact surfaces and was left out (send the solid it came from).'); return; }
      else if (is(g, 'SubD')) { note('A SubD object was left out (convert it to a NURBS polysurface in Rhino).'); return; }
      else return; // curves, points, text: not part of a solid
      if (!brep) { note('An object couldn\'t be turned into surfaces and was left out.'); return; }
      if (xf) brep.transform(xf);
      const faces = readBrep(rhino, brep, 'b' + brepNo++ + ':', keep, note);
      dropped += keep(brep.faces()).count - faces.length;
      if (!faces.length) return;
      if (brep.isSolid) bodies.push({ faces }); else loose.faces.push(...faces);
    }
    for (let i = 0; i < objects.count; i++) {
      const o = keep(objects.get(i));
      const a = keep(o.attributes());
      if (a && a.isInstanceDefinitionObject) continue; // drawn only through its block's instances
      take(keep(o.geometry()), null, 0);
    }
    if (loose.faces.length) bodies.push(loose);
    for (const [m, n] of said) notes.push(n > 1 ? m + ' (' + n + ' times)' : m);
    return { unit: unitMm, tolerance, bodies, notes, dropped };
  } finally {
    for (let i = trash.length - 1; i >= 0; i--) { try { trash[i].delete(); } catch (e) { /* gone */ } }
    try { doc.delete(); } catch (e) { /* gone */ }
  }
}

function readBrep(rhino, brep, prefix, keep, note) {
  const out = [];
  const faces = keep(brep.faces()), edges = keep(brep.edges());
  const edgeCache = new Map();
  const size = (() => { const bb = keep(brep.getBoundingBox(true)); const a = bb.min, b = bb.max; return Math.max(len(sub(b, a)), 1e-9); })();
  const edge = (i) => {
    if (!edgeCache.has(i)) { let e = null; try { e = readEdge(keep(edges.get(i)), keep, size); } catch (err) { e = null; } edgeCache.set(i, e); }
    return edgeCache.get(i);
  };
  for (let i = 0; i < faces.count; i++) {
    try {
      const f = keep(faces.get(i));
      const s = keep(f.underlyingSurface());
      const fit = surfaceOf(s, keep, size);
      if (!fit) { note('A face\'s surface couldn\'t be read and was left out.'); continue; }
      const loops = [];
      const ll = keep(f.loops);
      for (let l = 0; l < ll.count; l++) {
        const lp = keep(ll.get(l)), trims = keep(lp.trims), loop = [];
        for (let t = 0; t < trims.count; t++) {
          const tr = keep(trims.get(t));
          if (tr.edgeIndex < 0) continue; // a singular trim (a pole): no edge
          const e = edge(tr.edgeIndex);
          if (!e) { note('An edge couldn\'t be read; a straight line stands in.'); continue; }
          const rev = !!tr.isReversed;
          loop.push({ curve: rev ? reverse(e.curve) : e.curve, start: rev ? e.end : e.start, end: rev ? e.start : e.end, id: prefix + tr.edgeIndex, rev });
        }
        if (loop.length) loops.push(loop);
      }
      // Rhino's face normal is its surface's dS/du x dS/dv, turned when the face is reversed.
      out.push({ surface: fit.surface, sense: fit.same !== !!f.orientationIsReversed, loops });
    } catch (err) { note('A face couldn\'t be read and was left out.'); }
  }
  return out;
}

// ---------- surfaces ----------

// The surface sampled on a grid; then the first analytic fit that every sample agrees with, or its NURBS form.
// same: the neutral surface's normal agrees with Rhino's (dS/du x dS/dv).
function surfaceOf(s, keep, size) {
  const N = 6, du = s.domain(0), dv = s.domain(1);
  const P = [], Nn = [];
  for (let i = 0; i <= N; i++) for (let j = 0; j <= N; j++) {
    const u = du[0] + (du[1] - du[0]) * i / N, v = dv[0] + (dv[1] - dv[0]) * j / N;
    P.push(s.pointAt(u, v)); Nn.push(unit(s.normalAt(u, v)));
  }
  const tol = Math.max(size * 1e-8, 1e-10);
  const fits = [plane, cylinder, sphere, cone];
  for (const fit of fits) {
    const r = fit(P, Nn, tol, s, du, dv);
    if (r) return r;
  }
  const ns = keep(s.toNurbsSurface());
  if (!ns) return null;
  const pts = keep(ns.points()), cu = pts.countU, cv = pts.countV;
  const points = [];
  for (let i = 0; i < cu; i++) for (let j = 0; j < cv; j++) {
    const p = pts.get(i, j), w = p.length > 3 && p[3] ? p[3] : 1;
    points.push([p[0] / w, p[1] / w, p[2] / w, w]); // rhino3dm hands back homogeneous points
  }
  const ku = keep(ns.knotsU()).toList(), kv = keep(ns.knotsV()).toList();
  return { surface: { type: 'nurbs', degreeU: ns.orderU - 1, degreeV: ns.orderV - 1, countU: cu, countV: cv, points, knotsU: full(ku), knotsV: full(kv) }, same: true };
}
// Rhino leaves off the first and last knot of the full vector (as ACIS does): put them back.
const full = (k) => [k[0] - (k[0] === k[1] ? 0 : k[1] - k[0]), ...k, k[k.length - 1] + (k[k.length - 1] === k[k.length - 2] ? 0 : k[k.length - 1] - k[k.length - 2])];

function plane(P, N, tol) {
  const n = N[0];
  if (!N.every((m) => dot(m, n) > 1 - 1e-10)) return null;
  if (!P.every((p) => Math.abs(dot(sub(p, P[0]), n)) < tol)) return null;
  let x = null;
  for (const p of P) { const d = sub(p, P[0]); if (len(d) > tol * 10) { x = unit(sub(d, mul(n, dot(d, n)))); break; } }
  return { surface: { type: 'plane', origin: P[0], normal: n, xdir: x || perp(n) }, same: true };
}

// A circle through the points seen down axis a (least squares): centre (on the plane through o) and radius.
function circleFit(P, a) {
  const x = perp(a), y = cross(a, x), o = P[0];
  let sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, sxz = 0, syz = 0, sz = 0;
  for (const p of P) { const d = sub(p, o), X = dot(d, x), Y = dot(d, y), Z = X * X + Y * Y; sx += X; sy += Y; sxx += X * X; syy += Y * Y; sxy += X * Y; sxz += X * Z; syz += Y * Z; sz += Z; }
  const n = P.length, A = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]], b = [-sxz, -syz, -sz];
  const S = solve3(A, b);
  if (!S) return null;
  const cx = -S[0] / 2, cy = -S[1] / 2, r = Math.sqrt(Math.max(0, cx * cx + cy * cy - S[2]));
  return { c: add(o, add(mul(x, cx), mul(y, cy))), r };
}
function solve3(A, b) {
  const det = (m) => m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
  const D = det(A);
  if (Math.abs(D) < 1e-300) return null;
  return [0, 1, 2].map((k) => det(A.map((row, i) => row.map((v, j) => (j === k ? b[i] : v)))) / D);
}
// The direction most square to every normal (the axis of a cylinder): the widest cross product of two normals.
function axisOf(N) {
  let best = 0, a = null;
  for (let i = 0; i < N.length; i += 3) for (let j = i + 1; j < N.length; j += 2) { const c = cross(N[i], N[j]), l = len(c); if (l > best) { best = l; a = c; } }
  return best > 1e-3 ? unit(a) : null;
}

function cylinder(P, N, tol) {
  const a = axisOf(N);
  if (!a || !N.every((n) => Math.abs(dot(n, a)) < 1e-9)) return null;
  const f = circleFit(P, a);
  if (!f || !(f.r > tol)) return null;
  const radial = (p) => { const d = sub(p, f.c); return sub(d, mul(a, dot(d, a))); };
  if (!P.every((p) => Math.abs(len(radial(p)) - f.r) < tol)) return null;
  const out = dot(N[0], radial(P[0])) > 0;
  if (!P.every((p, i) => (dot(N[i], radial(p)) > 0) === out)) return null;
  return { surface: { type: 'cylinder', origin: f.c, axis: a, xdir: unit(radial(P[0])), radius: f.r }, same: out };
}

function sphere(P, N, tol) {
  // Every normal line passes through the centre: c = p - r n, the same c for all.
  const r = (() => { const d = sub(P[0], P[P.length - 1]), m = sub(N[0], N[N.length - 1]); const mm = dot(m, m); return mm > 1e-12 ? dot(d, m) / mm : null; })();
  if (r === null || !(Math.abs(r) > tol)) return null;
  const c = sub(P[0], mul(N[0], r));
  if (!P.every((p, i) => len(sub(sub(p, mul(N[i], r)), c)) < tol * 10)) return null;
  const R = Math.abs(r), axis = [0, 0, 1];
  if (!P.every((p) => Math.abs(len(sub(p, c)) - R) < tol)) return null;
  return { surface: { type: 'sphere', center: c, axis, xdir: [1, 0, 0], radius: R }, same: r > 0 };
}

function cone(P, N, tol) {
  // The normals' tips lie on a circle on the unit sphere: its plane's normal is the axis, and n.a the same for all.
  const a0 = axisOf(N.map((n, i) => sub(n, N[(i + 1) % N.length])));
  if (!a0) return null;
  const k = dot(N[0], a0);
  if (Math.abs(k) < 1e-6 || Math.abs(k) > 1 - 1e-6 || !N.every((n) => Math.abs(dot(n, a0) - k) < 1e-9)) return null;
  // The axis passes through the point every normal line meets in the plane square to it.
  const x = perp(a0), y = cross(a0, x);
  let sxx = 0, sxy = 0, syy = 0, bx = 0, by = 0;
  P.forEach((p, i) => {
    const d = [dot(N[i], x), dot(N[i], y)], l = Math.hypot(d[0], d[1]); if (l < 1e-12) return;
    const nx = -d[1] / l, ny = d[0] / l, px = dot(p, x), py = dot(p, y), c = nx * px + ny * py;
    sxx += nx * nx; sxy += nx * ny; syy += ny * ny; bx += nx * c; by += ny * c;
  });
  const D = sxx * syy - sxy * sxy;
  if (Math.abs(D) < 1e-12) return null;
  const cx = (bx * syy - by * sxy) / D, cy = (sxx * by - sxy * bx) / D;
  const onAxis = add(mul(x, cx), mul(y, cy));
  // The axis's direction: the one the cone widens along, so the half-angle is positive.
  const radial = (p) => { const d = sub(p, onAxis); return sub(d, mul(a0, dot(d, a0))); };
  const h = (p) => dot(sub(p, onAxis), a0);
  // r = r0 + h tan: from two samples at different heights.
  let i1 = 0, i2 = 0;
  P.forEach((p, i) => { if (h(p) < h(P[i1])) i1 = i; if (h(p) > h(P[i2])) i2 = i; });
  if (h(P[i2]) - h(P[i1]) < tol * 10) return null;
  const t = (len(radial(P[i2])) - len(radial(P[i1]))) / (h(P[i2]) - h(P[i1]));
  const a = t >= 0 ? a0 : mul(a0, -1);
  const origin = add(onAxis, mul(a, dot(sub(P[i1], onAxis), a)));
  const r0 = len(radial(P[i1])), half = Math.atan(Math.abs(t));
  if (!P.every((p) => { const hh = dot(sub(p, origin), a); return Math.abs(len(sub(sub(p, origin), mul(a, hh))) - (r0 + hh * Math.tan(half))) < tol * 10; })) return null;
  if (!(r0 > tol)) return null;
  const rd = sub(sub(P[i1], origin), mul(a, dot(sub(P[i1], origin), a)));
  const out = dot(N[i1], rd) > 0;
  return { surface: { type: 'cone', origin, axis: a, xdir: unit(rd), radius: r0, halfAngle: half }, same: out };
}

// ---------- edges ----------

function readEdge(e, keep, size) {
  const start = e.pointAtStart, end = e.pointAtEnd, tol = Math.max(size * 1e-8, 1e-10);
  if (e.isLinear()) return { curve: { type: 'line' }, start, end };
  const d = e.domain;
  const at = (k) => e.pointAt(d[0] + (d[1] - d[0]) * k);
  // A circle or arc: the circle through three of its points, checked at more.
  const c = circle3(at(0), at(1 / 3), at(2 / 3));
  if (c && [0.1, 0.25, 0.5, 0.75, 0.9].every((k) => Math.abs(len(sub(at(k), c.center)) - c.radius) < tol && Math.abs(dot(sub(at(k), c.center), c.axis)) < tol)) {
    return { curve: { type: 'circle', center: c.center, axis: c.axis, xdir: unit(sub(start, c.center)), radius: c.radius }, start, end };
  }
  const nc = keep(e.toNurbsCurve());
  if (!nc) return null;
  const pl = keep(nc.points()), points = [];
  for (let i = 0; i < pl.count; i++) { const p = pl.get(i), w = p.length > 3 && p[3] ? p[3] : 1; points.push([p[0] / w, p[1] / w, p[2] / w, w]); }
  return { curve: { type: 'nurbs', degree: nc.order - 1, points, knots: full(keep(nc.knots()).toList()) }, start, end };
}
// The circle through a, b, c, its axis set so a -> b -> c runs counter-clockwise round it.
function circle3(a, b, c) {
  const ab = sub(b, a), ac = sub(c, a), n = cross(ab, ac), nn = dot(n, n);
  if (nn < 1e-24) return null;
  const center = add(a, mul(add(mul(cross(n, ab), dot(ac, ac)), mul(cross(ac, n), dot(ab, ab))), 1 / (2 * nn)));
  return { center, axis: unit(n), radius: len(sub(a, center)) };
}

function reverse(c) {
  if (!c || c.type === 'line') return c;
  if (c.type === 'circle') return { ...c, axis: mul(c.axis, -1) };
  if (c.type === 'nurbs') {
    const a = c.knots[0], b = c.knots[c.knots.length - 1];
    return { ...c, points: c.points.slice().reverse(), knots: c.knots.map((t) => a + b - t).reverse() };
  }
  return c;
}
