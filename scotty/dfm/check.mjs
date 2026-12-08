// Highland's design checks for machined parts on one STEP or IGES file, read with OpenCascade (occt-import-js), the
// way highlandmetal.ca's server reads every upload (its api/_lib/cad.js). cad-dfm.js and cad-worker.js are the quote
// page's own files, copied unchanged (evals/test_machining.py checks they match the site's when it's beside Scotty).
//   node check.mjs <occt-import-js.js> <occt-import-js.wasm> <model> [material]   ->  JSON on stdout
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const [js, wasm, model, material = ''] = process.argv.slice(2);
const factory = new Function('require', '__filename', '__dirname', 'module', 'exports', fs.readFileSync(js, 'utf8') + '\n;return occtimportjs;')(
  createRequire(import.meta.url), js, path.dirname(js), undefined, undefined);
const occt = await factory({ wasmBinary: fs.readFileSync(wasm) });
const src = (f) => fs.readFileSync(path.join(HERE, f), 'utf8');
const g = new Function('self', 'importScripts', 'postMessage', 'var onmessage;\n' + src('cad-dfm.js') + '\n;\n' + src('cad-worker.js') +
  '\n;return { readBrep: readBrep, dfm: RNKDFM };')({ occtimportjs: () => Promise.resolve(occt) }, () => {}, () => {});

const ext = path.extname(model).slice(1).toLowerCase();
const bytes = fs.readFileSync(model);
const d = await g.readBrep(ext === 'igs' ? 'iges' : ext === 'stp' ? 'step' : ext, bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
const holes = d.later ? d.later() : [];
let idx = d.idx;
if (!idx) { idx = new Uint32Array(d.pos.length / 3); for (let i = 0; i < idx.length; i++) idx[i] = i; }
const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
for (let i = 0; i < d.pos.length; i += 3) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], d.pos[i + k]); hi[k] = Math.max(hi[k], d.pos[i + k]); }
let bodies = 1;
if (d.bodyOf) for (const b of d.bodyOf) bodies = Math.max(bodies, b + 1);
const r = g.dfm.run({ pos: d.pos, nor: d.nor, idx, faces: d.faces, holes, planes: d.planes, material, open: g.dfm.openEdges(d.pos, idx), bodies, bodyOf: d.bodyOf });
const round = (v) => Math.round(v * 100) / 100;
process.stdout.write(JSON.stringify({
  dims_mm: [0, 1, 2].map((k) => round(hi[k] - lo[k])),
  holes: holes.map((h) => ({ id: h.id, d: h.d, len: h.len, cbore: h.cbore || undefined, a: h.a, open: h.open })),
  summary: r.summary, setups: r.setups, stock: r.stock,
  findings: r.findings.map(({ where, ...f }) => ({ ...f, points: ((where && where.points) || []).slice(0, 5) })),
}));
