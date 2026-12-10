/* Highland ACIS reader: a customer's .sat (or Fusion/Inventor .smt, the same text) read into a neutral B-rep that
   cad-convert.js builds into a STEP, so the STEP pipeline (view, holes, design checks, price) works on it unchanged.
   Pure, no dependencies; runs in a worker and in Node.

   What it reads: ACIS text from 1.x (headers like "106 0 1 0", no unit line) through 7.0 ("700", what Inventor,
   AutoCAD, Revit and SpaceClaim write) to Spatial's own 2x.0 ("2800") and Autodesk's native ASM ("22400", Fusion).
   - Topology: body, lump, shell, face, loop, coedge, edge, vertex, point, and the body's transform.
   - Surfaces: plane, cone (ACIS has no cylinder: a cone with no angle is one), sphere, torus, and spline-surface:
     the exact NURBS (exactsur) or, for a procedural spline (a fillet blend, an offset, a sweep, a revolve), the
     approximation the file carries with it.
   - Curves: straight, ellipse (circles are ellipses with ratio 1), intcurve (exact NURBS or the stored approximation).
   Anything else is listed in notes and the rest goes on: one bad face never stops the file. Binary ACIS (.sab) isn't
   read. Unit: the third header line's first number is millimetres per model unit (1 mm, 25.4 in, 10 cm, 1000 m).

   The neutral description (rhino-reader.js gives the same):
   { unit: millimetres per model unit,
     bodies: [ { faces: [ {
       surface: { type: 'plane', origin, normal, xdir }
              | { type: 'cylinder', origin, axis, xdir, radius }
              | { type: 'cone', origin, axis, xdir, radius, halfAngle }      radius at origin, growing along axis when halfAngle > 0
              | { type: 'sphere', center, axis, xdir, radius }
              | { type: 'torus', center, axis, xdir, major, minor }
              | { type: 'nurbs', degreeU, degreeV, countU, countV, points: [[x, y, z, w], ...], knotsU, knotsV }
                  points u-major (point i, j at i * countV + j); knots full (count + degree + 1 of them)
              | null,                                                        not read (the face is dropped; see notes)
       sense: true when the face's outward normal is the surface's own: a plane's normal, away from a cylinder's or
              cone's axis, a sphere's centre, a torus's core circle, a NURBS surface's dS/du x dS/dv,
       loops: [ [ { curve: { type: 'line' }
                         | { type: 'circle', center, axis, xdir, radius }          counter-clockwise round axis
                         | { type: 'ellipse', center, axis, xdir, major, minor }
                         | { type: 'nurbs', degree, points: [[x, y, z, w], ...], knots }
                         | null,                                                   not read: a straight line stands in
                   start: [x, y, z], end: [x, y, z],   the curve already runs start to end (an edge's own way, or reversed)
                   id, rev } ] ] } ] } ],              id: one edge shared by faces; rev: this use runs it end to start
     notes: [ plain-English lines ],
     dropped: faces in the file left out (their surface couldn't be read),
     tolerance (rhino-reader.js only): the model's own, in model units, for sewing }
   Points are in model units: cad-convert.js scales by unit. */

