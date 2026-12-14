/* A simulation report drawn from data: one function, the same in the dashboard's Documents page (docs.js), in the file
   a customer downloads, and in Scotty on a computer with no network (it runs this under Node). Nothing here reads the
   page, the network or the clock: a report is its run's frozen data, the customer's draft (content) and their look
   (brand), and it comes out as HTML with its own CSS, every rule under .rp.

   RNKREPORT.body(doc, opts)   the <article class="rp">   doc: { seq, run_at, data, content, brand, shown, issued_at }
   RNKREPORT.css(brand)        its CSS                    opts.fig(name): a figure's address (default: its name)
   RNKREPORT.page(doc, opts)   a whole page that stands alone (figures as the addresses opts.fig gives: data: ones to carry them)
   The numbers come from doc.data and are never the customer's to edit; the server cleans content and brand
   (api/_lib/reports.js: its SECTIONS is this list's ids). */
(function (G) {
  var SECTIONS = [['summary', 'Summary'], ['model', 'Model'], ['setup', 'Setup'], ['results', 'Results'], ['figures', 'Figures'], ['findings', 'Findings'],
    ['method', 'Method'], ['conclusions', 'Conclusions'], ['notes', 'Notes'], ['record', 'Run record'], ['signoff', 'Sign-off']];
  var FONTS = {
    sans: ['Sans', 'system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif'],
    serif: ['Serif', 'Georgia, "Times New Roman", Times, serif'],
    mono: ['Mono', 'ui-monospace, "SF Mono", Menlo, Consolas, monospace'],
  };
  var NOTE = 'Scotty’s results support an engineer’s decision; they do not replace one.';   // as Scotty's run records say
  var PARAMS = { speed_ms: ['Air speed', 'm/s'], alpha_deg: ['Angle of attack', '°'], beta_deg: ['Sideslip', '°'], mesh: ['Mesh', ''], forward: ['Front of the model', ''], up: ['Top of the model', ''] };

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function cssStr(s) { return '"' + String(s == null ? '' : s).replace(/[\\"\n\r<]/g, ' ') + '"'; }
  function fmt(v, unit) {
    var n = Number(v), s = Number.isInteger(n) ? n.toLocaleString('en-CA') : n.toLocaleString('en-CA', { maximumSignificantDigits: 4 });
    return s + (unit ? (unit === '%' || unit === '°' ? '' : ' ') + unit : '');
  }
  function day(d) { var t = new Date(d); return isNaN(t) ? '' : t.toLocaleDateString('en-CA', { year: 'numeric', month: 'long', day: 'numeric' }); }
  function dayTime(d) { var t = new Date(d); return isNaN(t) ? '' : day(t) + ', ' + t.toLocaleTimeString('en-CA', { hour: '2-digit', minute: '2-digit', timeZoneName: 'short' }); }
  function paras(s) { return String(s || '').split(/\n\s*\n/).map(function (p) { return p.trim(); }).filter(Boolean).map(function (p) { return '<p>' + esc(p).replace(/\n/g, '<br>') + '</p>'; }).join(''); }
  function kindName(d) { return String((d && (d.kind_label || d.kind)) || 'Simulation').replace(/\s*\([^)]*\)\s*$/, ''); }
  function axis(v) { if (!Array.isArray(v)) return String(v); var i = v.findIndex(function (x) { return x !== 0; }); return i < 0 ? '' : (v[i] > 0 ? '+' : '-') + 'xyz'[i]; }

  function brand(b) {
    b = b || {};
    return { company: b.company || '', lines: b.lines || '', accent: /^#[0-9a-f]{6}$/i.test(b.accent || '') ? b.accent : '', font: FONTS[b.font] ? b.font : 'sans', page: b.page === 'dark' ? 'dark' : 'light',
      paper: b.paper === 'a4' ? 'a4' : 'letter', prefix: b.prefix || '', prepared: b.prepared || '', checked: b.checked || '', approved: b.approved || '', footer: b.footer || '', disclaimer: b.disclaimer || '',
      logo: /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(b.logo || '') ? b.logo : '' };
  }
  /** The draft with every gap filled: all the sections in an order, a title, the three texts. */
  function content(c, doc) {
    c = c || {};
    var ids = SECTIONS.map(function (s) { return s[0]; }), d = (doc && doc.data) || {};
    var order = (c.order || []).filter(function (x, i, a) { return ids.indexOf(x) >= 0 && a.indexOf(x) === i; });
    var t = c.text || {};
    return { title: c.title || kindName(d) + ' report: ' + (d.name || 'untitled run'), order: order.concat(ids.filter(function (x) { return order.indexOf(x) < 0; })),
      off: (c.off || []).filter(function (x) { return ids.indexOf(x) >= 0; }), figs_off: c.figs_off || [], text: { summary: t.summary || '', conclusions: t.conclusions || '', notes: t.notes || '' } };
  }
  /** 1 is A, 26 is Z, 27 is AA. */
  function revName(n) { var s = ''; for (n = Math.floor(n); n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + (n - 1) % 26) + s; return s; }
  /** The document's number: the look's prefix, the year of the run, and the customer's count. */
  function number(b, doc) { var y = new Date(doc.run_at).getFullYear(); return (b && b.prefix ? b.prefix + '-' : '') + (isNaN(y) ? '' : y + '-') + String(doc.seq || 0).padStart(4, '0'); }
  function revWords(doc) { return doc.shown ? 'Rev ' + revName(doc.shown) : 'Draft'; }

  function table(rows) { rows = rows.filter(function (r) { return r && r[1] !== '' && r[1] != null; }); return rows.length ? '<table class="rp-t">' + rows.map(function (r) { return '<tr><th>' + esc(r[0]) + '</th><td' + (r[2] ? ' class="rp-m"' : '') + '>' + esc(r[1]) + '</td></tr>'; }).join('') + '</table>' : ''; }

  /** Numbers named "Drag, body 1", "Drag, body 2" with one unit are one chart; the rest are the table. */
  function split(numbers) {
    var groups = {}, rest = [];
    numbers.forEach(function (n) { var m = /^(.+?), (.+)$/.exec(n.label), k = m && m[1] + '|' + (n.unit || ''); if (m) (groups[k] = groups[k] || { title: m[1], unit: n.unit || '', rows: [] }).rows.push({ label: m[2], value: Number(n.value) }); });
    var charts = Object.keys(groups).map(function (k) { return groups[k]; }).filter(function (g) { return g.rows.length > 1; }), used = charts.map(function (g) { return g.title + '|' + g.unit; });
    numbers.forEach(function (n) { var m = /^(.+?), (.+)$/.exec(n.label); if (!m || used.indexOf(m[1] + '|' + (n.unit || '')) < 0) rest.push(n); });
    return { charts: charts, rest: rest };
  }
  function bars(g, i) {
    var top = g.rows.reduce(function (s, r) { return Math.max(s, Math.abs(r.value)); }, 0) || 1, H = 30, h = g.rows.length * H + 8;
    return '<figure class="rp-chart"><figcaption>' + esc(g.title) + (g.unit ? ', ' + esc(g.unit) : '') + '</figcaption><svg viewBox="0 0 640 ' + h + '" role="img" aria-label="' + esc(g.title) + ' by part">' +
      '<defs><linearGradient id="rpg' + i + '" x1="0" x2="1" y1="0" y2="0"><stop offset="0" style="stop-color:var(--rp-accent);stop-opacity:.45"/><stop offset="1" style="stop-color:var(--rp-accent)"/></linearGradient></defs>' +
      g.rows.map(function (r, k) {
        var w = Math.max(2, Math.abs(r.value) / top * 330), y = k * H + 6;
        return '<text x="0" y="' + (y + 14) + '" class="rp-cl">' + esc(r.label.length > 26 ? r.label.slice(0, 25) + '…' : r.label) + '</text><rect x="190" y="' + y + '" width="' + w.toFixed(1) + '" height="18" rx="3" fill="url(#rpg' + i + ')"/>' +
          '<text x="' + (198 + w).toFixed(1) + '" y="' + (y + 14) + '" class="rp-cv">' + esc(fmt(r.value, g.unit)) + '</text>';
      }).join('') + '</svg></figure>';
  }

  // Each section's inside, or '' when the run has nothing for it: an empty section isn't printed, and the rest keep their numbers.
  var DRAW = {
    summary: function (doc, c) {
      var d = doc.data, lead = d.numbers.slice(0, 3).map(function (n) { return n.label + ' ' + fmt(n.value, n.unit); }).join(', ');
      return paras(c.text.summary) || '<p>' + esc(kindName(d)) + ' of ' + esc(d.name || 'the model') + (doc.run_at ? ', run on ' + esc(day(doc.run_at)) : '') + '.' + (lead ? ' ' + esc(lead) + '.' : '') + '</p>';
    },
    model: function (doc) {
      var d = doc.data, m = (d.setup && d.setup.model) || {};
      return table([['Name', d.name], ['File type', m.type ? String(m.type).toUpperCase() : ''], ['Size', m.size_mm ? m.size_mm.map(function (x) { return fmt(x); }).join(' × ') + ' mm' : ''],
        ['Solids', m.bodies ? fmt(m.bodies) : ''], ['File SHA-256', m.sha256, 1]]);
    },
    setup: function (doc) {
      var d = doc.data, p = (d.setup && d.setup.params) || {};
      return table(Object.keys(p).map(function (k) {
        var w = PARAMS[k] || [k.replace(/_/g, ' '), ''], v = p[k];
        return [w[0], typeof v === 'number' ? fmt(v, w[1]) : Array.isArray(v) ? axis(v) : String(v)];
      }).concat([['Computer', d.machine]]));
    },
    results: function (doc) {
      var s = split(doc.data.numbers || []);
      return table(s.rest.map(function (n) { return [n.label, fmt(n.value, n.unit)]; })) + s.charts.map(bars).join('');
    },
    figures: function (doc, c, opts) {
      return (doc.data.figures || []).filter(function (n) { return c.figs_off.indexOf(n) < 0; }).map(function (n, i) {
        var words = n.replace(/\.png$/i, '').replace(/[-_]+/g, ' ');
        return '<figure class="rp-fig"><img src="' + esc(opts.fig ? opts.fig(n) : n) + '" alt="' + esc(words) + '"><figcaption>Figure ' + (i + 1) + '. ' + esc(words.charAt(0).toUpperCase() + words.slice(1)) + '</figcaption></figure>';
      }).join('');
    },
    findings: function (doc) {
      var f = doc.data.findings || [];
      return f.length ? '<ul>' + f.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : '<p>The run raised no findings.</p>';
    },
    method: function (doc) {
      var n = doc.data.notes || [];
      return (n.length ? '<ul>' + n.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : '') +
        '<p>Run with Scotty, Highland’s open-source engineering plug-in. How each of its tools is checked against published cases is written up at highlandmetal.ca/wiki.</p>';
    },
    conclusions: function (doc, c) { return paras(c.text.conclusions); },
    notes: function (doc, c) { return paras(c.text.notes); },
    record: function (doc, c, opts, b) {
      var d = doc.data, r = d.record || {};
      return table([['Run', r.run_id || r.record, 1], ['Started', d.started_at ? dayTime(d.started_at) : ''], ['Finished', d.ended_at ? dayTime(d.ended_at) : ''], ['Scotty version', r.scotty ? String(r.scotty).slice(0, 12) : '', 1],
        ['Scotty code SHA-256', r.code_sha256, 1], ['Input file SHA-256', d.setup && d.setup.model && d.setup.model.sha256, 1], [r.local ? 'Result SHA-256' : 'Result archive SHA-256', r.result_sha256, 1]]) +
        (r.local ? '<p class="rp-fine">Run on the author’s own computer, from Scotty’s run record there. Highland did not run or check it.</p>' : '') +
        '<p class="rp-fine">' + esc(NOTE) + '</p>' + (b.disclaimer ? '<p class="rp-fine">' + esc(b.disclaimer) + '</p>' : '');
    },
    signoff: function (doc, c, opts, b) {
      return '<div class="rp-sign">' + [['Prepared by', b.prepared], ['Checked by', b.checked], ['Approved by', b.approved]].map(function (p) {
        return '<div><small>' + p[0] + '</small><b>' + (esc(p[1]) || '&nbsp;') + '</b><span>Signature</span><span>Date</span></div>';
      }).join('') + '</div>';
    },
  };

  function body(doc, opts) {
    opts = opts || {};
    var b = brand(doc.brand), c = content(doc.content, doc), d = doc.data || {}, n = 0, no = number(b, doc);
    var titles = {}; SECTIONS.forEach(function (s) { titles[s[0]] = s[1]; });
    var secs = c.order.filter(function (id) { return c.off.indexOf(id) < 0; }).map(function (id) {
      var inner = DRAW[id](doc, c, opts, b);
      return inner ? '<section class="rp-s rp-' + id + '"><h2><i>' + (++n) + '</i>' + titles[id] + '</h2>' + inner + '</section>' : '';
    }).join('');
    var meta = [['Document', no], ['Revision', revWords(doc)], ['Run', doc.run_at ? dayTime(doc.run_at) : ''], doc.shown ? ['Issued', day(doc.issued_at)] : ['Status', 'Not issued']];
    return '<article class="rp rp-' + b.page + ' rp-' + b.paper + '" style="--rp-font:' + esc(FONTS[b.font][1]) + (b.accent ? ';--rp-accent:' + b.accent : '') + '">' +
      '<header class="rp-head">' + (b.logo ? '<img class="rp-logo" src="' + b.logo + '" alt="' + esc(b.company || 'Logo') + '">' : '<span></span>') +
        '<div class="rp-co">' + (b.company ? '<b>' + esc(b.company) + '</b>' : '') + (b.lines ? '<span>' + esc(b.lines).replace(/\n/g, '<br>') + '</span>' : '') + '</div></header>' +
      '<div class="rp-title"><small>' + esc(kindName(d)) + ' · simulation report</small><h1>' + esc(c.title) + '</h1>' +
        '<dl>' + meta.map(function (m) { return '<div><dt>' + m[0] + '</dt><dd>' + esc(m[1]) + '</dd></div>'; }).join('') + '</dl></div>' +
      secs +
      '<footer class="rp-foot"><span>' + esc(b.footer || b.company) + '</span><span>' + esc(no) + ' · ' + esc(revWords(doc)) + '</span></footer></article>';
  }

  function css(br) {
    var b = brand(br);
    return '.rp{--rp-ink:#16181c;--rp-dim:#5d636b;--rp-rule:#e2e4e8;--rp-bg:#fff;--rp-accent:var(--rp-ink);box-sizing:border-box;max-width:816px;margin:0 auto;padding:56px 60px;background:var(--rp-bg);color:var(--rp-ink);' +
        'font:15px/1.55 var(--rp-font);text-align:left;-webkit-print-color-adjust:exact;print-color-adjust:exact}' +
      '.rp.rp-a4{max-width:794px}.rp.rp-dark{--rp-ink:#eceef1;--rp-dim:#9aa1ab;--rp-rule:#2a2e35;--rp-bg:#101216}' +
      '.rp *{box-sizing:border-box}.rp p,.rp ul,.rp h1,.rp h2,.rp dl,.rp dd,.rp figure{margin:0;padding:0}.rp p+p{margin-top:10px}.rp ul{padding-left:20px;list-style:disc}.rp li{margin:5px 0}' +
      '.rp-head{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;padding-bottom:18px;border-bottom:2px solid var(--rp-accent)}' +
      '.rp-logo{max-height:52px;max-width:220px;object-fit:contain}.rp-co{text-align:right;font-size:12.5px;line-height:1.45;color:var(--rp-dim)}.rp-co b{display:block;font-size:14px;color:var(--rp-ink)}' +
      '.rp-title{padding:30px 0 6px}.rp-title small{font-size:11.5px;letter-spacing:.09em;text-transform:uppercase;color:var(--rp-accent)}.rp-title h1{font-size:27px;line-height:1.2;font-weight:600;margin:6px 0 20px;overflow-wrap:anywhere}' +
      '.rp-title dl{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;padding:14px 0;border-top:1px solid var(--rp-rule);border-bottom:1px solid var(--rp-rule)}' +
      '.rp-title dt{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--rp-dim)}.rp-title dd{font-size:13.5px;font-variant-numeric:tabular-nums}' +
      '.rp-s{padding-top:26px}.rp-s h2{font-size:16px;font-weight:600;margin-bottom:10px;break-after:avoid}.rp-s h2 i{font-style:normal;color:var(--rp-accent);margin-right:10px;font-variant-numeric:tabular-nums}' +
      '.rp-t{width:100%;border-collapse:collapse}.rp-t tr{break-inside:avoid}.rp-t th,.rp-t td{text-align:left;vertical-align:top;padding:7px 0;border-top:1px solid var(--rp-rule);font-weight:400}.rp-t tr:first-child th,.rp-t tr:first-child td{border-top:0}' +
      '.rp-t th{width:42%;color:var(--rp-dim);padding-right:16px}.rp-t td{font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.rp-m{font:12px/1.6 ui-monospace,"SF Mono",Menlo,Consolas,monospace}' +
      '.rp .rp-chart{margin-top:18px;break-inside:avoid}.rp-chart figcaption,.rp-fig figcaption{font-size:12.5px;color:var(--rp-dim);margin-bottom:6px}.rp-chart svg{display:block;width:100%;height:auto}' +
      '.rp-cl{font:12.5px var(--rp-font);fill:var(--rp-dim)}.rp-cv{font:12.5px var(--rp-font);fill:var(--rp-ink)}' +
      '.rp-fig{break-inside:avoid}.rp .rp-fig+.rp-fig{margin-top:18px}.rp-fig img{display:block;max-width:100%;height:auto;border:1px solid var(--rp-rule);border-radius:4px}.rp-fig figcaption{margin:6px 0 0}' +
      '.rp .rp-fine{font-size:12.5px;color:var(--rp-dim);margin-top:10px}' +
      '.rp-sign{display:grid;grid-template-columns:repeat(3,1fr);gap:22px;break-inside:avoid}.rp-sign small{display:block;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--rp-dim)}' +
      '.rp-sign b{display:block;font-weight:500;min-height:22px}.rp-sign span{display:block;margin-top:30px;padding-top:5px;border-top:1px solid var(--rp-ink);font-size:11.5px;color:var(--rp-dim)}' +
      '.rp-foot{display:flex;justify-content:space-between;gap:20px;break-before:avoid;margin-top:38px;padding-top:12px;border-top:1px solid var(--rp-rule);font-size:11.5px;color:var(--rp-dim)}' +
      '@media (max-width:640px){.rp{padding:28px 20px}.rp-title dl{grid-template-columns:repeat(2,1fr)}.rp-sign{grid-template-columns:1fr}}' +
      // A dark page prints to the paper's edge (no margin: the browser can't colour one), its padding kept on every sheet.
      '@page{size:' + (b.paper === 'a4' ? 'A4' : 'letter') + ';margin:' + (b.page === 'dark' ? '0' : '16mm 15mm 18mm;@bottom-right{content:counter(page) " / " counter(pages);font:9pt sans-serif;color:#777}') + '}' +
      '@media print{.rp{max-width:none;margin:0;padding:' + (b.page === 'dark' ? '16mm 15mm;-webkit-box-decoration-break:clone;box-decoration-break:clone' : '0') + '}.rp-title dl{grid-template-columns:repeat(4,1fr)}.rp-sign{grid-template-columns:repeat(3,1fr)}}';
  }

  function page(doc, opts) {
    var b = brand(doc.brand), c = content(doc.content, doc);
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>' + esc(number(b, doc) + ' ' + c.title) + '</title>' +
      '<style>body{margin:0;padding:24px 0;background:' + (b.page === 'dark' ? '#05060a' : '#eceef0') + '}@media print{body{padding:0;background:' + (b.page === 'dark' ? '#101216' : 'none') + '}}' + css(b) + '</style></head><body>' + body(doc, opts) + '</body></html>';
  }

  G.RNKREPORT = { SECTIONS: SECTIONS, FONTS: FONTS, brand: brand, content: content, revName: revName, number: number, kindName: kindName, body: body, css: css, page: page, esc: esc };
})(typeof globalThis !== 'undefined' ? globalThis : this);
