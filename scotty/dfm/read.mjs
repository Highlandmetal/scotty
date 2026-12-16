// A STEP or IGES file read the way highlandmetal.ca's server reads every upload (its api/_lib/cad.js): OpenCascade
// (occt-import-js), then the site's own geometry and design checks (cad-worker.js, cad-dfm.js, copied unchanged).
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

/** The reader: { readBrep, dfm }. js, wasm: occt-import-js's two files. */
export async function reader(js, wasm) {
  const factory = new Function('require', '__filename', '__dirname', 'module', 'exports', fs.readFileSync(js, 'utf8') + '\n;return occtimportjs;')(
    createRequire(import.meta.url), js, path.dirname(js), undefined, undefined);
  const occt = await factory({ wasmBinary: fs.readFileSync(wasm) });
  const src = (f) => fs.readFileSync(path.join(HERE, f), 'utf8');
  return new Function('self', 'importScripts', 'postMessage', 'var onmessage;\n' + src('cad-dfm.js') + '\n;\n' + src('cad-worker.js') +
    '\n;return { readBrep: readBrep, dfm: RNKDFM };')({ occtimportjs: () => Promise.resolve(occt) }, () => {}, () => {});
}

// Surface types counted from the STEP or IGES text, as the site's server counts them (cad.js stepCounts, igesCounts).
function counts(text, iges) {
  if (!iges) {
    const n = (re) => (text.match(re) || []).length;
    return { faces: n(/ADVANCED_FACE\s*\(/gi), cyl: n(/CYLINDRICAL_SURFACE\s*\(/gi), cone: n(/CONICAL_SURFACE\s*\(/gi), torus: n(/TOROIDAL_SURFACE\s*\(/gi),
      freeform: n(/B_SPLINE_SURFACE/gi), solids: n(/MANIFOLD_SOLID_BREP\s*\(/gi) };
  }
  const c = { faces: 0, cyl: 0, cone: 0, torus: 0, freeform: 0, solids: 0 };
  let d = 0;
  for (const s of text.split(/\r?\n/)) {
    if (s.length < 73 || s.charAt(72) !== 'D' || d++ % 2) continue;
    const t = parseInt(s.slice(0, 8), 10);
    if (t === 144 || t === 510) c.faces++; else if (t === 192) c.cyl++; else if (t === 194) c.cone++; else if (t === 198) c.torus++;
  }
  return c;
}

/** A part drawn at an angle (in its place in an assembly) laid square, as a machinist sets it: its biggest flat along z, the
 *  biggest flat square to that along x. The findings' points come back through `back` to the file's own place. */
function flat(d, holes) {
  const P = d.planes || [], area = (p) => {
    let a = 0;
    for (let t = p.t[0]; t <= p.t[1]; t++) {
      const [i, j, k] = [0, 1, 2].map((e) => (d.idx ? d.idx[t * 3 + e] : t * 3 + e) * 3), q = d.pos;
      const u = [q[j] - q[i], q[j + 1] - q[i + 1], q[j + 2] - q[i + 2]], v = [q[k] - q[i], q[k + 1] - q[i + 1], q[k + 2] - q[i + 2]];
      a += Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) / 2;
    }
    return a;
  };
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], sum = new Map();
  for (const p of P) { const k = [...sum.keys()].find((n) => Math.abs(dot(n, p.n)) > 0.9999); if (k) sum.set(k, sum.get(k) + area(p)); else sum.set(p.n, area(p)); }
  const by = [...sum].sort((a, b) => b[1] - a[1]).map((x) => x[0]);
  if (!by.length || by.slice(0, 1).every((n) => Math.max(...n.map(Math.abs)) > 0.9999)) return;
  const unit = (a) => { const l = Math.hypot(...a); return a.map((v) => v / l); }, z = unit(by[0]);
  const side = by.find((n) => Math.abs(dot(n, z)) < 1e-3) || (Math.abs(z[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]);
  const x = unit(side.map((v, i) => v - dot(side, z) * z[i])), y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
  const turn = (v) => [dot(x, v), dot(y, v), dot(z, v)];
  for (const arr of [d.pos, d.nor]) if (arr) for (let i = 0; i < arr.length; i += 3) { const r = turn([arr[i], arr[i + 1], arr[i + 2]]); arr[i] = r[0]; arr[i + 1] = r[1]; arr[i + 2] = r[2]; }
  for (const p of P) p.n = turn(p.n);
  for (const h of holes) for (const k of ['a', 'p0', 'p1', 'open', 'out']) if (h[k]) h[k] = turn(h[k]);
  d.back = (p) => [0, 1, 2].map((i) => Math.round((x[i] * p[0] + y[i] * p[1] + z[i] * p[2]) * 10) / 10);
}

/** A flat profile: its thickness where every face is its top, its bottom or square to them; else null. */
function sheet(d, idx, lo, hi) {
  const k = [0, 1, 2].reduce((a, i) => (hi[i] - lo[i] < hi[a] - lo[a] ? i : a), 0), q = d.pos, t0 = hi[k] - lo[k];
  for (let t = 0; t < idx.length; t += 3) {
    const [a, b, c] = [idx[t] * 3, idx[t + 1] * 3, idx[t + 2] * 3], u = [0, 1, 2].map((i) => q[b + i] - q[a + i]), v = [0, 1, 2].map((i) => q[c + i] - q[a + i]);
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]], l = Math.hypot(...n);
    if (l < 1e-9) continue;
    const up = Math.abs(n[k]) / l, z = q[a + k];
    if (up > 0.999 ? Math.min(z - lo[k], hi[k] - z) > 0.02 : up > 0.02) return null;
  }
  return Math.round(t0 * 100) / 100;
}

/** One model: its size, volume, area, holes, surface counts and the design checks' result. clear: hole diameters (mm) a
 *  screw passes through; the shape can't say, and 2.7 is an M2.5's clearance hole and a 6-32's tap drill. */
export async function read(g, model, material = '', clear = []) {
  const ext = path.extname(model).slice(1).toLowerCase(), iges = ext === 'igs' || ext === 'iges';
  const bytes = fs.readFileSync(model);
  const d = await g.readBrep(iges ? 'iges' : 'step', bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
  const holes = d.later ? d.later() : [];
  let idx = d.idx;
  if (!idx) { idx = new Uint32Array(d.pos.length / 3); for (let i = 0; i < idx.length; i++) idx[i] = i; }
  flat(d, holes);
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < d.pos.length; i += 3) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], d.pos[i + k]); hi[k] = Math.max(hi[k], d.pos[i + k]); }
  let vol = 0, area = 0, bodies = 1;
  for (let t = 0; t < idx.length; t += 3) {
    const [a, b, c] = [idx[t] * 3, idx[t + 1] * 3, idx[t + 2] * 3].map((i) => [d.pos[i], d.pos[i + 1], d.pos[i + 2]]);
    vol += a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0]);
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    area += Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) / 2;
  }
  if (d.bodyOf) for (const b of d.bodyOf) bodies = Math.max(bodies, b + 1);
  const dfm = g.dfm.run({ pos: d.pos, nor: d.nor, idx, faces: d.faces, holes, planes: d.planes, material, open: g.dfm.openEdges(d.pos, idx), bodies, bodyOf: d.bodyOf });
  const M = dfm.measured, named = M && M.holes ? M.holes.filter((h) => h.tap && clear.some((c) => Math.abs(c - h.d) < 0.06)) : [];
  if (named.length) { for (const h of named) h.tap = null; Object.assign(dfm, g.dfm.judge(M, material)); }
  const prof = sheet(d, idx, lo, hi);
  if (d.back) for (const f of dfm.findings) if (f.where && f.where.points) f.where.points = f.where.points.map(d.back);
  return { dims: [0, 1, 2].map((k) => Math.round((hi[k] - lo[k]) * 100) / 100), volume_mm3: Math.abs(vol) / 6, area_mm2: area, faces: d.faces ? d.faces.length : 0,
    holes, sheet: prof, laid: d.back ? true : undefined, counts: counts(new TextDecoder().decode(bytes.subarray(0, Math.min(bytes.length, 40 * 1024 * 1024))), iges), dfm };
}

/** A finding without the faces and holes it marks: its points (the file's mm) are enough to say where. */
export const brief = ({ where, ...f }) => ({ ...f, points: ((where && where.points) || []).slice(0, 5) });