const WORD = /^[A-Za-z_]/;
const isNum = (t) => t !== undefined && /^[-+]?(\d|\.\d)/.test(t);
const isInt = (t) => t !== undefined && /^[-+]?\d+$/.test(t);
const num = (t) => (isNum(t) ? parseFloat(t) : NaN);
const ptr = (t) => (t && t[0] === '$' ? parseInt(t.slice(1), 10) : -1);
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const len = (v) => Math.hypot(v[0], v[1], v[2]);
const unit = (v) => { const l = len(v) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
const neg = (v) => [-v[0], -v[1], -v[2]];
// Any direction square to n (for a plane or circle that doesn't give one).
const perp = (n) => unit(cross(n, Math.abs(n[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
// Old files write a sense or flag as 0/1, newer ones as words, binary ones (ipt-reader.js) as ~T/~F.
const reversed = (t) => t === 'reversed' || t === '1' || t === 'reverse_v' || t === '~T';

/** Reads ACIS text (a string, or the file's bytes) into the neutral description. */
export function readSat(input) {
  const text = typeof input === 'string' ? input : new TextDecoder('latin1').decode(input);
  const notes = [];
  if (/^\s*ACIS BinaryFile/.test(text.slice(0, 64)) || /^\s*ASM BinaryFile/.test(text.slice(0, 64))) {
    notes.push('This is binary ACIS (SAB), which isn\'t read: export SAT (text) or STEP instead.');
    return { unit: 1, bodies: [], notes };
  }
  const head = header(text);
  if (!head) { notes.push('Not an ACIS SAT file (no version line).'); return { unit: 1, bodies: [], notes }; }
  const { V, at } = head;
  const { recs, subs } = records(text, at);
  // Autodesk's own ShapeManager versions (2xxxx) leave out some fields Spatial's later versions add.
  const ASM = V >= 20000 || recs.some((r) => r && r.name === 'asmheader');
  const ctx = { V, ASM, recs, subs, notes: new Map(), cache: new Map() };
  const note = (msg) => ctx.notes.set(msg, (ctx.notes.get(msg) || 0) + 1);
  ctx.note = note;

  // Every face, grouped by its body (face -> shell or subshell -> lump -> body), so each body's transform applies.
  const byBody = new Map();
  let dropped = 0;
  recs.forEach((r, i) => {
    if (!r || base(r.name) !== 'face') return;
    let face = null;
    try { face = readFace(ctx, i); } catch (e) { note('A face couldn\'t be read (' + (e.message || e) + ') and was left out.'); }
    if (!face) { dropped++; return; }
    const b = bodyOf(ctx, i);
    if (!byBody.has(b)) byBody.set(b, []);
    byBody.get(b).push(face);
  });
  const bodies = [];
  for (const [b, faces] of byBody) {
    const tr = b >= 0 ? transformOf(ctx, b) : null;
    if (tr) faces.forEach((f) => moveFace(f, tr));
    bodies.push({ faces });
  }

  // The unit: the header's, or (older files that don't give one) a guess from the size, said out loud.
  let u = head.unit;
  if (!(u > 0)) {
    const size = extent(bodies);
    if (size > 0 && size < 1) { u = 1000; notes.push('The file doesn\'t give its unit and the part is under 1 unit across, so it was read as metres.'); }
    else { u = 1; if (size > 0) notes.push('The file doesn\'t give its unit, so it was read as millimetres.'); }
  } else if (Math.abs(u - 25.4) > 1e-6 && Math.abs(u - 1) > 1e-6 && Math.abs(u - 10) > 1e-6 && Math.abs(u - 1000) > 1e-6 && Math.abs(u - 304.8) > 1e-6) {
    notes.push('The file\'s unit is ' + u + ' mm.');
  }
  for (const [msg, n] of ctx.notes) notes.push(n > 1 ? msg + ' (' + n + ' times)' : msg);
  return { unit: u, bodies, notes, dropped, version: V };
}

// ---------- the file ----------

// The version line, then (from ACIS 2.0) the product line and the unit line.
function header(text) {
  const nl = (i) => { const j = text.indexOf('\n', i); return j < 0 ? text.length : j + 1; };
  let at = 0;
  while (at < text.length && /^\s*$/.test(text.slice(at, nl(at)))) at = nl(at);
  const first = text.slice(at, nl(at)).trim().split(/\s+/);
  if (!isInt(first[0])) return null;
  const V = parseInt(first[0], 10);
  at = nl(at);
  let unitVal = NaN;
  if (V >= 200) {
    at = nl(at); // product, ACIS version, date
    unitVal = num(text.slice(at, nl(at)).trim().split(/\s+/)[0]);
    at = nl(at);
    // Spatial's 2x.0 adds a line of its own ("T @52 ...") before the records.
    const line = text.slice(at, nl(at));
    if (/^\s*[TF]\s+@\d+/.test(line)) at = nl(at);
  }
  return { V, at, unit: unitVal };
}

// Records are tokens up to '#'. Strings are "@n text" (n characters, spaces and all). An old file may number its
// records ("-12 face ..."). Every "{ subtype" block is numbered in file order, as "{ ref n }" counts them.
function records(text, at) {
  const recs = [], subs = [];
  let cur = [], next = 0, i = at;
  const n = text.length;
  const push = () => {
    if (!cur.length) return;
    let idx = next, k = 0;
    if (/^-\d+$/.test(cur[0]) && cur[1] && WORD.test(cur[1])) { idx = -parseInt(cur[0], 10); k = 1; }
    const r = { name: cur[k], f: cur.slice(k + 1) };
    recs[idx] = r;
    for (let j = 0; j < r.f.length; j++) if (r.f[j] === '{' && r.f[j + 1] !== 'ref') subs.push({ r: idx, at: j });
    next = idx + 1;
    cur = [];
  };
  while (i < n) {
    let c = text.charCodeAt(i);
    if (c <= 32) { i++; continue; }
    if (c === 64 /* @ */) {
      let j = i + 1;
      while (j < n && text.charCodeAt(j) >= 48 && text.charCodeAt(j) <= 57) j++;
      if (j > i + 1) {
        const L = parseInt(text.slice(i + 1, j), 10);
        cur.push('@' + text.slice(j + 1, j + 1 + L));
        i = j + 1 + L;
        continue;
      }
    }
    let j = i;
    while (j < n && text.charCodeAt(j) > 32) j++;
    let tok = text.slice(i, j);
    i = j;
    if (tok === '#') { push(); continue; }
    if (/^End-of-(ACIS|ASM)-data/.test(tok)) break;
    if (tok.length > 1 && tok.endsWith('#') && tok[0] !== '@') { cur.push(tok.slice(0, -1)); push(); continue; }
    cur.push(tok);
  }
  push();
  return { recs, subs };
}

// "tedge-edge" is an edge, "cone-surface" a surface: the class is the last part of the name.
const base = (name) => { const p = name.split('-'); return p[p.length - 1]; };
const kind = (name) => name.split('-')[0];

// Fields every entity starts with: the attribute pointer, then from ACIS 7 a history number and a pointer, and in
// Spatial's 11+ one more number. Topology and geometry have them all; a transform only the first two.
function hdr(ctx, r) {
  const b = base(r.name);
  let k = 1;
  if (ctx.V > 600) k++;
  if (b === 'transform') return k;
  if (ctx.V > 1000 && !ctx.ASM) k++;
  if (ctx.V > 600) k++;
  return k;
}
const rec = (ctx, i) => (i >= 0 ? ctx.recs[i] : null);
const fields = (ctx, i) => { const r = rec(ctx, i); return r ? r.f.slice(hdr(ctx, r)) : null; };

// ---------- topology ----------

function bodyOf(ctx, faceIdx) {
  const f = fields(ctx, faceIdx);
  let s = ptr(f[2]), guard = 0;
  // A subshell points up to its shell (or a parent subshell) first.
  while (s >= 0 && rec(ctx, s) && base(rec(ctx, s).name) === 'subshell' && guard++ < 50) s = ptr(fields(ctx, s)[0]);
  const sh = rec(ctx, s);
  if (!sh || base(sh.name) !== 'shell') return -1;
  const sf = fields(ctx, s);
  const lump = ptr(sf[ctx.V > 107 ? 4 : 3]);
  const lr = rec(ctx, lump);
  if (!lr || base(lr.name) !== 'lump') return -1;
  const body = ptr(fields(ctx, lump)[2]);
  return rec(ctx, body) && base(rec(ctx, body).name) === 'body' ? body : -1;
}

function transformOf(ctx, b) {
  const f = fields(ctx, b);
  const k = ctx.V > 2700 && !ctx.ASM && isInt(f[0]) ? 1 : 0;
  const t = ptr(f[k + 2]);
  const r = rec(ctx, t);
  if (!r || base(r.name) !== 'transform') return null;
  const a = r.f.slice(hdr(ctx, r)).slice(0, 13).map(num);
  if (a.some((v) => !Number.isFinite(v))) { ctx.note('A body\'s transform couldn\'t be read; its position may be off.'); return null; }
  // Rows are where x, y and z go; then the translation and a scale on the rotation: p' = s (p A) + T.
  const s = a[12] || 1;
  const ident = Math.abs(s - 1) < 1e-12 && [1, 0, 0, 0, 1, 0, 0, 0, 1].every((v, i) => Math.abs(a[i] - v) < 1e-12) && !a[9] && !a[10] && !a[11];
  if (ident) return null;
  return { m: a.slice(0, 9), t: [a[9], a[10], a[11]], s };
}

function readFace(ctx, i) {
  const f = fields(ctx, i);
  const sr = ptr(f[4]);
  const srec = rec(ctx, sr);
  if (!srec) { ctx.note('A face with no surface was left out.'); return null; }
  const S = surface(ctx, sr);
  if (!S) return null;
  const loops = [];
  let l = ptr(f[1]), guard = 0;
  while (l >= 0 && guard++ < 10000) {
    const lr = rec(ctx, l);
    if (!lr || base(lr.name) !== 'loop') break;
    const lf = fields(ctx, l);
    const loop = readLoop(ctx, ptr(lf[1]));
    if (loop.length) loops.push(loop);
    l = ptr(lf[0]);
  }
  if (!loops.length && S.surface && !['sphere', 'torus'].includes(S.surface.type)) { ctx.note('A face with no edges was left out.'); return null; }
  return { surface: S.surface, sense: !reversed(f[5]) === !S.flip, loops };
}

function readLoop(ctx, first) {
  const out = [];
  let c = first, guard = 0;
  const seen = new Set();
  while (c >= 0 && !seen.has(c) && guard++ < 100000) {
    seen.add(c);
    const cr = rec(ctx, c);
    if (!cr || base(cr.name) !== 'coedge') break;
    const cf = fields(ctx, c);
    const e = edge(ctx, ptr(cf[3]));
    if (e) {
      const rev = reversed(cf[4]);
      const oriented = orient(e.curve, rev !== e.flip);
      // A zero-length edge (a cone's tip, a sphere's pole) has nothing for OpenCascade to build.
      if (!(e.curve === null && len(sub(e.p0, e.p1)) < 1e-12)) {
        out.push({ curve: oriented, start: rev ? e.p1 : e.p0, end: rev ? e.p0 : e.p1, id: ptr(cf[3]), rev });
      }
    }
    c = ptr(cf[0]);
  }
  return out;
}

// An edge: its two ends, its curve as read (in the curve's own direction), and flip: the edge runs against it.
function edge(ctx, i) {
  const key = 'e' + i;
  if (ctx.cache.has(key)) return ctx.cache.get(key);
  const r = rec(ctx, i);
  let out = null;
  if (r && base(r.name) === 'edge') {
    const f = fields(ctx, i);
    const p = ctx.V > 400 ? [0, 2, 4, 5, 6] : [0, 1, 2, 3, 4];
    const p0 = vertex(ctx, ptr(f[p[0]])), p1 = vertex(ctx, ptr(f[p[1]]));
    if (p0 && p1) {
      const ci = ptr(f[p[3]]);
      let cv = null;
      if (ci >= 0) cv = curve(ctx, ci);
      if (cv === undefined) cv = null;
      if (cv === null && len(sub(p0, p1)) > 1e-12) ctx.note('An edge\'s curve couldn\'t be read; a straight line stands in.');
      out = { p0, p1, curve: cv ? cv.curve : null, flip: reversed(f[p[4]]) !== !!(cv && cv.flip) };
    }
  }
  ctx.cache.set(key, out);
  return out;
}

function vertex(ctx, i) {
  const r = rec(ctx, i);
  if (!r || base(r.name) !== 'vertex') return null;
  const f = fields(ctx, i);
  // The edge, maybe a count of edges, then the point.
  for (let k = 1; k < f.length; k++) {
    if (f[k][0] !== '$') continue;
    const pr = rec(ctx, ptr(f[k]));
    if (!pr || pr.name !== 'point') return null;
    const pf = fields(ctx, ptr(f[k]));
    const p = [num(pf[0]), num(pf[1]), num(pf[2])];
    return p.every(Number.isFinite) ? p : null;
  }
  return null;
}

// ---------- surfaces ----------

// The neutral surface and flip: true when ACIS's normal runs the other way from the neutral one (a cone with a
// negative cosine, a sphere or torus with a negative radius, a reversed spline).
function surface(ctx, i) {
  const key = 's' + i;
  if (ctx.cache.has(key)) return ctx.cache.get(key);
  const r = rec(ctx, i);
  let out = null;
  try { out = readSurface(ctx, r, fields(ctx, i)); }
  catch (e) { ctx.note('A ' + kind(r.name) + ' surface couldn\'t be read; its face was left out.'); out = null; }
  ctx.cache.set(key, out);
  return out;
}

function readSurface(ctx, r, f) {
  const k = kind(r.name);
  const v3 = (j) => { const p = [num(f[j]), num(f[j + 1]), num(f[j + 2])]; if (!p.every(Number.isFinite)) throw new Error('bad numbers'); return p; };
  if (k === 'plane') {
    const origin = v3(0), normal = unit(v3(3));
    let xdir = isNum(f[6]) && isNum(f[8]) ? v3(6) : null;
    if (!xdir || len(xdir) < 1e-12 || Math.abs(dot(unit(xdir), normal)) > 1e-6) xdir = perp(normal);
    return { surface: { type: 'plane', origin, normal, xdir: unit(xdir) }, flip: false };
  }
  if (k === 'cone') {
    const center = v3(0), axis = unit(v3(3)), major = v3(6), ratio = num(f[9]);
    let j = interval(f, 10);
    const s = num(f[j]), c = num(f[j + 1]);
    const R = len(major);
    if (!Number.isFinite(s) || !Number.isFinite(c) || !(R > 0)) throw new Error('bad cone');
    if (Math.abs(Math.abs(ratio) - 1) > 1e-9) { ctx.note('An elliptical cylinder or cone isn\'t read; its face was left out.'); return null; }
    const xdir = unit(major);
    if (Math.abs(s) < 1e-12) return { surface: { type: 'cylinder', origin: center, axis, xdir, radius: R }, flip: c < 0 };
    if (Math.abs(c) < 1e-9) {
      // A cone opened flat is a plane (ACIS draws some annular faces that way).
      return { surface: { type: 'plane', origin: center, normal: s > 0 ? neg(axis) : axis, xdir }, flip: false };
    }
    // ACIS: the radius grows along the axis by sine / cosine; a negative cosine turns the normal in to the axis.
    return { surface: { type: 'cone', origin: center, axis, xdir, radius: R, halfAngle: Math.atan(s / c) }, flip: c < 0 };
  }
  if (k === 'sphere') {
    const center = v3(0), rad = num(f[3]);
    let axis = [0, 0, 1], xdir = [1, 0, 0];
    if (isNum(f[4]) && isNum(f[9])) { xdir = unit(v3(4)); axis = unit(v3(7)); }
    if (Math.abs(dot(xdir, axis)) > 1e-6) xdir = perp(axis);
    if (!(Math.abs(rad) > 0)) throw new Error('bad sphere');
    return { surface: { type: 'sphere', center, axis, xdir, radius: Math.abs(rad) }, flip: rad < 0 };
  }
  if (k === 'torus') {
    const center = v3(0), axis = unit(v3(3)), major = num(f[6]), minor = num(f[7]);
    let xdir = isNum(f[8]) && isNum(f[10]) ? v3(8) : null;
    if (!xdir || len(xdir) < 1e-12 || Math.abs(dot(unit(xdir), axis)) > 1e-6) xdir = perp(axis);
    if (!(major > 0) || !(Math.abs(minor) > 0)) { ctx.note('A torus of an unusual kind (lemon or apple) isn\'t read; its face was left out.'); return null; }
    return { surface: { type: 'torus', center, axis, xdir: unit(xdir), major, minor: Math.abs(minor) }, flip: minor < 0 };
  }
  if (k === 'spline') {
    // sense { subtype ... } ranges
    const flip = reversed(f[0]);
    const open = f.indexOf('{');
    if (open < 0) throw new Error('no spline data');
    const S = splineSurface(ctx, f, open);
    if (!S) return null;
    return { surface: S, flip };
  }
  if (k === 'mesh') { ctx.note('A mesh surface isn\'t read; its face was left out.'); return null; }
  ctx.note('A ' + k + ' surface isn\'t read; its face was left out.');
  return null;
}

// An interval is two ends, each "I" (unbounded) or "F x" (finite), ~F and ~T x in binary; ACIS 1.4 and 1.5 leave it
// out altogether. Returns where the next field starts.
function interval(f, j) {
  for (let e = 0; e < 2; e++) {
    if (f[j] === 'I' || f[j] === '~F') j++;
    else if (f[j] === 'F' || f[j] === '~T') j += 2;
  }
  return j;
}

// The tokens of a "{ name ... }" block (from its '{'), as [start, end) of what's inside, skipping nested blocks.
function block(f, open) {
  let d = 0;
  for (let j = open; j < f.length; j++) {
    if (f[j] === '{') d++;
    else if (f[j] === '}') { d--; if (d === 0) return [open + 1, j]; }
  }
  return [open + 1, f.length];
}
// "{ ref n }": the n-th subtype block in the file.
function resolve(ctx, f, open) {
  for (let guard = 0; guard < 20 && f[open + 1] === 'ref'; guard++) {
    const s = ctx.subs[parseInt(f[open + 2], 10)];
    if (!s) return null;
    f = ctx.recs[s.r].f; open = s.at;
  }
  return { f, open };
}
// Where a subtype's own data starts: after its name and, in Spatial 25+ and Autodesk files, a number.
function dataStart(ctx, f, open) {
  let j = open + 2;
  if (isInt(f[j]) && (ctx.ASM || ctx.V >= 2500)) j++;
  return j;
}

function splineSurface(ctx, f0, open0) {
  const at = resolve(ctx, f0, open0);
  if (!at) { ctx.note('A spline surface refers to data that isn\'t in the file; its face was left out.'); return null; }
  const { f, open } = at;
  const name = f[open + 1];
  const [a, b] = block(f, open);
  let j = dataStart(ctx, f, open);
  if (name === 'exactsur' || name === 'exact_spl_sur') {
    if (ctx.V > 400 && !/^(nurbs|nubs)$/.test(f[j])) {
      if (f[j] !== 'full' && f[j] !== '0') { ctx.note('An exact spline surface with no control points isn\'t read; its face was left out.'); return null; }
      j++;
    }
    const s = bs3Surface(f, j);
    if (s) return s.s;
    ctx.note('An exact spline surface couldn\'t be read; its face was left out.');
    return null;
  }
  // A procedural spline (blend, offset, sweep, revolve...): the last control-point surface at this block's own level
  // is the approximation ACIS keeps with it (earlier ones belong to the surfaces it was built from).
  let found = null, d = 0;
  for (let k = a; k < b; k++) {
    if (f[k] === '{') { d++; continue; }
    if (f[k] === '}') { d--; continue; }
    if (d || (f[k] !== 'nurbs' && f[k] !== 'nubs')) continue;
    if (!isInt(f[k + 1]) || !isInt(f[k + 2])) continue;
    const s = bs3Surface(f, k);
    if (s) { found = s.s; k = s.end - 1; }
  }
  if (found) { ctx.note('A ' + name + ' spline surface was read from the approximation stored with it.'); return found; }
  ctx.note('A ' + name + ' spline surface has no stored approximation and isn\'t read; its face was left out.');
  return null;
}

// bs3_surface: (nurbs|nubs) du dv [both|u|v] closureU closureV [singularityU singularityV] nu nv,
// u knots (value, multiplicity)..., v knots..., control points with u running fastest (x y z [w]).
const CLOSURE = new Set(['open', 'closed', 'periodic', '0', '1', '2']);
function bs3Surface(f, i) {
  const rational = f[i] === 'nurbs';
  if (!rational && f[i] !== 'nubs') return null;
  const du = parseInt(f[i + 1], 10), dv = parseInt(f[i + 2], 10);
  let j = i + 3;
  if (f[j] === 'both' || f[j] === 'u' || f[j] === 'v') j++;
  if (!CLOSURE.has(f[j]) || !CLOSURE.has(f[j + 1])) return null;
  j += 2;
  while (j < f.length && !isInt(f[j]) && WORD.test(f[j]) && j < i + 12) j++; // singularities
  const nu = parseInt(f[j], 10), nv = parseInt(f[j + 1], 10);
  j += 2;
  if (!(du >= 1 && dv >= 1 && nu >= 2 && nv >= 2 && du < 30 && dv < 30)) return null;
  const ku = knots(f, j, nu, du); if (!ku) return null; j = ku.end;
  const kv = knots(f, j, nv, dv); if (!kv) return null; j = kv.end;
  const cu = ku.count, cv = kv.count, w = rational ? 4 : 3;
  if (j + cu * cv * w > f.length) return null;
  const pts = new Array(cu * cv);
  for (let vi = 0; vi < cv; vi++) {
    for (let ui = 0; ui < cu; ui++) {
      const p = [num(f[j]), num(f[j + 1]), num(f[j + 2]), rational ? num(f[j + 3]) : 1];
      if (!p.every(Number.isFinite)) return null;
      pts[ui * cv + vi] = p;
      j += w;
    }
  }
  return { s: { type: 'nurbs', degreeU: du, degreeV: dv, countU: cu, countV: cv, points: pts, knotsU: ku.full, knotsV: kv.full }, end: j };
}

// n (value, multiplicity) pairs. ACIS leaves off the first and last knot of the full vector (as Rhino does); the
// full one has count + degree + 1. Returns the control-point count too.
function knots(f, j, n, deg) {
  const vals = [], mults = [];
  for (let k = 0; k < n; k++) {
    const v = num(f[j]), m = parseInt(f[j + 1], 10);
    if (!Number.isFinite(v) || !(m >= 1) || !isInt(f[j + 1])) return null;
    vals.push(v); mults.push(m); j += 2;
  }
  const flat = [];
  vals.forEach((v, k) => { for (let m = 0; m < mults[k]; m++) flat.push(v); });
  const count = flat.length - deg + 1;
  if (!(count > deg)) return null;
  // The missing end knots: repeat the end value when the ends are clamped, or step out evenly when they aren't
  // (they don't change the curve either way).
  const first = mults[0] >= deg ? flat[0] : flat[0] - (flat[1] - flat[0] || 1);
  const last = mults[n - 1] >= deg ? flat[flat.length - 1] : flat[flat.length - 1] + (flat[flat.length - 1] - flat[flat.length - 2] || 1);
  return { full: [first, ...flat, last], count, end: j };
}

// ---------- curves ----------

// The neutral curve in the curve's own direction and flip: true when ACIS's curve runs against what was read
// (a reversed intcurve).
function curve(ctx, i) {
  const key = 'c' + i;
  if (ctx.cache.has(key)) return ctx.cache.get(key);
  const r = rec(ctx, i);
  let out = null;
  try { out = r ? readCurve(ctx, r, fields(ctx, i)) : null; }
  catch (e) { out = null; }
  ctx.cache.set(key, out);
  return out;
}

function readCurve(ctx, r, f) {
  const k = kind(r.name);
  const v3 = (j) => { const p = [num(f[j]), num(f[j + 1]), num(f[j + 2])]; if (!p.every(Number.isFinite)) throw new Error('bad numbers'); return p; };
  if (k === 'straight') return { curve: { type: 'line' }, flip: false };
  if (k === 'ellipse') {
    const center = v3(0), axis = unit(v3(3)), major = v3(6), ratio = num(f[9]);
    const R = len(major);
    if (!(R > 0)) throw new Error('bad ellipse');
    const xdir = unit(major);
    if (Math.abs(Math.abs(ratio) - 1) < 1e-9) return { curve: { type: 'circle', center, axis, xdir, radius: R }, flip: false };
    return { curve: { type: 'ellipse', center, axis, xdir, major: R, minor: R * Math.abs(ratio) }, flip: false };
  }
  if (k === 'intcurve') {
    const flip = reversed(f[0]);
    const open = f.indexOf('{');
    if (open < 0) return null;
    const c = intcurve(ctx, f, open);
    return c ? { curve: c, flip } : null;
  }
  if (k === 'degenerate') return null;
  ctx.note('A ' + k + ' curve isn\'t read; a straight line stands in.');
  return null;
}

function intcurve(ctx, f0, open0) {
  const at = resolve(ctx, f0, open0);
  if (!at) return null;
  const { f, open } = at;
  const name = f[open + 1];
  let j = dataStart(ctx, f, open);
  // Nearly every kind starts with the curve's control points (exact, or the approximation kept with a procedural one),
  // after "full" from ACIS 5 on. "none" means there's no approximation: a law, a helix, a projection, worked out live.
  if (!/^(nurbs|nubs|nullbs)$/.test(f[j])) {
    if (f[j] === 'full' || f[j] === '0') j++;
    else { ctx.note('A ' + name + ' curve has no stored control points and isn\'t read; a straight line stands in.'); return null; }
  }
  const c = bs3Curve(f, j);
  if (!c) { ctx.note('A ' + name + ' curve couldn\'t be read; a straight line stands in.'); return null; }
  return c;
}

// bs3_curve: (nurbs|nubs) degree closure n, knots (value, multiplicity)..., control points (x y z [w]).
function bs3Curve(f, i) {
  const rational = f[i] === 'nurbs';
  if (!rational && f[i] !== 'nubs') return null;
  const deg = parseInt(f[i + 1], 10);
  let j = i + 2;
  if (!CLOSURE.has(f[j])) return null;
  j++;
  const n = parseInt(f[j], 10);
  j++;
  if (!(deg >= 1 && deg < 30 && n >= 2)) return null;
  const k = knots(f, j, n, deg); if (!k) return null; j = k.end;
  const w = rational ? 4 : 3, pts = [];
  for (let p = 0; p < k.count; p++) {
    const q = [num(f[j]), num(f[j + 1]), num(f[j + 2]), rational ? num(f[j + 3]) : 1];
    if (!q.every(Number.isFinite)) return null;
    pts.push(q); j += w;
  }
  return { type: 'nurbs', degree: deg, points: pts, knots: k.full };
}

// A curve turned to run the other way.
function orient(c, flip) {
  if (!c || !flip) return c;
  if (c.type === 'line') return c;
  if (c.type === 'circle' || c.type === 'ellipse') return { ...c, axis: neg(c.axis) };
  if (c.type === 'nurbs') {
    const a = c.knots[0], b = c.knots[c.knots.length - 1];
    return { ...c, points: c.points.slice().reverse(), knots: c.knots.map((t) => a + b - t).reverse() };
  }
  return c;
}

// ---------- placing a body ----------

function moveFace(face, tr) {
  const P = (p) => {
    const x = p[0], y = p[1], z = p[2], m = tr.m, s = tr.s;
    return [s * (x * m[0] + y * m[3] + z * m[6]) + tr.t[0], s * (x * m[1] + y * m[4] + z * m[7]) + tr.t[1], s * (x * m[2] + y * m[5] + z * m[8]) + tr.t[2]];
  };
  const D = (d) => { const o = P([0, 0, 0]), q = P(d); return unit(sub(q, o)); };
  // A mirroring transform turns every normal and circle direction inside out; the face senses follow.
  const det = tr.m[0] * (tr.m[4] * tr.m[8] - tr.m[5] * tr.m[7]) - tr.m[1] * (tr.m[3] * tr.m[8] - tr.m[5] * tr.m[6]) + tr.m[2] * (tr.m[3] * tr.m[7] - tr.m[4] * tr.m[6]);
  const s = Math.abs(tr.s);
  // Faces share surface and curve objects (one cylinder under two half-faces): each gets moved copies.
  const S = face.surface && { ...face.surface };
  if (S) {
    if (S.type === 'plane') { S.origin = P(S.origin); S.normal = D(S.normal); S.xdir = D(S.xdir); }
    else if (S.type === 'cylinder' || S.type === 'cone') { S.origin = P(S.origin); S.axis = D(S.axis); S.xdir = D(S.xdir); S.radius *= s; }
    else if (S.type === 'sphere') { S.center = P(S.center); S.axis = D(S.axis); S.xdir = D(S.xdir); S.radius *= s; }
    else if (S.type === 'torus') { S.center = P(S.center); S.axis = D(S.axis); S.xdir = D(S.xdir); S.major *= s; S.minor *= s; }
    else if (S.type === 'nurbs') S.points = S.points.map((p) => [...P(p), p[3]]);
    if (det < 0 && S.type !== 'plane' && S.type !== 'nurbs') face.sense = !face.sense;
    face.surface = S;
  }
  for (const loop of face.loops) for (const e of loop) {
    e.start = P(e.start); e.end = P(e.end);
    const c = e.curve;
    if (!c || c.type === 'line') continue;
    if (c.type === 'circle' || c.type === 'ellipse') {
      e.curve = { ...c, center: P(c.center), axis: D(c.axis), xdir: D(c.xdir) };
      if (c.type === 'circle') e.curve.radius = c.radius * s; else { e.curve.major = c.major * s; e.curve.minor = c.minor * s; }
      if (det < 0) e.curve.axis = neg(e.curve.axis);
    } else if (c.type === 'nurbs') e.curve = { ...c, points: c.points.map((p) => [...P(p), p[3]]) };
  }
}

// The largest side of everything's box, in model units.
function extent(bodies) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const b of bodies) for (const f of b.faces) for (const l of f.loops) for (const e of l) for (const p of [e.start, e.end]) {
    for (let k = 0; k < 3; k++) { if (p[k] < lo[k]) lo[k] = p[k]; if (p[k] > hi[k]) hi[k] = p[k]; }
  }
  return lo[0] === Infinity ? 0 : Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
}
