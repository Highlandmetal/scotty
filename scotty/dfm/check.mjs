// Highland's design checks for machined parts on one STEP or IGES file (read.mjs).
//   node check.mjs <occt-import-js.js> <occt-import-js.wasm> <model> [material]   ->  JSON on stdout
import { brief, read, reader } from './read.mjs';

const [js, wasm, model, material = ''] = process.argv.slice(2);
const r = await read(await reader(js, wasm), model, material);
process.stdout.write(JSON.stringify({
  dims_mm: r.dims,
  holes: r.holes.map((h) => ({ id: h.id, d: h.d, len: h.len, cbore: h.cbore || undefined, a: h.a, open: h.open })),
  summary: r.dfm.summary, setups: r.dfm.setups, stock: r.dfm.stock, findings: r.dfm.findings.map(brief),
}));
