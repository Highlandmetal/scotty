/* Highland Inventor reader: a customer's .ipt turned into ACIS text for sat-reader.js, so it goes on to a STEP like any
   .sat (api/_lib/convert.js). Pure, no dependencies; inflate (zlib, sync) is handed in.

   An .ipt is an OLE compound file. Inventor keeps the part's finished solid in one of its segment streams (the "B..."
   ones): 16 bytes of header, two more, then zlib. Inflated, the solid is binary ACIS from Autodesk's ShapeManager
   ("ASM BinaryFile4"), the same records an Inventor .sat holds as text, tagged instead of spelled out. Translated here
   token for token: references, numbers, strings, "{ }" blocks and names as SAT writes them. Yes/no fields are written
   ~T and ~F: what they mean depends on the field ("reversed" for a sense, "F" for a bounded end of an interval), which
   sat-reader.js knows where it reads them. Only the model is kept; the history after it isn't needed. */

const SAB = /(ACIS|ASM) BinaryFile/;

/** The .ipt's bytes to ACIS text. Throws Error('not-ipt') or Error('no-solid'). */
export function iptToSat(bytes, inflate) {
  const streams = oleStreams(bytes);
  let best = null;
  for (const s of streams) {
    for (const data of candidates(s, inflate)) {
      const at = latin1(data, 0, Math.min(data.length, 1 << 20)).search(SAB);
      if (at < 0) continue;
      const sat = sabToSat(data.subarray(at));
      if (!best || sat.faces > best.faces) best = sat;
    }
  }
  if (!best || !best.faces) throw new Error('no-solid');
  return best.text;
}

// A stream as stored, and inflated from the first zlib header in its first bytes (a segment's).
function* candidates(s, inflate) {
  yield s;
  for (let i = 0; i < Math.min(64, s.length - 2); i++) {
    if (s[i] !== 0x78 || ((s[i] << 8) | s[i + 1]) % 31) continue;
    let out = null;
    try { out = inflate(s.subarray(i)); } catch { continue; }
    if (out && out.length) { yield out; return; }
  }
}

const latin1 = (u8, a, b) => { let s = ''; for (let i = a; i < b; i += 8192) s += String.fromCharCode.apply(null, u8.subarray(i, Math.min(b, i + 8192))); return s; };

// ---------- the OLE compound file: every stream's bytes ----------

const END = 0xfffffffa; // sector numbers at or above are markers (end of chain, free, FAT, DIFAT)
export function oleStreams(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (b.length < 512 || b[0] !== 0xd0 || b[1] !== 0xcf || b[2] !== 0x11 || b[3] !== 0xe0) throw new Error('not-ipt');
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  const u16 = (o) => dv.getUint16(o, true), u32 = (o) => dv.getUint32(o, true);
  const ss = 1 << u16(0x1e), mss = 1 << u16(0x20), cutoff = u32(0x38);
  const sector = (s) => { const o = (s + 1) * ss; if (o + ss > b.length) throw new Error('not-ipt'); return o; };
  const difat = [];
  for (let i = 0; i < 109; i++) { const v = u32(0x4c + i * 4); if (v < END) difat.push(v); }
  for (let d = u32(0x44), n = u32(0x48), g = 0; d < END && n-- > 0 && g++ < 1e5;) {
    const o = sector(d);
    for (let i = 0; i < ss / 4 - 1; i++) { const v = u32(o + i * 4); if (v < END) difat.push(v); }
    d = u32(o + ss - 4);
  }
  const fat = [];
  for (const s of difat) { const o = sector(s); for (let i = 0; i < ss / 4; i++) fat.push(u32(o + i * 4)); }
  const chain = (start) => { const out = []; for (let s = start, g = 0; s < END && g++ < fat.length + 1; s = fat[s]) out.push(s); return out; };
  const read = (start, size) => {
    const out = new Uint8Array(size); let k = 0;
    for (const s of chain(start)) { if (k >= size) break; const o = sector(s), n = Math.min(ss, size - k); out.set(b.subarray(o, o + n), k); k += n; }
    return out;
  };
  const dirChain = chain(u32(0x30)), dir = new Uint8Array(dirChain.length * ss);
  dirChain.forEach((s, i) => dir.set(b.subarray(sector(s), sector(s) + ss), i * ss));
  const dd = new DataView(dir.buffer);
  const ents = [];
  for (let o = 0; o + 128 <= dir.length; o += 128) {
    if (!dd.getUint16(o + 0x40, true)) continue;
    ents.push({ type: dir[o + 0x42], start: dd.getUint32(o + 0x74, true), size: dd.getUint32(o + 0x78, true) });
  }
  const root = ents.find((e) => e.type === 5);
  const mini = root ? read(root.start, root.size) : new Uint8Array(0);
  const minifat = [];
  for (const s of chain(u32(0x3c))) { const o = sector(s); for (let i = 0; i < ss / 4; i++) minifat.push(u32(o + i * 4)); }
  const readMini = (start, size) => {
    const out = new Uint8Array(size); let k = 0;
    for (let s = start, g = 0; s < END && k < size && g++ < minifat.length + 1; s = minifat[s]) {
      const n = Math.min(mss, size - k); out.set(mini.subarray(s * mss, s * mss + n), k); k += n;
    }
    return out;
  };
  return ents.filter((e) => e.type === 2 && e.size > 0 && e.size < b.length * 4).map((e) => (e.size < cutoff ? readMini(e.start, e.size) : read(e.start, e.size)));
}

