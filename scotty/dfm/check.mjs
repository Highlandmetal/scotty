// Highland's design checks for machined parts on one STEP or IGES file (read.mjs).
//   node check.mjs <occt-import-js.js> <occt-import-js.wasm> <model> [material] [clearance holes' mm, comma between]   ->  JSON on stdout
import { brief, read, reader } from './read.mjs';

const [js, wasm, model, material = '', clear = ''] = process.argv.slice(2);
const r = await read(await reader(js, wasm), model, material, clear.split(',').filter(Boolean).map(Number));
process.stdout.write(JSON.stringify({
  dims_mm: r.dims,
  holes: r.holes.map((h) => ({ id: h.id, d: h.d, len: h.len, cbore: h.cbore || undefined, a: h.a, open: h.open })),
  sheet_mm: r.sheet, turn: r.dfm.measured && r.dfm.measured.turn, laid_flat: r.laid,
  summary: r.dfm.summary, setups: r.dfm.setups, stock: r.dfm.stock, findings: r.dfm.findings.map(brief),
}));
