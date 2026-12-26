const test = require('node:test'), assert = require('node:assert'), C = require('./compute.js'), I = require('./items.js'), CLIENTS = require('./clients.js');
const base = { name: 'Demo', filed: '2026-07-20' }, pan = { i: 'AAAPV0000A', h: 'AAFHA0000F', f: 'AAKFS0000K', d: 'AAPCI0000P', x: 'AAUCA0000U' };
const run = (who, rows, o = {}) => C.calc({ ...I.empty(who), ...base, pan: pan[who], ...o, rows: rows.map(([k, f]) => ({ k, ...(typeof f === 'object' ? f : { v: f }) })) });
const near = (a, b, t = 1) => assert.ok(Math.abs(a - b) <= t, `${a} is not ${b}`);

for (const m of CLIENTS) test(`Client ${m.id}: ${m.name}`, () => { const r = C.calc(m), e = m.expect; assert.equal(r.itr, e.itr); near(r.ti, e.ti, 0); near(r.totalTax, e.tax); near(r.refund, e.refund, 0); near(r.pay, e.pay, 0); assert.deepEqual(r.errors, []); assert.equal(r.interest, 0); });
test('Every row of every dropdown can be picked, for every status', () => { let n = 0;
  for (const [who] of I.STATUS) for (const opt of who === 'd' ? ['Normal', '115BAA', 'Section 11'] : ['']) for (const res of 'ih'.includes(who) ? ['r', 'nr'] : ['r']) { const m = { ...I.empty(who), ...base, res, opt: opt || 'Normal' };
    for (const [s] of I.sections(m)) for (const d of I.menu(m, s)) { const f = {}; for (const x of I.fields(m, d)) f[x[0]] = x[2] === 'n' ? 60000 : x[2] === 'p' ? 10 : typeof x[2] === 'object' ? Object.keys(x[2])[0] : ''; const r = C.calc({ ...m, rows: [{ k: d.k, ...f }] }); for (const v of [r.ti, r.totalTax, r.balance, r.out[0]]) assert.ok(Number.isFinite(v), d.k); assert.ok(r.ti >= 0 && r.totalTax >= 0, d.k); n++; } }
  assert.ok(n > 1000); });
test('Late return: same interest as the CA Mitra screenshot of 26 December 2026', () => { const r = run('i', [['sal.basic', 1408000], ['os.oth', { v: 62400, from: 'x' }], ['paid.sal', 70000]], { filed: '2026-12-26' });
  near(r.ti, 1395400, 0); near(r.totalTax, 92882); assert.deepEqual([r.i234A, r.i234B, r.i234C, r.fee, r.pay], [1140, 2052, 1149, 5000, 32220]); });
test('Rebate up to 12 lakh, and no rebate for an HUF or non-resident', () => { assert.equal(run('i', [['os.fd', 1200000]]).totalTax, 0); assert.equal(run('h', [['os.fd', 1200000]]).totalTax, 62400); assert.equal(run('i', [['os.fd', 1200000]], { res: 'nr' }).totalTax, 62400); });
test('Rebate does not reduce tax on gains', () => { const r = run('i', [['sal.basic', 875000], ['cg.s111', { sale: 300000, cost: 100000 }]]); assert.equal(r.tax.rebate, 20000); near(r.totalTax, 41600); });
test('Surcharge with marginal relief just above 50 lakh', () => { const r = run('i', [['os.fd', 5010000]]); near(r.totalTax, (1080000 + 10000) * 1.04); });
test('House property loss: old regime up to 2 lakh, new regime carried forward', () => { const rows = [['sal.basic', 1000000], ['hp.let', { rent: 100000, interest: 400000 }]];
  const o = run('i', rows, { regime: 'old' }), n = run('i', rows); assert.equal(o.gti, 750000); assert.equal(o.carry[0].now, 130000); assert.equal(n.gti, 925000); assert.equal(n.carry[0].now, 330000); });
test('Business loss is not set off against salary', () => { const r = run('i', [['sal.basic', 1000000], ['bp.np', -500000], ['os.fd', 200000]]); assert.equal(r.gti, 925000); assert.equal(r.carry[0].now, 300000); });
test('Intraday loss only against intraday profit', () => { const r = run('i', [['bp.np', 900000], ['bp.spl', 50000]]); assert.equal(r.gti, 900000); assert.deepEqual([r.carry[0].k, r.carry[0].years], ['sp', 4]); });
test('Unused depreciation is kept apart from business loss', () => { const r = run('d', [['bp.np', 100000], ['bp.depit', 400000]], { filed: '2026-10-15' }); assert.deepEqual(r.carry.map(c => [c.k, c.now]), [['dep', 300000]]); });
test('Long-term loss only against long-term gain, short-term loss against both', () => { const r = run('i', [['cg.unl', { sale: 100000, cost: 300000 }], ['cg.s111', { sale: 500000, cost: 100000 }]]); assert.equal(r.gains.g111A, 400000); assert.equal(r.carry[0].k, 'lt');
  const s = run('i', [['cg.sother', { sale: 100000, cost: 300000 }], ['cg.unl', { sale: 500000, cost: 100000 }]]); assert.equal(s.gains.g112, 200000); });
