/* Highland CAD converter, a module worker (and a module the server imports, api/_lib/convert.js): a customer's Rhino
   (.3dm) or ACIS (.sat) file made into a STEP, so the STEP pipeline (the 3D view, the hole finder, design checks, the
   price, CAM) reads it unchanged. The readers (rhino-reader.js, sat-reader.js) turn the file into a neutral B-rep;
   this builds it in full OpenCascade: edges from the 3D curves, wires per loop, faces on their surfaces (ShapeFix
   works out the 2D curves and the wire order), then sewn, closed shells made solids, and written in millimetres.
   Planes and cylinders come out as PLANE and CYLINDRICAL_SURFACE (a B-spline counts as freeform, at the 5-axis rate).
   Full OpenCascade (14 MB over the wire) loads on the first file; rhino3dm (1 MB) only for a .3dm.
   In:  { id, ext: '3dm' | 'sat', buf }
   Out: { id, ok: true, step (Uint8Array, transferred), counts, unit, closed, notes } | { id, ok: false, error } */

import { readSat } from './sat-reader.js';
import { readRhino } from './rhino-reader.js';

const OCCT = '/vendor/opencascade.js-2.0.0-beta.b5ff984.full';
const RHINO = '/vendor/rhino3dm-8.35.0';
let ocP = null, rhP = null;
function occt() {
  if (!ocP) ocP = import(OCCT + '.js').then((m) => m.default({ locateFile: (p) => (p.endsWith('.wasm') ? OCCT + '.wasm' : p), print: () => {} })).catch((e) => { ocP = null; throw e; });
  return ocP;
}
function rhino3dm() {
  if (!rhP) rhP = import(RHINO + '.module.min.js').then((m) => m.default({ locateFile: (p) => (p.endsWith('.wasm') ? RHINO + '.wasm' : p) })).catch((e) => { rhP = null; throw e; });
  return rhP;
}

if (typeof WorkerGlobalScope !== 'undefined' && self instanceof WorkerGlobalScope) {
  self.onmessage = async (ev) => {
    const m = ev.data;
    try {
      const ext = String(m.ext || '').toLowerCase();
      const [oc, rhino] = await Promise.all([occt(), ext === '3dm' ? rhino3dm() : null]);
      const out = await toStep(new Uint8Array(m.buf), ext, { oc, rhino });
      self.postMessage({ id: m.id, ok: true, step: out.step, counts: out.counts, unit: out.unit, closed: out.closed, notes: out.notes }, [out.step.buffer]);
    } catch (e) {
      self.postMessage({ id: m.id, ok: false, error: String((e && e.message) || e) });
    }
  };
}

// OpenCascade's objects live on the wasm heap until deleted: everything made with `new`, and everything handed back
// by value (own), is freed when the work is done, or a long session runs the worker out of memory. Geometry wrapped in
// a Handle is freed by its count instead, so it's made with the plain oc (raw), never deleted by hand.
export function tracked(oc, fn) {
  const made = [];
  const t = new Proxy(oc, {
    get(target, key) {
      const v = target[key];
      if (typeof v !== 'function' || !v.prototype || typeof v.prototype.delete !== 'function') return v;
      return new Proxy(v, { construct(C, args) { const o = new C(...args); made.push(o); return o; } });
    },
  });
  const own = (o) => { if (o && typeof o.delete === 'function') made.push(o); return o; };
  try { return fn(t, own); }
  finally { for (let i = made.length - 1; i >= 0; i--) { try { made[i].delete(); } catch (e) { /* already gone */ } } }
}

const UNITS = [[1, 'mm'], [25.4, 'in'], [10, 'cm'], [1000, 'm'], [304.8, 'ft'], [0.001, 'um']];

