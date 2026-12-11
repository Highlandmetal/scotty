// A report's page, drawn by the dashboard's own report-core.js (copied unchanged from highlandmetal.ca):
// stdin {doc, figs: {name: data address}} → the whole page on stdout. No network, no files.
import fs from 'node:fs';
import './report-core.js';

const { doc, figs } = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(globalThis.RNKREPORT.page(doc, { fig: (n) => figs[n] || '' }));
