// A STEP or IGES file's surface as triangles, read the way the quote page reads it (read.mjs): for Scotty's viewer.
//   node mesh.mjs <occt-import-js.js> <occt-import-js.wasm> <model>  ->  {"pos": [x, y, z, ...] (mm), "idx": [...]} on stdout
import fs from 'node:fs';
import path from 'node:path';
import { reader } from './read.mjs';

const [js, wasm, model] = process.argv.slice(2);
const ext = path.extname(model).slice(1).toLowerCase();
const bytes = fs.readFileSync(model);
const d = await (await reader(js, wasm)).readBrep(ext === 'igs' || ext === 'iges' ? 'iges' : 'step',
  bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
const idx = d.idx ? Array.from(d.idx) : Array.from({ length: d.pos.length / 3 }, (_, i) => i);
process.stdout.write(JSON.stringify({ pos: Array.from(d.pos, (x) => Math.round(x * 1e4) / 1e4), idx }));