test('Late return loses business and capital loss, not house loss', () => { const r = run('h', [['bp.np', -100000], ['hp.let', { rent: 10000, interest: 200000 }]], { filed: '2026-12-01' }); assert.equal(r.carry.find(c => c.k === 'bp').lost, 100000); assert.equal(r.carry.find(c => c.k === 'hp').now, 193000); });
test('Crypto loss is not used anywhere', () => { const r = run('i', [['cg.vda', { sale: 100000, cost: 300000 }], ['cg.vda', { sale: 300000, cost: 100000 }]]); assert.equal(r.ti, 200000); near(r.totalTax, 62400); });
test('Unexplained income: 78% in all', () => near(run('i', [['os.s68', 1000000]]).totalTax, 780000));
test('Stamp duty value and 54EC limit', () => { const r = run('i', [['cg.land', { sale: 10000000, stamp: 12000000, cost: 2000000, ec: 6000000 }]]); assert.equal(r.gti, 5000000); });
test('Employer NPS from the Form 16 row is deducted once', () => { const r = run('i', [['sal.f16', { v: 1408000, basic: 1080000, nps: 108000 }], ['via.ccd2', {}]]); assert.equal(r.via.total, 108000); assert.equal(r.ti, 1225000); });
test('HRA in the old regime, and 0 in the new regime', () => { const rows = [['sal.basic', 1200000], ['sal.hra', 480000], ['sal.xhra', { rent: 360000, metro: true }]]; assert.equal(run('i', rows, { regime: 'old' }).out[2], 240000); assert.equal(run('i', rows).out[2], 0); });
test('Partner salary limit u/s 40(b)', () => { const r = run('f', [['bp.np', 260000], ['bp.partner', { rem: 1500000, intp: 300000, rate: 15 }]]); assert.equal(r.partner.bookProfit, 1820000); assert.equal(r.partner.limit, 1272000); });
test('44AD and 44ADA limits, and no LLP', () => { assert.ok(run('f', [['bp.ad', { dig: 31000000 }]]).errors.length); assert.ok(run('f', [['bp.ad', { dig: 1000000 }]], { llp: true }).errors.length); assert.ok(run('i', [['bp.ada', { v: 8000000 }]]).errors.length); });
test('AMT for a firm, and not in the new regime for a person', () => { const rows = [['bp.np', 6000000], ['via.iab', 6000000]], f = run('f', rows, { due: '2026-11-21' }); near(f.totalTax, 6000000 * .185 * 1.04); assert.equal(f.minimum.kind, 'AMT'); assert.equal(run('i', rows).minimum, null); });
test('MAT credit is used only down to MAT', () => { const r = run('d', [['bp.np', 5000000], ['rel.mat', 2000000]]); near(r.totalTax, 5000000 * .15 * 1.04); });
test('Company rates', () => { const t = (opt, turn) => run('d', [['bp.np', 1000000]], { opt, turn }).totalTax; assert.deepEqual([t('Normal', 100), t('Normal', 5000000000), t('115BAA', 0), t('115BAB', 0)], [260000, 312000, 251680, 171600]); });
test('Foreign company: treaty rate has no surcharge or cess', () => assert.equal(run('x', [['os.nrdtaa', { v: 20000000, trate: 10, from: 'x' }]], { pe: 'no' }).totalTax, 2000000));
test('Head office costs limited to 5%', () => assert.equal(run('x', [['bp.np', 1000000], ['bp.ho', 200000]]).out[1], 50000));
test('Advance tax: one instalment for 44AD, none for a senior citizen without business', () => { assert.equal(run('f', [['bp.ad', { dig: 10000000 }], ['paid.adv', { q4: 187200 }]], { due: '2026-08-31' }).i234C, 0); assert.equal(run('i', [['os.fd', 2000000]], { age: 65 }).interest, 0); });
test('Return after 31 December 2026 is stopped', () => assert.ok(run('i', [['os.fd', 500000]], { filed: '2027-01-05' }).errors.some(e => /ITR-U/.test(e.text))));
test('PAN letter must match the status', () => assert.ok(run('h', [], { pan: 'AAAPV0000A' }).errors.some(e => /4th letter/.test(e.text))));
test('Return forms', () => { assert.equal(run('i', [['cg.s111', { sale: 2, cost: 1 }]]).itr, 'ITR-2'); assert.equal(run('i', [['ex.share', 100]]).itr, 'ITR-3'); assert.equal(run('i', [['bp.ad', { dig: 100000 }]]).itr, 'ITR-4'); });

test('Usual rows are real rows of that status, and no row is outside the sheet and dropdown', () => {
  for (const [who, map] of Object.entries(I.USUAL)) for (const [s, list] of Object.entries(map)) for (const k of list.split(' ')) assert.ok(I.ITEM[s + '.' + k]?.who.includes(who), `${who} ${s}.${k}`);
  const n = I.empty('i'), keys = m => I.sections(m).flatMap(([s]) => I.usual(m, s)).map(d => d.k);
  assert.ok(!keys(n).includes('via.ppf')); assert.ok(I.menu(n, 'via').some(d => d.k === 'via.ppf')); assert.ok(keys({ ...n, regime: 'old' }).includes('via.ppf')); 
  assert.ok(keys(n).includes('sal.basic') && keys(n).includes('sal.f16')); const f = keys({ ...n, rows: [{ k: 'sal.f16', v: 1 }] }); assert.ok(!f.includes('sal.basic') && !f.includes('sal.nps')); assert.ok(!keys({ ...n, rows: [{ k: 'sal.basic', v: 1 }] }).includes('sal.f16')); });
