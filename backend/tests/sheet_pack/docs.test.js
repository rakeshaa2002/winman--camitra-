const test = require('node:test'), assert = require('node:assert'), C = require('./compute.js'), I = require('./items.js'), D = require('./docs.js'), CLIENTS = require('./clients.js');
const need = m => D.need(m, C.calc(m)), ids = m => need(m).map(d => d.id), make = (who, rows, o = {}) => ({ ...I.empty(who), name: 'Demo', filed: '2026-07-20', ...o, rows });
const full = m => ({ ...I.empty(m.who), ...m });
test('Every dropdown row has a document rule, and every rule is a real row and document', () => {
  for (const k of Object.keys(I.ITEM)) assert.ok(D.forRow(k).length, k);
  for (const [k, list] of Object.entries(D.ROWS)) { assert.ok(I.ITEM[k], k); for (const id of list) assert.ok(D.FORMS[id] || D.PAPERS[id], `${k}: ${id}`); }
});
test('No document text is left unused or blank', () => {
  const src = require('node:fs').readFileSync(__dirname + '/docs.js', 'utf8');
  for (const id of [...Object.keys(D.FORMS), ...Object.keys(D.PAPERS)]) assert.ok(new RegExp(`['" ]${id}['" ]`).test(src.slice(src.indexOf('const ROWS'))), id);
});
for (const m of CLIENTS) test(`Documents of client ${m.id}: ${m.name}`, () => { const l = need(full(m)); assert.ok(l.length >= 4); assert.ok(l.every(d => d.text)); assert.equal(new Set(l.map(d => d.id)).size, l.length); });
test('HRA asks for rent receipts, landlord PAN and 26QC only when needed', () => {
  const f = rent => ids(make('i', [{ k: 'sal.basic', v: 2000000 }, { k: 'sal.hra', v: 900000 }, { k: 'sal.xhra', rent }], { regime: 'old' }));
  assert.ok(f(90000).includes('rentrec')); assert.ok(!f(90000).includes('landlord')); assert.ok(f(360000).includes('landlord')); assert.ok(!f(360000).includes('c26qc')); assert.ok(f(720000).includes('c26qc')); });
test('A deduction that the new regime does not allow needs no document', () => { const r = [{ k: 'via.ppf', v: 100000 }]; assert.ok(!ids(make('i', r)).includes('invest')); assert.ok(ids(make('i', r, { regime: 'old' })).includes('invest')); });
test('Forms: 10E, 67, 10BA, 10DA, 10CCB', () => {
  const o = { regime: 'old' }; assert.ok(ids(make('i', [{ k: 'rel.r89', v: 1 }])).includes('10e')); assert.ok(ids(make('i', [{ k: 'rel.ftc', v: 1 }])).includes('67')); assert.ok(ids(make('i', [{ k: 'via.gg', v: 1 }], o)).includes('10ba')); assert.ok(ids(make('d', [{ k: 'via.jjaa', v: 1 }])).includes('10da')); assert.ok(ids(make('f', [{ k: 'via.ia', v: 1 }])).includes('10ccb')); });
test('Reports: tax audit, MAT, AMT, charity, tax option', () => {
  const c = i => full(CLIENTS.find(m => m.id === i)), audit = need(c(12)).find(d => d.id === '3cd'); assert.equal(audit.maybe, ''); assert.equal(audit.by, '21-10-2026');
  assert.ok(ids(c(19)).includes('29b')); assert.ok(ids(c(15)).includes('29c')); assert.ok(ids(c(20)).includes('10b')); assert.ok(ids(c(18)).includes('10ic')); assert.ok(!ids(c(18)).includes('29b')); assert.ok(!ids(c(1)).includes('3cd')); });
test('Treaty income asks for the residency certificate and Form 10F', () => { const l = ids(full(CLIENTS.find(m => m.id === 22))); for (const id of ['trc', '10f', 'nope']) assert.ok(l.includes(id)); });
test('A document needed by two rows is listed once, with both rows', () => { const l = need(make('i', [{ k: 'os.sb', v: 1 }, { k: 'os.fd', v: 1 }])).filter(d => d.id === 'intcert'); assert.equal(l.length, 1); assert.deepEqual(l[0].rows, [0, 1]); });
test('Received and not needed documents leave the pending list', () => { const m = make('i', [{ k: 'os.sb', v: 1 }]), l = need(m); assert.equal(D.pending(m, l).length, l.length); m.docs = { pan: 'yes', intcert: 'no' }; assert.equal(D.pending(m, l).length, l.length - 2); });
