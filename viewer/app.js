// Scotty's 3D viewer: an MCP Apps view (ui://scotty/viewer). The host hands it the tool's result; the payload rides in
// the result's _meta["scotty/view"] (scotty/view.py). Black, orbit, zoom, fit, results painted per vertex.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

const $ = (id) => document.getElementById(id);
const KEY = 'scotty/view';

// ------------------------------------------------------------------------------------------------ scene
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setClearColor(0x000000, 1);
$('view').appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 1e6);
camera.up.set(0, 0, 1);                                    // CAD: z up
scene.add(camera);
scene.add(new THREE.HemisphereLight(0xffffff, 0x303030, 1.6));
const key = new THREE.DirectionalLight(0xffffff, 1.8);
key.position.set(1, 1.5, 2);
camera.add(key);                                           // the light follows the eye
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
let mesh = null, model = null, field = 0;

function resize() {
  const w = $('view').clientWidth, h = $('view').clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / Math.max(h, 1);
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe($('view'));
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });

function fit() {
  if (!mesh) return;
  const s = mesh.geometry.boundingSphere, r = Math.max(s.radius, 1e-6);
  const d = r / Math.sin((camera.fov * Math.PI) / 360) * 0.9;
  camera.position.copy(s.center).add(new THREE.Vector3(1, -1.4, 0.9).normalize().multiplyScalar(d));
  camera.near = d / 100; camera.far = d * 100;
  camera.updateProjectionMatrix();
  controls.target.copy(s.center);
  controls.update();
}

// ------------------------------------------------------------------------------------------------ colours
// viridis for one-sided fields, a blue-white-red for signed ones (pressure): both read on black
const VIRIDIS = [[0.267, 0.005, 0.329], [0.283, 0.141, 0.458], [0.254, 0.265, 0.530], [0.207, 0.372, 0.553], [0.164, 0.471, 0.558],
  [0.128, 0.567, 0.551], [0.135, 0.659, 0.518], [0.267, 0.749, 0.441], [0.478, 0.821, 0.318], [0.741, 0.873, 0.150], [0.993, 0.906, 0.144]];
const DIVERGE = [[0.23, 0.30, 0.75], [0.55, 0.69, 1.0], [0.87, 0.87, 0.87], [0.96, 0.6, 0.48], [0.71, 0.02, 0.15]];
const lut = (stops, t) => {
  t = Math.min(1, Math.max(0, t)) * (stops.length - 1);
  const i = Math.min(Math.floor(t), stops.length - 2), f = t - i;
  return stops[i].map((a, k) => a + (stops[i + 1][k] - a) * f);
};
const signed = (f) => f.min < 0 && f.max > 0;
const scale = (f) => signed(f) ? ((v) => 0.5 + 0.5 * v / Math.max(-f.min, f.max)) : ((v) => (v - f.min) / ((f.max - f.min) || 1));

function bytes(b64) {
  const s = atob(b64), a = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
  return a.buffer;
}
const fmt = (v) => {
  if (typeof v !== 'number') return String(v);
  const a = Math.abs(v);
  return a !== 0 && (a < 1e-3 || a >= 1e6) ? v.toExponential(2) : String(Math.round(v * 1000) / 1000);
};

function paint() {
  const f = model.fields[field];
  const col = new Float32Array(model.vertices * 3);
  if (!f) {
    col.fill(0.72);
    $('legend').hidden = true;
  } else {
    const stops = signed(f) ? DIVERGE : VIRIDIS, at = scale(f);
    for (let i = 0; i < f.data.length; i++) col.set(lut(stops, at(f.data[i])), i * 3);
    $('legend').hidden = false;
    $('fname').textContent = f.name + (f.unit ? ` (${f.unit})` : '');
    $('fmin').textContent = fmt(f.min);
    $('fmax').textContent = fmt(f.max);
    $('bar').style.background = `linear-gradient(90deg, ${Array.from({ length: 11 }, (_, k) => {
      const c = lut(stops, k / 10).map((x) => Math.round(x * 255));
      return `rgb(${c})`;
    }).join(',')})`;
  }
  mesh.geometry.setAttribute('color', new THREE.BufferAttribute(col, 3));
  for (const [i, b] of [...$('fields').children].entries()) b.classList.toggle('on', i === field);
}

