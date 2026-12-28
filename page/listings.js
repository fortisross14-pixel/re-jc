// Listing maths, shared by the page and tests/listings.test.js. No page access here.
// A listing: a address, z ZIP, p price, s sq ft, b beds, h baths, f monthly fee,
// l listed date, d days listed, u link, log [[date, price], ...], seen date.
const Listings = (() => {
  const median = v => { const s = v.slice().sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
  const num = t => { const v = parseFloat(String(t ?? '').replace(/[$,\s]/g, '')); return v > 0 && isFinite(v) ? v : null; };
  const zip = t => { const m = String(t ?? '').match(/\d{4,5}/); return m ? m[0].padStart(5, '0') : ''; };
  const link = t => /^https?:\/\//i.test(String(t ?? '').trim()) ? String(t).trim() : null;
  const days = (from, to) => Math.round((Date.parse(to) - Date.parse(from)) / 864e5);
  // The same home written two ways must match: "1 Main St #4B" and "1 Main Street, Unit 4b".
  const key = x => (x.a || '').toLowerCase().replace(/\b(apartment|apt|unit|suite|ste|no)\b\.?|#/g, ' ')
    .replace(/\bstreet\b/g, 'st').replace(/\bavenue\b/g, 'ave').replace(/\bboulevard\b/g, 'blvd').replace(/\bdrive\b/g, 'dr').replace(/\broad\b/g, 'rd').replace(/\bplace\b/g, 'pl')
    .replace(/[^a-z0-9]+/g, ' ').trim() + '|' + x.z;

  function rows(text) {
    const out = []; let row = [], cell = '', quoted = false;
    text = text.replace(/^\ufeff/, '');
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) { if (c === '"') { if (text[i + 1] === '"') { cell += c; i++; } else quoted = false; } else cell += c; }
      else if (c === '"') quoted = true;
      else if (c === ',') { row.push(cell); cell = ''; }
      else if (c === '\n') { row.push(cell.replace(/\r$/, '')); out.push(row); row = []; cell = ''; }
      else cell += c;
    }
    if (cell || row.length) { row.push(cell); out.push(row); }
    return out.filter(r => r.some(c => c.trim()));
  }

  const NAMES = {
    a: ['address', 'street address', 'street'], unit: ['unit', 'unit number'], z: ['zip or postal code', 'zip', 'zip code', 'zipcode', 'postal code'],
    p: ['price', 'list price', 'asking price'], s: ['square feet', 'sqft', 'sq ft', 'square footage', 'living area'], b: ['beds', 'bedrooms'], h: ['baths', 'bathrooms'],
    f: ['hoa/month', 'hoa', 'hoa fee', 'monthly fee'], d: ['days on market', 'dom'], u: ['url', 'link'], sold: ['sold date'], status: ['status'], type: ['property type'], was: ['original price'],
  };
  function fromCSV(text, today) {
    const [head = [], ...body] = rows(text), at = {};
    head.forEach((h, i) => { const n = h.trim().toLowerCase(); for (const k in NAMES) if (at[k] == null && (NAMES[k].includes(n) || k === 'u' && n.startsWith('url'))) at[k] = i; });
    if (at.a == null || at.p == null || at.z == null) return { error: 'This file needs columns for address, price and ZIP.' };
    const items = []; let skipped = 0;
    for (const r of body) {
      const g = k => at[k] == null ? '' : (r[at[k]] ?? '').trim(), p = num(g('p')), z = zip(g('z'));
      if (!g('a') || !p || z.length !== 5 || g('sold') || /sold|closed|pending|contingent/i.test(g('status')) || /land/i.test(g('type'))) { skipped++; continue; }
      items.push(make({ a: g('a') + (g('unit') ? ' #' + g('unit') : ''), z, p, s: g('s'), b: g('b'), h: g('h'), f: g('f'), d: g('d'), u: g('u'), was: g('was') }, today));
    }
    return { items, skipped };
  }
  function make(x, today) {
    const p = num(x.p), was = num(x.was), d = String(x.d ?? '').trim() === '' ? null : Math.max(0, parseInt(x.d, 10) || 0);
    const l = d == null ? null : new Date(Date.parse(today) - d * 864e5).toISOString().slice(0, 10);
    const beds = String(x.b ?? '').trim() === '' || !isFinite(+x.b) ? null : +x.b;
    return { a: String(x.a).trim(), z: zip(x.z), p, s: num(x.s), b: beds, h: num(x.h), f: num(x.f), l, u: link(x.u), log: was && was > p ? [[l || today, was], [today, p]] : [[today, p]], seen: today };
  }

  // Add newer sightings to what is saved, keeping each home's price log.
  function merge(saved, fresh) {
    const by = new Map(saved.map(x => [key(x), x]));
    for (const n of fresh) {
      const o = by.get(key(n)); if (!o) { by.set(key(n), n); continue; }
      const log = [...o.log, ...n.log].sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0).filter((e, i, l) => !i || e[1] !== l[i - 1][1]);
      const next = n.seen >= o.seen ? { ...o, ...Object.fromEntries(Object.entries(n).filter(([, v]) => v != null)) } : { ...o };
      if (o.l && next.l && o.l < next.l && days(o.l, next.l) < 10) next.l = o.l; // day counts drift between files
      by.set(key(n), { ...next, log });
    }
    return [...by.values()];
  }

  const factor = rate => { const r = rate / 1200; return r / (1 - (1 + r) ** -360); };
  const bedGroup = b => b == null ? null : Math.min(3, Math.floor(b));

  // market(zip) -> {ppsf, dom, score} or null. rate: mortgage rate in percent.
  function assess(list, market, rate, today) {
    const out = list.map(x => ({ ...x, key: key(x), psf: x.p && x.s >= 200 ? x.p / x.s : null }));
    for (const x of out) {
      const m = market(x.z), near = out.filter(o => o !== x && !o.lead && o.z === x.z && o.psf) // leads are picked for their price cuts, so they are not a fair yardstick
       , same = near.filter(o => x.b != null && bedGroup(o.b) === bedGroup(x.b));
      const bench = same.length >= 4 ? [median(same.map(o => o.psf)), `${same.length} similar-size homes in ${x.z}`]
        : near.length >= 6 ? [median(near.map(o => o.psf)), `${near.length} homes in ${x.z}`]
        : m && m.ppsf ? [m.ppsf, `the typical asking price in ${x.z}`] : null;
      if (bench && x.psf) { x.vs = x.psf / bench[0] - 1; x.basis = bench[1]; }
      const year = new Date(Date.parse(today) - 365 * 864e5).toISOString().slice(0, 10);
      // The price in force a year ago still counts, so keep the last entry before the cut-off.
      const from = x.log.findLastIndex(e => e[0] <= year), recent = x.log.slice(Math.max(0, from));
      const peak = Math.max(x.p, ...recent.map(e => e[1]));
      x.drop = peak > x.p ? x.p / peak - 1 : 0; x.off = peak - x.p;
      x.cuts = recent.filter((e, i) => i && e[1] < recent[i - 1][1]).length;
      x.days = x.l ? Math.max(0, days(x.l, today)) : null;
      x.month = rate ? 0.8 * x.p * factor(rate) + (x.f || 0) : null;
      x.monthPsf = x.month && x.psf && x.f != null ? x.month / x.s : null; // comparable only when the fee is known
      x.odd = x.vs != null && x.vs < -0.35;
      const signs = [];
      if (x.days != null && m && m.dom && x.days > 1.5 * m.dom) signs.push('listed much longer than usual here');
      if (x.drop <= -0.03) signs.push(x.cuts > 1 ? `${x.cuts} price cuts` : 'a price cut');
      if (m && m.score != null && m.score < 45) signs.push('a buyer-leaning area');
      x.signs = signs; x.room = signs.length >= 2 ? 'High' : signs.length ? 'Some' : 'Little';
    }
    return out;
  }

  const best = (l, f, ok = () => true) => l.filter(x => f(x) != null && ok(x)).sort((a, b) => f(a) - f(b))[0] || null;
  const picks = l => ({
    value: best(l, x => x.vs, x => !x.odd && x.vs < 0), drop: best(l, x => x.drop || null),
    cost: best(l, x => x.monthPsf, x => !x.odd), wait: best(l, x => x.days == null ? null : -x.days),
  });
  return { days, rows, fromCSV, make, merge, assess, picks, key, median };
})();
if (typeof module !== 'undefined') module.exports = Listings;
