// The instant price of machined parts, worked out the way highlandmetal.ca's quote page works it out: each STEP or
// IGES read here (read.mjs), then the site's own pricing (its quote-engine.js and price list, both fetched from the site
// by Scotty, never kept in this repo). Prints the price, each part's checks, and the request and draft the site's
// dashboard would send (Q.requestItem, its draft state).
//   node price.mjs < {js, wasm, engine, pricing, options: {tol, lead, docs}, parts: [{path, name, material, qty, finish}]}
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { brief, read, reader } from './read.mjs';

const job = JSON.parse(fs.readFileSync(0, 'utf8'));
const ctx = { console, Math, Map, Set, WeakMap, Float32Array, Int32Array, Uint32Array, Array, Object, String, Number, JSON, Date, Promise, RegExp,
  isFinite, parseFloat, parseInt, setTimeout, TextDecoder };
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(job.engine, 'utf8'), ctx);
const Q = ctx.RNKQ;
const live = job.pricing ? Q.applyPricing(job.pricing) : false;

const o = { tol: job.options?.tol || 'standard', lead: job.options?.lead || 'standard', finish: 'none',
  docs: { certs: false, cmm: false, fai: false, ...(job.options?.docs || {}) } };
const problems = [];
if (!Q.TOL[o.tol]) problems.push(`tolerance: one of ${Object.keys(Q.TOL).join(', ')}`);
if (!Q.LEAD[o.lead]) problems.push(`lead: one of ${Object.keys(Q.LEAD).join(', ')}`);
const g = await reader(job.js, job.wasm);
const named = (list, v) => list.find((x) => x.id === v || x.name.toLowerCase() === String(v || '').trim().toLowerCase());
const lines = [], parts = [];
for (const [i, p] of job.parts.entries()) {
  const m = named(Q.MATERIALS, p.material), f = p.finish ? named(Q.FINISHES, p.finish) : named(Q.FINISHES, 'none');
  if (!m) { problems.push(`${p.name}: material is one of ${Q.MATERIALS.map((x) => x.name).join(', ')}`); continue; }
  if (!f) { problems.push(`${p.name}: finish is one of ${Q.FINISHES.map((x) => x.name).join(', ')}`); continue; }
  const F = await read(g, p.path, m.name), c = F.counts;
  const L = { id: 'L' + i, name: p.name, ext: path.extname(p.path).slice(1).toLowerCase(), unit: 'file', qty: p.qty, threads: false, manual: false,
    material: m.id, finish: f.id, dfm: F.dfm.findings,
    geo: Q.brepGeo({ mesh: { box: F.dims, vol: F.volume_mm3, area: F.area_mm2, faces: [] }, holes: F.holes, measured: F.dfm.measured || null }, null,
      { faces: c.faces || F.faces, cyl: c.cyl, con: c.cone, tor: c.torus, freeform: c.freeform, solids: c.solids }) };
  lines.push(L);
  const e = Q.lineEst(L, o);
  parts.push({ name: p.name, material: m.name, finish: f.name, qty: p.qty, dims_mm: F.dims, machine: e ? (e.turn ? 'Lathe' : e.five ? '5 axis' : '3 axis') : null,
    setups: F.dfm.setups, findings: F.dfm.findings.filter((x) => x.level !== 'pass').map(brief) });
}
if (problems.length) { process.stdout.write(JSON.stringify({ error: problems.join('; ') })); process.exit(0); }
const item = Q.requestItem(lines, [], o, null);
process.stdout.write(JSON.stringify({
  live_prices: live, currency: 'CAD', estimate: item.estimate, parts, item,
  state: { v: 2, tol: o.tol, lead: o.lead, docs: o.docs, notes: '', noAi: false, aiSent: false,
    lines: lines.map((L) => ({ fileId: null, name: L.name, ext: L.ext, material: L.material, qty: L.qty, unit: 'file', threads: false, finish: L.finish })), drawings: [] },
}));