// ------------------------------------------------------------------------------------------------ the payload
function show(p) {
  model = p;
  const q = new Uint16Array(bytes(p.positions)), pos = new Float32Array(q.length);
  for (let i = 0; i < q.length; i++) pos[i] = p.lo[i % 3] + (q[i] / 65535) * (p.hi[i % 3] - p.lo[i % 3]);
  const idx = p.index_bytes === 4 ? new Uint32Array(bytes(p.indices)) : new Uint16Array(bytes(p.indices));
  for (const f of p.fields) f.data = new Float32Array(bytes(f.values));
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  g.computeBoundingSphere();
  if (mesh) { scene.remove(mesh); mesh.geometry.dispose(); }
  mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 0.55, metalness: 0.05,
    side: THREE.DoubleSide }));
  scene.add(mesh);
  field = 0;
  $('title').textContent = p.title || '';
  $('numbers').replaceChildren(...Object.entries(p.numbers || {}).map(([k, v]) => {
    const d = document.createElement('div');
    d.textContent = `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.map(fmt).join(' x ') : fmt(v)}`;
    return d;
  }));
  $('fields').replaceChildren(...(p.fields.length > 1 ? p.fields : []).map((f, i) => {
    const b = document.createElement('button');
    b.textContent = f.name;
    b.onclick = () => { field = i; paint(); };
    return b;
  }));
  $('note').textContent = p.triangles < p.source_triangles ? `${p.triangles.toLocaleString()} of ${p.source_triangles.toLocaleString()} triangles` : '';
  paint();
  fit();
  $('wait').hidden = true;
}

// A run still going: its stage, and a button that asks the status tool again through the host.
function waiting(p) {
  $('wait').hidden = false;
  $('stage').textContent = p.message || 'Running';
  $('again').hidden = !p.refresh;
  $('again').onclick = async () => {
    $('again').disabled = true;
    try { take(await app.callServerTool({ name: p.refresh.tool, arguments: p.refresh.arguments })); }
    catch (e) { $('stage').textContent = String(e.message || e); }
    finally { $('again').disabled = false; }
  };
}

function take(result) {
  const p = (result && result._meta && result._meta[KEY]) || (result && result.structuredContent && result.structuredContent[KEY]);
  if (!p) { if (!model) waiting({ message: 'Nothing to show for this result.' }); return; }
  if (p.positions) show(p); else waiting(p);
}

// ------------------------------------------------------------------------------------------------ the host
// MCP Apps by hand (the spec's JSON-RPC over postMessage): the official bridge package bundles to 600 KB.
const VERSION = '2026-01-26';
let next = 1;
const pending = new Map();
const send = (m) => window.parent.postMessage({ jsonrpc: '2.0', ...m }, '*');
const request = (method, params) => new Promise((ok, no) => {
  const id = next++;
  pending.set(id, { ok, no });
  send({ id, method, params });
});
const app = {
  callServerTool: (p) => request('tools/call', p),
  requestDisplayMode: (p) => request('ui/request-display-mode', p),
};
window.addEventListener('message', (e) => {
  const m = e.data;
  if (e.source !== window.parent || !m || m.jsonrpc !== '2.0') return;
  if (m.id !== undefined && !m.method) {                   // an answer to one of ours
    const p = pending.get(m.id);
    pending.delete(m.id);
    if (p) m.error ? p.no(new Error(m.error.message || 'the host refused')) : p.ok(m.result);
  } else if (m.method === 'ui/notifications/tool-result') take(m.params);
  else if (m.method === 'ui/notifications/host-context-changed') context(m.params || {});
  else if (m.id !== undefined) send({ id: m.id, result: {} });   // ping, ui/resource-teardown
});

function context(c) {
  if (c.displayMode) document.body.dataset.mode = c.displayMode;
  if (c.availableDisplayModes) $('full').hidden = !c.availableDisplayModes.includes('fullscreen');
}

$('fit').onclick = fit;
window.addEventListener('keydown', (e) => { if (e.key === 'f') fit(); });
$('full').onclick = async () => {
  const r = await app.requestDisplayMode({ mode: document.body.dataset.mode === 'fullscreen' ? 'inline' : 'fullscreen' });
  document.body.dataset.mode = r.mode;
  send({ method: 'ui/notifications/size-changed', params: { width: document.body.scrollWidth, height: document.body.scrollHeight } });
};
const init = await request('ui/initialize', { appInfo: { name: 'scotty-viewer', version: '1.0.0' },
  appCapabilities: { availableDisplayModes: ['inline', 'fullscreen'] }, protocolVersion: VERSION });
context((init && init.hostContext) || {});
send({ method: 'ui/notifications/initialized', params: {} });
send({ method: 'ui/notifications/size-changed', params: { width: document.body.scrollWidth, height: document.body.scrollHeight } });
if (window.openai && window.openai.toolResponseMetadata) take({ _meta: window.openai.toolResponseMetadata });   // ChatGPT, if it sent the result first
