const test = require('node:test');
const assert = require('node:assert');
const L = require('../page/listings.js');
const TODAY = '2026-12-28';
const HEAD = 'SALE TYPE,SOLD DATE,PROPERTY TYPE,ADDRESS,CITY,STATE OR PROVINCE,ZIP OR POSTAL CODE,PRICE,BEDS,BATHS,LOCATION,SQUARE FEET,LOT SIZE,YEAR BUILT,DAYS ON MARKET,$/SQUARE FEET,HOA/MONTH,STATUS,NEXT OPEN HOUSE START TIME,NEXT OPEN HOUSE END TIME,URL (SEE https://example.com FOR INFO),SOURCE,MLS#\n';
const line = (o = {}) => { const x = { type: 'Condo/Co-op', a: '"1 Test St, Unit 4"', z: '07310', p: 800000, b: 2, s: 1000, d: 30, f: 900, st: 'Active', u: 'https://example.com/1', ...o }; return `MLS Listing,,${x.type},${x.a},Jersey City,NJ,${x.z},${x.p},${x.b},2,Newport,${x.s},,2000,${x.d},800,${x.f},${x.st},,,${x.u},MLS,1\n`; };
const market = () => ({ ppsf: 900, dom: 60, score: 23 });

test('reads a Redfin-style file and skips what is not for sale', () => {
  const r = L.fromCSV(HEAD + '"Some listings are not included, by MLS rules"\n' + line() + line({ a: '2 Test St', st: 'Pending' }) + line({ a: '3 Test St', type: 'Vacant Land' }) + line({ a: '4 Test St', z: '7310', f: '' }), TODAY);
  assert.equal(r.items.length, 2); assert.equal(r.skipped, 3);
  assert.deepEqual([r.items[0].a, r.items[0].p, r.items[0].s, r.items[0].f, r.items[0].l], ['1 Test St, Unit 4', 800000, 1000, 900, '2026-11-28']);
  assert.equal(r.items[1].z, '07310'); assert.equal(r.items[1].f, null);
});
test('refuses unusable files and unsafe links', () => {
  assert.ok(L.fromCSV('foo,bar\n1,2\n', TODAY).error); assert.ok(L.fromCSV('', TODAY).error);
  assert.equal(L.fromCSV(HEAD + line({ u: 'javascript:alert(1)' }), TODAY).items[0].u, null);
});
test('a lower price in a later file is a drop, even if the address is written differently', () => {
  const a = L.make({ a: '1 Main Street, Unit 4B', z: '07310', p: 1000000, s: 1000, d: 10 }, '2026-12-01'), b = L.make({ a: '1 Main St #4b', z: '07310', p: 900000, s: 1000, d: 37 }, TODAY);
  const m = L.merge([a], [b]); assert.equal(m.length, 1);
  const [x] = L.assess(m, market, 7, TODAY);
  assert.equal(x.drop.toFixed(3), '-0.100'); assert.equal(x.cuts, 1); assert.equal(x.off, 100000); assert.equal(x.room, 'High');
  assert.equal(L.merge([b], [a])[0].p, 900000, 'an older file must not undo a newer price');
});
test('old prices stop counting after a year, except the one then in force', () => {
  const x = { a: 'x', z: '07310', p: 800000, s: 1000, seen: TODAY };
  const at = log => L.assess([{ ...x, log }], market, 7, TODAY)[0].drop;
  assert.equal(at([['2020-01-01', 2000000], ['2024-01-01', 800000]]), 0);
  assert.equal(at([['2025-01-01', 1000000], ['2026-05-01', 800000]]).toFixed(2), '-0.20');
});
test('compares with similar homes when there are enough, else with the area', () => {
  const mk = (i, p, b = 2) => L.make({ a: `${i} Test St`, z: '07310', p, s: 1000, b, f: 500 }, TODAY);
  const few = L.assess([mk(1, 810000)], market, 7, TODAY)[0]; assert.equal(few.vs.toFixed(2), '-0.10'); assert.match(few.basis, /typical asking/);
  const many = L.assess([mk(1, 800000), ...[2, 3, 4, 5].map(i => mk(i, 1000000))], market, 7, TODAY);
  assert.equal(many[0].vs.toFixed(2), '-0.20'); assert.match(many[0].basis, /4 similar/); assert.equal(L.picks(many).value.a, '1 Test St');
});
test('a token price cut is not a sign of room to negotiate', () => {
  const at = was => L.assess([L.make({ a: 'x', z: '07310', p: 493000, s: 567, was }, TODAY)], market, 7, TODAY)[0];
  assert.equal(at(499000).room, 'Some'); assert.equal(at(560000).room, 'High');
});
test('hand-picked leads are never the yardstick', () => {
  const l = [1, 2, 3, 4, 5, 6, 7].map(i => ({ ...L.make({ a: `${i} Test St`, z: '07310', p: 500000, s: 1000, b: 2 }, TODAY), lead: true }));
  assert.match(L.assess(l, market, 7, TODAY)[0].basis, /typical asking/);
});
test('monthly cost includes the fee, and suspiciously cheap homes are not picked', () => {
  const [x] = L.assess([L.make({ a: 'x', z: '07310', p: 1000000, s: 1000, f: 1000 }, TODAY)], market, 6, TODAY);
  assert.equal(Math.round(x.month), 5796);
  const [y] = L.assess([L.make({ a: 'y', z: '07310', p: 200000, s: 1000 }, TODAY)], market, 6, TODAY);
  assert.ok(y.odd); assert.equal(L.picks([y]).value, null); assert.equal(y.monthPsf, null);
});
