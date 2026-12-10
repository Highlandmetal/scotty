// An Inventor .ipt built the way Inventor stores a part (the solid as binary ACIS, zlib-packed in a segment stream of an
// OLE compound file), from an ACIS text file: customer .ipt files are never kept as fixtures. From Highland's tests/ipt.test.mjs.
// node make_ipt.mjs in.sat out.ipt
import fs from 'node:fs'; import zlib from 'node:zlib';
// ---------- ACIS text to binary, as Inventor writes it ----------
const FALSE = new Set(['forward', 'forward_v', 'single', 'I', 'no_rotate', 'no_reflect', 'no_shear', 'false']);
const TRUE = new Set(['reversed', 'reverse_v', 'double', 'F', 'rotate', 'reflect', 'shear', 'true']);
const ENUM = { open: 0, closed: 1, periodic: 2, full: 0 };
function toSab(text) {
  const out = [], b = (...x) => out.push(...x);
  const i32 = (v) => { const a = Buffer.alloc(4); a.writeInt32LE(v); b(...a); };
  const f64 = (v) => { const a = Buffer.alloc(8); a.writeDoubleLE(v); b(...a); };
  const s8 = (tag, s) => b(tag, s.length, ...Buffer.from(s, 'latin1'));
  const lines = text.split('\n');
  b(...Buffer.from('ASM BinaryFile4', 'latin1'));
  lines[0].trim().split(/\s+/).map(Number).forEach(i32);
  // Line 2: counted strings ("30 Autodesk Translation Framework 20 ASM ..."), three of them.
  let l2 = lines[1].trim(); for (let k = 0; k < 3; k++) { const m = /^@?(\d+) /.exec(l2); const n = +m[1], s = l2.slice(m[0].length, m[0].length + n); s8(0x07, s); l2 = l2.slice(m[0].length + n).trim(); }
  lines[2].trim().split(/\s+/).map(Number).forEach((v) => { b(0x06); f64(v); });
  const body = lines.slice(3).join('\n');
  const toks = []; for (let i = 0; i < body.length;) {
    if (body.charCodeAt(i) <= 32) { i++; continue; }
    const m = /^@(\d+) /.exec(body.slice(i, i + 12));
    if (m) { toks.push({ s: body.slice(i + m[0].length, i + m[0].length + +m[1]) }); i += m[0].length + +m[1]; continue; }
    let j = i; while (j < body.length && body.charCodeAt(j) > 32) j++;
    toks.push(body.slice(i, j)); i = j;
  }
  let start = true;
  for (const t of toks) {
    if (typeof t === 'object') { s8(0x07, t.s); continue; }
    if (/^End-of-/.test(t)) break;
    const end = t.endsWith('#') && t.length > 1, w = end ? t.slice(0, -1) : t;
    if (w === '#') { b(0x11); start = true; continue; }
    if (start) { const p = w.split('-'); p.slice(0, -1).forEach((x) => s8(0x0e, x)); s8(0x0d, p[p.length - 1]); start = false; }
    else if (w[0] === '$') { b(0x0c); i32(+w.slice(1)); }
    else if (w === '{') b(0x0f); else if (w === '}') b(0x10);
    else if (TRUE.has(w)) b(0x0a); else if (FALSE.has(w)) b(0x0b);
    else if (w in ENUM) { b(0x15); i32(ENUM[w]); }
    else if (/^[-+]?\d+$/.test(w) && Math.abs(+w) < 2 ** 31) { b(0x04); i32(+w); }
    else if (/^[-+]?(\d|\.\d)/.test(w)) { b(0x06); f64(+w); }
    else s8(0x0d, w);
    if (end) { b(0x11); start = true; }
  }
  ['End', 'of', 'ASM'].forEach((x) => s8(0x0e, x)); s8(0x0d, 'data');
  return Buffer.from(out);
}