// ---------- binary ACIS to text ----------

/** Binary ACIS (from its "ACIS BinaryFile" or "ASM BinaryFile4" header) to SAT text: { text, faces }. */
export function sabToSat(u8) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const head = latin1(u8, 0, 15);
  if (!/^(ACIS BinaryFile|ASM BinaryFile4)$/.test(head)) throw new Error('This binary ACIS (' + head + ') isn\'t read.');
  let p = 15;
  const int = () => { const v = dv.getInt32(p, true); p += 4; return v; };
  const dbl = () => { const v = dv.getFloat64(p, true); p += 8; return String(v); };
  const str = (n) => { const s = latin1(u8, p, p + n); p += n; return '@' + n + ' ' + s; };
  const lines = [[int(), int(), int(), int()].join(' ')];
  const top = [];
  // The product, ACIS version and date, then the unit (millimetres per model unit) and two tolerances, each tagged.
  while (top.length < 6 && p < u8.length) {
    const t = u8[p++];
    if (t === 0x07) top.push(str(u8[p++]));
    else if (t === 0x06) top.push(dbl());
    else throw new Error('A binary ACIS header that isn\'t read.');
  }
  lines.push(top.slice(0, 3).join(' '), top.slice(3).join(' '));
  let cur = [], subs = [], faces = 0;
  const word = (w) => { const name = subs.concat(w).join('-'); subs = []; return name; };
  while (p < u8.length) {
    const t = u8[p++];
    switch (t) {
      case 0x02: cur.push(String(dv.getInt8(p))); p += 1; break;
      case 0x03: cur.push(String(dv.getInt16(p, true))); p += 2; break;
      case 0x04: case 0x15: cur.push(String(int())); break; // a number, or an enumeration's value (0 open, 1 closed...)
      case 0x05: cur.push(String(dv.getFloat32(p, true))); p += 4; break;
      case 0x06: cur.push(dbl()); break;
      case 0x07: cur.push(str(u8[p++])); break;
      case 0x08: { const n = dv.getUint16(p, true); p += 2; cur.push(str(n)); break; }
      case 0x09: case 0x12: { const n = dv.getUint32(p, true); p += 4; cur.push(str(n)); break; }
      case 0x0a: cur.push('~T'); break;
      case 0x0b: cur.push('~F'); break;
      case 0x0c: cur.push('$' + int()); break;
      case 0x0d: {
        const n = u8[p], w = word(latin1(u8, p + 1, p + 1 + n)); p += 1 + n;
        if (!cur.length && /^(Begin|End)-of-/.test(w)) { lines.push('End-of-ASM-data'); return { text: lines.join('\n') + '\n', faces }; }
        cur.push(w);
        break;
      }
      case 0x0e: { const n = u8[p]; subs.push(latin1(u8, p + 1, p + 1 + n)); p += 1 + n; break; } // "cone" of cone-surface
      case 0x0f: cur.push('{'); break;
      case 0x10: cur.push('}'); break;
      case 0x11: if (cur[0] === 'face') faces++; lines.push(cur.join(' ') + ' #'); cur = []; break;
      case 0x13: case 0x14: cur.push(dbl(), dbl(), dbl()); break; // a position or a vector
      case 0x16: cur.push(dbl(), dbl()); break;
      default: throw new Error('A binary ACIS tag (' + t + ') that isn\'t read.');
    }
  }
  lines.push('End-of-ASM-data');
  return { text: lines.join('\n') + '\n', faces };
}
