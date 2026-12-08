// A STEP or IGES file read the way highlandmetal.ca's server reads every upload (its api/_lib/cad.js): OpenCascade
// (occt-import-js), then the quote page's own geometry and design checks (cad-worker.js, cad-dfm.js, copied unchanged).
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

/** One model: its size, volume, area, holes, surface counts and the design checks' result. */
export async function read(g, model, material = '') {
  const ext = path.extname(model).slice(1).toLowerCase(), iges = ext === 'igs' || ext === 'iges';
  const bytes = fs.readFileSync(model);
  const d = await g.readBrep(iges ? 'iges' : 'step', bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
  const holes = d.later ? d.later() : [];
  let idx = d.idx;
  if (!idx) { idx = new Uint32Array(d.pos.length / 3); for (let i = 0; i < idx.length; i++) idx[i] = i; }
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
  return { dims: [0, 1, 2].map((k) => Math.round((hi[k] - lo[k]) * 100) / 100), volume_mm3: Math.abs(vol) / 6, area_mm2: area, faces: d.faces ? d.faces.length : 0,
    holes, counts: counts(new TextDecoder().decode(bytes.subarray(0, Math.min(bytes.length, 40 * 1024 * 1024))), iges), dfm };
}

/** A finding without the faces and holes it marks: its points (the file's mm) are enough to say where. */
export const brief = ({ where, ...f }) => ({ ...f, points: ((where && where.points) || []).slice(0, 5) });