// ---------- an OLE compound file holding the streams (512-byte sectors, small ones in the mini stream) ----------
function ole(streams) {
  const SS = 512, MSS = 64, CUT = 4096, END = 0xfffffffe, FREE = 0xffffffff, FATSECT = 0xfffffffd;
  const pad = (u, n) => Buffer.concat([u, Buffer.alloc((n - (u.length % n)) % n)]);
  const small = streams.filter((s) => s.data.length < CUT), big = streams.filter((s) => s.data.length >= CUT);
  let mini = Buffer.alloc(0); const minifat = [];
  for (const s of small) { s.start = mini.length / MSS; const n = Math.ceil(s.data.length / MSS); for (let k = 0; k < n; k++) minifat.push(k === n - 1 ? END : s.start + k + 1); mini = Buffer.concat([mini, pad(s.data, MSS)]); }
  const dirN = Math.ceil((streams.length + 1) * 128 / SS), mfN = Math.max(1, Math.ceil(minifat.length * 4 / SS)), msN = Math.ceil(mini.length / SS) || 0;
  const bigN = big.map((s) => Math.ceil(s.data.length / SS)), dataN = dirN + mfN + msN + bigN.reduce((a, c) => a + c, 0);
  let fatN = 1; while (fatN * 128 < fatN + dataN) fatN++;
  const fat = new Array(fatN * 128).fill(FREE); let at = 0;
  const run = (n) => { const s = at; for (let k = 0; k < n; k++) fat[at + k] = k === n - 1 ? END : at + k + 1; at += n; return s; };
  for (let k = 0; k < fatN; k++) fat[at++] = FATSECT;
  const dirS = run(dirN), mfS = run(mfN), msS = msN ? run(msN) : END;
  big.forEach((s, k) => { s.start = run(bigN[k]); });
  const h = Buffer.alloc(SS, 0); Buffer.from('d0cf11e0a1b11ae1', 'hex').copy(h);
  h.writeUInt16LE(0x3e, 0x18); h.writeUInt16LE(3, 0x1a); h.writeUInt16LE(0xfffe, 0x1c); h.writeUInt16LE(9, 0x1e); h.writeUInt16LE(6, 0x20);
  h.writeUInt32LE(fatN, 0x2c); h.writeUInt32LE(dirS, 0x30); h.writeUInt32LE(CUT, 0x38); h.writeUInt32LE(mfS, 0x3c); h.writeUInt32LE(mfN, 0x40); h.writeUInt32LE(END, 0x44);
  for (let k = 0; k < 109; k++) h.writeUInt32LE(k < fatN ? k : FREE, 0x4c + k * 4);
  const dir = Buffer.alloc(dirN * SS);
  const entry = (i, name, type, start, size) => { const o = i * 128; Buffer.from(name + '\0', 'utf16le').copy(dir, o); dir.writeUInt16LE((name.length + 1) * 2, o + 0x40); dir[o + 0x42] = type; dir.writeUInt32LE(FREE, o + 0x44); dir.writeUInt32LE(i < streams.length ? i + 1 : FREE, o + 0x48); dir.writeUInt32LE(FREE, o + 0x4c); dir.writeUInt32LE(start, o + 0x74); dir.writeUInt32LE(size, o + 0x78); };
  entry(0, 'Root Entry', 5, msS, mini.length); dir.writeUInt32LE(FREE, 0x48); dir.writeUInt32LE(1, 0x4c);
  streams.forEach((s, k) => entry(k + 1, s.name, 2, s.start, s.data.length));
  const fatB = Buffer.alloc(fatN * SS); fat.forEach((v, k) => fatB.writeUInt32LE(v >>> 0, k * 4));
  const mfB = Buffer.alloc(mfN * SS, 0xff); minifat.forEach((v, k) => mfB.writeUInt32LE(v >>> 0, k * 4));
  return Buffer.concat([h, fatB, dir, mfB, pad(mini, SS), ...big.map((s) => pad(s.data, SS))]);
}
const segment = (sab) => Buffer.concat([Buffer.from('9ec22ba4d411e80160002db3ee29fbb0', 'hex'), Buffer.from([4, 1]), zlib.deflateSync(sab)]);

const sab = toSab(fs.readFileSync(process.argv[2], 'latin1'));
const empty = Buffer.concat([Buffer.from('ASM BinaryFile4', 'latin1'), Buffer.alloc(16), Buffer.from([0x07, 1, 0x41, 0x07, 1, 0x42, 0x07, 1, 0x43, 0x06]), Buffer.alloc(8), Buffer.from([0x06]), Buffer.alloc(8), Buffer.from([0x06]), Buffer.alloc(8), Buffer.from([0x0e, 5]), Buffer.from('Begin'), Buffer.from([0x0e, 2]), Buffer.from('of'), Buffer.from([0x0d, 3]), Buffer.from('ASM')]);
const ipt = ole([{ name: 'RSeDb', data: Buffer.alloc(300, 7) }, { name: 'Bhistory', data: segment(empty) }, { name: 'Bsolid', data: segment(sab) }]);
fs.writeFileSync(process.argv[3], ipt);
