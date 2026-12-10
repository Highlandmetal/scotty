// Bundles app.js (three.js and the MCP Apps bridge) into one self-contained page: ../scotty/viewer.html.
import fs from 'node:fs';
import { build } from 'esbuild';

const r = await build({ entryPoints: ['app.js'], bundle: true, minify: true, format: 'esm', target: 'es2022', write: false,
  legalComments: 'eof' });
const js = r.outputFiles[0].text.replace(/<\/script/gi, '<\\/script');
const html = fs.readFileSync('index.html', 'utf8').replace('<script>/*APP*/</script>', () => `<script type="module">${js}</script>`);
fs.writeFileSync('../scotty/viewer.html', html);
console.log(`../scotty/viewer.html: ${(html.length / 1024).toFixed(0)} KB`);
