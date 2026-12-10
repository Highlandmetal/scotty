// Rhino (.3dm), ACIS (.sat, .smt) and Inventor (.ipt) to a STEP in millimetres, with the readers highlandmetal.ca runs
// (cad-convert.js, sat-reader.js, rhino-reader.js, ipt-reader.js) on full OpenCascade (opencascade.js, LGPL-2.1) and
// rhino3dm (MIT), which Scotty fetches with npm into SCOTTY_CONVERT_KERNELS (its node_modules).
// node to_step.mjs in out.step  ->  one line of JSON: { step, counts, unit, closed, notes } or { error }
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { createRequire } from 'node:module';

const [, , input, output] = process.argv;
const NM = process.env.SCOTTY_CONVERT_KERNELS;
const say = (o) => { process.stdout.write(JSON.stringify(o) + '\n'); };

try {
  let ext = path.extname(input).slice(1).toLowerCase();
  let bytes = new Uint8Array(fs.readFileSync(input));
  if (ext === 'ipt') {
    const { iptToSat } = await import('./ipt-reader.js');
    bytes = Uint8Array.from(iptToSat(bytes, (u) => zlib.inflateSync(u)), (c) => c.charCodeAt(0));   // Latin-1: "@n" counts bytes
    ext = 'sat';
  }
  // The kernel is an ES module for browsers; run as a function it takes its wasm from the bytes handed to it, and its
  // STEP writer's progress goes nowhere.
  const occ = path.join(NM, 'opencascade.js', 'dist', 'opencascade.full');
  const src = fs.readFileSync(occ + '.js', 'utf8').replace(/export default Module;\s*$/, 'return Module;');
  const oc = await new Function('require', '__filename', '__dirname', src)(createRequire(occ + '.js'), occ + '.js', path.dirname(occ))(
    { wasmBinary: fs.readFileSync(occ + '.wasm'), print: () => {} });
  let rhino = null;
  if (ext === '3dm') {
    const rh = path.join(NM, 'rhino3dm');
    rhino = await (await import(path.join(rh, 'rhino3dm.module.min.js'))).default({ wasmBinary: fs.readFileSync(path.join(rh, 'rhino3dm.wasm')) });
  }
  const { toStep } = await import('./cad-convert.js');
  const out = await toStep(bytes, ext, { oc, rhino });
  fs.writeFileSync(output, out.step);
  say({ step: output, counts: out.counts, unit: out.unit, closed: out.closed, notes: out.notes });
} catch (e) {
  say({ error: String((e && e.message) || e), notes: e && e.notes });
}