/**
 * A .3dm or .sat file's bytes to a STEP: { step: Uint8Array (millimetres), counts: { faces, plane, cyl, cone, sphere,
 * torus, freeform, solids } (read from the STEP as api/_lib/cad.js reads them), unit: the file's own unit ('mm', 'in',
 * 'cm', 'm', 'ft', or null), closed: every body came out a closed solid, notes: [plain-English lines about what was
 * left out or assumed] }. An open model whose every face was built (unjoined surfaces) comes back with closed false.
 * Throws (with .notes): Error('no-geometry') when nothing could be built (an empty, corrupt or binary file, or one
 * holding only meshes); Error('incomplete') when faces had to be left out and what's left isn't closed (a thread or
 * a hex socket this reader can't build: refused rather than sent on as a broken solid); Error('unsupported') for
 * another extension.
 */
export async function toStep(bytes, ext, { oc, rhino } = {}) {
  if (!oc) throw new Error('no-kernel');
  ext = String(ext || '').toLowerCase();
  let desc;
  if (ext === '3dm') {
    if (!rhino) throw new Error('no-rhino3dm');
    desc = readRhino(rhino, bytes);
  } else if (ext === 'sat' || ext === 'smt') desc = readSat(bytes);
  else throw new Error('unsupported');
  const notes = (desc.notes || []).slice();
  const faces = desc.bodies.reduce((n, b) => n + b.faces.length, 0);
  if (!faces) { const e = new Error('no-geometry'); e.notes = notes; throw e; }
  const u = desc.unit > 0 ? desc.unit : 1;
  const known = UNITS.find(([k]) => Math.abs(u / k - 1) < 1e-6);
  const out = tracked(oc, (t, own) => build(t, own, oc, desc, u, notes));
  if (!out) { const e = new Error('no-geometry'); e.notes = notes; throw e; }
  // Faces left out and the model open: a solid with a hole in it would price and check wrongly, so it's refused.
  if (out.dropped && !out.closed) { const e = new Error('incomplete'); e.notes = notes; throw e; }
  return { step: out.bytes, counts: counts(new TextDecoder().decode(out.bytes)), unit: known ? known[1] : null, closed: out.closed, notes };
}

// The surface types as the instant estimate and api/_lib/cad.js count them, from the STEP text.
function counts(text) {
  const n = (re) => (text.match(re) || []).length;
  return { faces: n(/ADVANCED_FACE\s*\(/gi), plane: n(/\bPLANE\s*\(/gi), cyl: n(/CYLINDRICAL_SURFACE\s*\(/gi), cone: n(/CONICAL_SURFACE\s*\(/gi),
    sphere: n(/SPHERICAL_SURFACE\s*\(/gi), torus: n(/TOROIDAL_SURFACE\s*\(/gi), freeform: n(/B_SPLINE_SURFACE/gi), solids: n(/MANIFOLD_SOLID_BREP\s*\(/gi) };
}

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const len = (v) => Math.hypot(v[0], v[1], v[2]);
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (v) => { const l = len(v) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };

// oc: the tracked kernel; raw: the same, untracked, for geometry a Handle will own.
function build(oc, own, raw, desc, u, notes) {
  const PR = () => new oc.Message_ProgressRange_1();
  const S = (p) => [p[0] * u, p[1] * u, p[2] * u];
  const B = new oc.BRep_Builder();
  const said = new Map();
  const note = (m) => said.set(m, (said.get(m) || 0) + 1);

  // The model's size sets the tolerances: vertices this close are one, gaps this wide are sewn.
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const b of desc.bodies) for (const f of b.faces) for (const l of f.loops) for (const e of l) for (const p of [e.start, e.end]) {
    for (let k = 0; k < 3; k++) { if (p[k] * u < lo[k]) lo[k] = p[k] * u; if (p[k] * u > hi[k]) hi[k] = p[k] * u; }
  }
  const size = lo[0] === Infinity ? 100 : Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-3);
  const weld = Math.max(1e-7, size * 1e-7);
  const sewTol = Math.max(desc.tolerance ? desc.tolerance * u * 2 : 0, size * 1e-5, 1e-4);

  const pnt = (p) => new oc.gp_Pnt_3(p[0], p[1], p[2]);
  const dir = (d) => new oc.gp_Dir_4(d[0], d[1], d[2]);
  const ax3 = (o, z, x) => new oc.gp_Ax3_3(pnt(o), dir(z), dir(x));
  const ax2 = (o, z, x) => new oc.gp_Ax2_2(pnt(o), dir(z), dir(x));
  // x square to z, kept as close as it can be to the one given.
  const square = (z, x) => { const y = cross(z, x); return len(y) < 1e-9 ? unit(cross(z, Math.abs(z[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0])) : unit(cross(y, z)); };

  // ---------- vertices, by position ----------
  const cells = new Map();
  const vkey = (p, dx = 0, dy = 0, dz = 0) => (Math.round(p[0] / weld) + dx) + ',' + (Math.round(p[1] / weld) + dy) + ',' + (Math.round(p[2] / weld) + dz);
  function vertex(p) {
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const v = cells.get(vkey(p, dx, dy, dz));
      if (v && len(sub(v.p, p)) <= weld) return v;
    }
    const mv = new oc.BRepBuilderAPI_MakeVertex(pnt(p));
    const v = { p, V: own(mv.Vertex()) };
    cells.set(vkey(p), v);
    return v;
  }

  // ---------- curves and edges ----------
  function bspline(c, scale) {
    const n = c.points.length;
    const P = new oc.TColgp_Array1OfPnt_2(1, n), W = new oc.TColStd_Array1OfReal_2(1, n);
    c.points.forEach((p, i) => { P.SetValue(i + 1, pnt(scale ? S(p) : p)); W.SetValue(i + 1, p[3]); });
    const { K, M } = flat(oc, c.knots);
    return new raw.Geom_BSplineCurve_2(P, W, K, M, c.degree, false, true);
  }
  // The curve as a Handle (h) and the object itself (g, for what only a B-spline can do).
  function geomCurve(c) {
    let g = null;
    if (c.type === 'circle') {
      const z = unit(c.axis);
      g = new raw.Geom_Circle_2(ax2(S(c.center), z, square(z, c.xdir)), c.radius * u);
    } else if (c.type === 'ellipse') {
      const z = unit(c.axis);
      let x = square(z, c.xdir), R = c.major * u, r = c.minor * u;
      if (r > R) { x = unit(cross(z, x)); [R, r] = [r, R]; }
      g = new raw.Geom_Ellipse_2(ax2(S(c.center), z, x), R, r);
    } else if (c.type === 'nurbs') g = bspline(c, true);
    return g ? { h: new oc.Handle_Geom_Curve_2(g), g } : null;
  }
  // The parameter on h nearest p, and how far p is from the curve.
  function param(h, p) {
    const pr = new oc.GeomAPI_ProjectPointOnCurve_2(pnt(p), h);
    if (!pr.NbPoints()) return null;
    return { t: pr.LowerDistanceParameter(), d: pr.LowerDistance() };
  }
  // One OpenCascade edge from a neutral one (its curve already runs start to end), or null.
  function makeEdge(e) {
    const p0 = S(e.start), p1 = S(e.end);
    const v0 = vertex(p0), v1 = vertex(p1), closed = v0 === v1;
    const c = e.curve;
    const line = () => {
      if (closed) return null;
      const mk = new oc.BRepBuilderAPI_MakeEdge_2(v0.V, v1.V);
      return mk.IsDone() ? own(mk.Edge()) : null;
    };
    if (!c || c.type === 'line') return line();
    let gc;
    try { gc = geomCurve(c); } catch (err) { gc = null; }
    if (!gc) { note('An edge curve couldn\'t be made; a straight line stands in.'); return line(); }
    const { h, g: G } = gc;
    let t0, t1;
    if (c.type === 'circle' || c.type === 'ellipse') {
      const a = param(h, p0);
      t0 = a ? a.t : 0;
      if (closed) t1 = t0 + 2 * Math.PI;
      else { const b = param(h, p1); t1 = b ? b.t : t0; while (t1 <= t0 + 1e-12) t1 += 2 * Math.PI; }
    } else {
      const f = G.FirstParameter(), l = G.LastParameter();
      if (closed && len(sub(S(c.points[0]), S(c.points[c.points.length - 1]))) < sewTol) { t0 = f; t1 = l; }
      else {
        const a = param(h, p0), b = param(h, p1);
        if (!a || !b) { note('An edge curve didn\'t reach its ends; a straight line stands in.'); return line(); }
        if (a.d > sewTol * 10 || b.d > sewTol * 10) { note('An edge curve didn\'t reach its ends; a straight line stands in.'); return line(); }
        t0 = a.t; t1 = b.t;
        if (t1 <= t0) {
          // A closed curve the edge runs across the seam of: make it periodic and go round.
          if (c.type === 'nurbs' && G.IsClosed()) {
            try { G.SetPeriodic(); const a2 = param(h, p0), b2 = param(h, p1); t0 = a2.t; t1 = b2.t; while (t1 <= t0) t1 += G.Period(); }
            catch (err) { /* can't be made periodic */ }
          }
          if (t1 <= t0) { note('An edge curve ran the wrong way; a straight line stands in.'); return line(); }
        }
      }
    }
    const mk = new oc.BRepBuilderAPI_MakeEdge_29(h, v0.V, v1.V, t0, t1);
    if (mk.IsDone()) return own(mk.Edge());
    note('An edge couldn\'t be made on its curve; a straight line stands in.');
    return line();
  }

  // ---------- surfaces ----------
  function geomSurface(s) {
    let g = null;
    if (s.type === 'plane') g = new raw.Geom_Plane_1(ax3(S(s.origin), unit(s.normal), square(unit(s.normal), s.xdir)));
    else if (s.type === 'cylinder') g = new raw.Geom_CylindricalSurface_1(ax3(S(s.origin), unit(s.axis), square(unit(s.axis), s.xdir)), s.radius * u);
    else if (s.type === 'cone') g = new raw.Geom_ConicalSurface_1(ax3(S(s.origin), unit(s.axis), square(unit(s.axis), s.xdir)), s.halfAngle, s.radius * u);
    else if (s.type === 'sphere') g = new raw.Geom_SphericalSurface_1(ax3(S(s.center), unit(s.axis), square(unit(s.axis), s.xdir)), s.radius * u);
    else if (s.type === 'torus') g = new raw.Geom_ToroidalSurface_1(ax3(S(s.center), unit(s.axis), square(unit(s.axis), s.xdir)), s.major * u, s.minor * u);
    else if (s.type === 'nurbs') {
      const P = new oc.TColgp_Array2OfPnt_2(1, s.countU, 1, s.countV), W = new oc.TColStd_Array2OfReal_2(1, s.countU, 1, s.countV);
      for (let i = 0; i < s.countU; i++) for (let j = 0; j < s.countV; j++) { const p = s.points[i * s.countV + j]; P.SetValue(i + 1, j + 1, pnt(S(p))); W.SetValue(i + 1, j + 1, p[3]); }
      const ku = flat(oc, s.knotsU), kv = flat(oc, s.knotsV);
      g = new raw.Geom_BSplineSurface_2(P, W, ku.K, kv.K, ku.M, kv.M, s.degreeU, s.degreeV, false, false);
    }
    return g ? new oc.Handle_Geom_Surface_2(g) : null;
  }
  // How far the face's corners are from its surface (a spline face read from an approximation could be the wrong one).
  function offSurface(hs, face) {
    let worst = 0;
    for (const l of face.loops) for (const e of l) {
      const pr = new oc.GeomAPI_ProjectPointOnSurf_2(pnt(S(e.start)), hs, oc.Extrema_ExtAlgo.Extrema_ExtAlgo_Grad);
      if (pr.NbPoints()) worst = Math.max(worst, pr.LowerDistance()); else worst = Infinity;
    }
    return worst;
  }

  // ---------- faces ----------
  const edges = new Map(); // id -> { E, rev } from the edge's first use
  const groups = []; // each body's faces, sewn on their own (another body's faces never belong to it)
  let tried = 0, made = 0;
  for (const body of desc.bodies) {
    const built = [];
    for (const face of body.faces) {
      tried++;
      try { const f = makeFace(face); if (f) built.push(f); } catch (err) { note('A face couldn\'t be built and was left out.'); }
    }
    made += built.length;
    if (built.length) groups.push(built);
  }
  // A face from its surface's own parameter bounds, turned to face out.
  function bounded(hs, u0, u1, v0, v1, sense) {
    const mk = new oc.BRepBuilderAPI_MakeFace_14(hs, u0, u1, v0, v1, 1e-6);
    if (!mk.IsDone()) return null;
    const F = own(mk.Face());
    return sense ? F : own(F.Reversed());
  }
  // The point of a cone (a drill point, a countersink to its tip) or a cap of a ball, bounded by one whole circle on
  // its axis: built from the surface's bounds (with the tip or pole OpenCascade wants), since ShapeFix can't add one
  // in this build. Sewing joins its new circle to the neighbour's. Null when the face isn't one of these.
  function capFace(face) {
    const s = face.surface;
    if (face.loops.length !== 1 || face.loops[0].length !== 1) return null;
    const e = face.loops[0][0], c = e.curve;
    if (!c || c.type !== 'circle' || len(sub(e.start, e.end)) > 1e-9 * Math.max(1, size)) return null;
    const C = S(c.center), n = unit(c.axis), R = c.radius * u;
    if (s.type === 'cone') {
      const a = unit(s.axis), o = S(s.origin);
      const along = Math.abs(Math.abs(n[0] * a[0] + n[1] * a[1] + n[2] * a[2]) - 1) < 1e-6;
      const d = sub(C, o), h = d[0] * a[0] + d[1] * a[1] + d[2] * a[2], off = len(sub(d, [a[0] * h, a[1] * h, a[2] * h]));
      if (!along || off > 1e-6 * Math.max(1, size)) return null;
      // OpenCascade's cone: v runs along the slant; the circle is at v = h / cos, the tip where the radius is 0.
      const vc = h / Math.cos(s.halfAngle), vt = -s.radius * u / Math.sin(s.halfAngle);
      const hs = geomSurface(s);
      return bounded(hs, 0, 2 * Math.PI, Math.min(vc, vt), Math.max(vc, vt), face.sense);
    }
    if (s.type === 'sphere') {
      const O = S(s.center), r = s.radius * u, d = sub(C, O);
      const off = len(cross(d, n));
      if (off > 1e-6 * Math.max(1, size)) return null;
      // The cap lies to the left of its circle seen from outside: on the circle's axis side when the face looks out.
      const m = face.sense ? n : [-n[0], -n[1], -n[2]];
      const lat = Math.asin(Math.max(-1, Math.min(1, (d[0] * m[0] + d[1] * m[1] + d[2] * m[2]) / r)));
      const hs = geomSurface({ type: 'sphere', center: s.center, axis: m, xdir: Math.abs(m[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0], radius: s.radius });
      return bounded(hs, 0, 2 * Math.PI, lat, Math.PI / 2, face.sense);
    }
    return null;
  }
  function makeFace(face) {
    if (!face.surface) return null;
    const hs = geomSurface(face.surface);
    if (!hs) { note('A face\'s surface couldn\'t be made; it was left out.'); return null; }
    if (face.surface.type === 'nurbs' && face.loops.length && offSurface(hs, face) > Math.max(sewTol * 20, size * 1e-3)) {
      note('A spline face didn\'t meet its own edges and was left out.');
      return null;
    }
    if (!face.loops.length) {
      // A whole closed surface: a ball, a ring.
      const t = face.surface.type;
      if (t === 'sphere') return bounded(hs, 0, 2 * Math.PI, -Math.PI / 2, Math.PI / 2, face.sense);
      if (t === 'torus') return bounded(hs, 0, 2 * Math.PI, 0, 2 * Math.PI, face.sense);
      return null;
    }
    const cap = capFace(face);
    if (cap) return cap;
    const F = new oc.TopoDS_Face();
    B.MakeFace_2(F, hs, Math.max(1e-7, weld));
    let any = false;
    for (const loop of face.loops) {
      const W = new oc.TopoDS_Wire();
      B.MakeWire(W);
      let n = 0;
      for (const e of loop) {
        let rec = e.id != null ? edges.get(e.id) : null;
        if (!rec) {
          const E = makeEdge(e);
          if (!E) continue;
          rec = { E, rev: !!e.rev };
          if (e.id != null) edges.set(e.id, rec);
        }
        const use = rec.rev === !!e.rev ? rec.E : own(rec.E.Reversed());
        B.Add(W, use);
        n++;
      }
      if (!n) continue;
      // Loops run round the face's outward normal; the face is built on its surface's normal, then turned if they differ.
      B.Add(F, face.sense ? W : own(W.Reversed()));
      any = true;
    }
    if (!any) return null;
    const fix = new oc.ShapeFix_Face_2(F);
    fix.SetPrecision(Math.max(1e-7, weld));
    fix.SetMaxTolerance(sewTol * 10);
    fix.Perform();
    const out = own(fix.Face());
    if (out.IsNull()) return null;
    return face.sense ? out : own(out.Reversed());
  }
  if (tried && made < tried) notes.push((tried - made) + ' of ' + tried + ' faces couldn\'t be built and were left out.');
  if (!made) { for (const [m, n] of said) notes.push(n > 1 ? m + ' (' + n + ' times)' : m); return null; }

  // ---------- sewn, then solids ----------
  const C = new oc.TopoDS_Compound();
  B.MakeCompound(C);
  let solids = 0, open = 0, loose = 0;
  for (const built of groups) {
    const sew = new oc.BRepBuilderAPI_Sewing(sewTol, true, true, true, false);
    built.forEach((f) => sew.Add(f));
    sew.Perform(PR());
    const sewn = own(sew.SewedShape());
    const ex = new oc.TopExp_Explorer_2(sewn, oc.TopAbs_ShapeEnum.TopAbs_SHELL, oc.TopAbs_ShapeEnum.TopAbs_SHAPE);
    for (; ex.More(); ex.Next()) {
      const sh = own(oc.TopoDS.Shell_1(own(ex.Current())));
      if (oc.BRep_Tool.IsClosed_1(sh)) {
        // A closed shell is a solid, turned so its volume is positive (material inside).
        const fs = new oc.ShapeFix_Solid_1();
        B.Add(C, own(fs.SolidFromShell(sh))); solids++;
      } else { B.Add(C, sh); open++; }
    }
    // Faces sewing left on their own.
    const fx = new oc.TopExp_Explorer_2(sewn, oc.TopAbs_ShapeEnum.TopAbs_FACE, oc.TopAbs_ShapeEnum.TopAbs_SHELL);
    for (; fx.More(); fx.Next()) { B.Add(C, own(fx.Current())); loose++; }
  }
  if (open || loose) notes.push('The model isn\'t closed: ' + (open ? open + ' open shell' + (open > 1 ? 's' : '') : '') + (open && loose ? ' and ' : '') + (loose ? loose + ' loose face' + (loose > 1 ? 's' : '') : '') + '; its volume can\'t be trusted.');
  for (const [m, n] of said) notes.push(n > 1 ? m + ' (' + n + ' times)' : m);

  oc.Interface_Static.SetCVal('write.step.unit', 'MM');
  const w = new oc.STEPControl_Writer_1();
  w.Transfer(C, oc.STEPControl_StepModelType.STEPControl_AsIs, true, PR());
  if (w.Write('/convert.step').value !== oc.IFSelect_ReturnStatus.IFSelect_RetDone.value) throw new Error('write-failed');
  const bytes = oc.FS.readFile('/convert.step');
  oc.FS.unlink('/convert.step');
  return solids + open + loose ? { bytes, closed: !open && !loose, dropped: (desc.dropped || 0) + tried - made } : null;
}


// A full knot vector as OpenCascade's distinct knots and multiplicities, the ends clamped to degree + 1 as it wants.
function flat(oc, full) {
  const K = [], M = [];
  for (const t of full) {
    if (K.length && Math.abs(t - K[K.length - 1]) <= 1e-12 * Math.max(1, Math.abs(t))) M[M.length - 1]++;
    else { K.push(t); M.push(1); }
  }
  const k = new oc.TColStd_Array1OfReal_2(1, K.length), m = new oc.TColStd_Array1OfInteger_2(1, M.length);
  K.forEach((v, i) => k.SetValue(i + 1, v));
  M.forEach((v, i) => m.SetValue(i + 1, v));
  return { K: k, M: m };
}
