/* CA Mitra computation sheet: calc(client) for all five statuses. AY 2026-27 (FY 2025-26), Income-tax Act, 1961.
   Plain data in, plain data out. Needs items.js, other.js, deductions.js and house.js. */
const Compute = (() => {
  const inNode = typeof require !== 'undefined';
  const I = inNode ? require('./items.js') : Items, O = inNode ? require('./other.js') : Other, D = inNode ? require('./deductions.js') : Deductions, H = inNode ? require('./house.js') : House;
  const X = Infinity, LAKH = 100000, CR = 10000000;
  const num = v => { const s = String(v ?? '').replace(/[,\s₹]/g, '').replace(/^\((.*)\)$/, '-$1'), n = parseFloat(s); return Number.isFinite(n) ? n : 0; };
  const pos = v => Math.max(0, num(v)), r10 = v => Math.sign(v) * Math.round(Math.abs(v) / 10) * 10 || 0, sum = a => a.reduce((t, v) => t + v, 0), min0 = v => Math.max(0, v);
  const inr = v => (Math.round(v) < 0 ? '-' : '') + Math.abs(Math.round(v)).toLocaleString('en-IN');

  // ---------- Tax rates
  const slab = (x, bands) => { let t = 0, p = 0; for (const [l, r] of bands) { if (x > p) t += (Math.min(x, l) - p) * r; p = l; } return t; };
  const person = m => 'ih'.includes(m.who);
  const exemptLimit = m => !person(m) ? 0 : m.regime === 'new' ? 400000 : m.who === 'h' || m.res === 'nr' || m.age < 60 ? 250000 : m.age < 80 ? 300000 : 500000;
  const companyRate = m => ({ '115BAA': .22, '115BAB': .15, '115BA': .25 })[m.opt] ?? (num(m.turn) <= 400 * CR ? .25 : .3);
  const flatRate = m => m.who === 'f' ? .3 : m.who === 'x' ? .35 : companyRate(m);
  const bandsOf = m => !person(m) ? [[X, flatRate(m)]] : m.regime === 'new' ? [[4 * LAKH, 0], [8 * LAKH, .05], [12 * LAKH, .1], [16 * LAKH, .15], [20 * LAKH, .2], [24 * LAKH, .25], [X, .3]] : [[exemptLimit(m), 0], [5 * LAKH, .05], [10 * LAKH, .2], [X, .3]];
  // Surcharge steps: [above, rate]
  const steps = m => person(m) ? [[50 * LAKH, .1], [CR, .15], [2 * CR, .25], ...(m.regime === 'new' ? [] : [[5 * CR, .37]])] : m.who === 'f' ? [[CR, .12]] : m.who === 'x' ? [[CR, .02], [10 * CR, .05]] : ['115BAA', '115BAB'].includes(m.opt) ? [[-1, .1]] : [[CR, .07], [10 * CR, .12]];

  /* o: normal (slab income, with dividend), dividend, g111A, g112, idx = {gain, taxable} for land with indexation, g112A, flat = [{amt, tax, cap}], extra = income taxed apart */
  const basicTax = (m, o) => {
    const lim = exemptLimit(m), bands = bandsOf(m), resident = person(m) && m.res !== 'nr', flatAmt = sum(o.flat.map(f => f.amt));
    const ti = o.normal + o.g111A + o.g112 + o.g112A + flatAmt + o.extra, agri = person(m) && o.agri > 5000 && o.normal > lim ? o.agri : 0;
    const slabTax = slab(o.normal + agri, bands) - (agri ? slab(lim + agri, bands) : 0);
    let left = resident ? min0(lim - o.normal) : 0; const unused = left;
    const after = g => { const u = Math.min(g, left); left -= u; return g - u; };
    const t111A = after(o.g111A) * .2, before = left, a112 = after(o.g112), land = Math.min(o.idx.gain, a112);
    const t112 = Math.min(a112 * .125, resident && land ? (a112 - land) * .125 + min0(o.idx.taxable - Math.max(0, before - (o.g112 - o.idx.gain))) * .2 : X);
    const t112A = min0(after(o.g112A) - 125000) * .125, tFlat = sum(o.flat.map(f => f.tax));
    const all = slabTax + t111A + t112 + t112A + tFlat;
    let rebate = 0;
    if (m.who === 'i' && resident) rebate = m.regime === 'new' ? (ti <= 12 * LAKH ? Math.min(slabTax, 60000) : Math.min(slabTax, min0(all - (ti - 12 * LAKH)))) : ti <= 5 * LAKH ? Math.min(all - t112A, 12500) : 0;
    return { ti, agri, unused, slabTax, t111A, t112, t112A, tFlat, rebate, tax: all - rebate };
  };
  const surcharge = (m, o, b) => {
    const capped = person(m) ? b.t111A + b.t112 + b.t112A + sum(o.flat.map(f => f.cap ? f.tax : 0)) + (o.normal ? b.slabTax * o.dividend / o.normal : 0) : 0;
    const cappedIncome = person(m) ? o.g111A + o.g112 + o.g112A + o.dividend + sum(o.flat.map(f => f.cap ? f.amt : 0)) : 0;
    let rate = 0, over = 0;
    for (const [above, r] of steps(m)) { const base = person(m) && above >= 2 * CR ? b.ti - cappedIncome : b.ti; if (base > above) { rate = r; over = above < 0 ? 0 : base - above; } }
    return { rate, over, amount: capped * Math.min(rate, .15) + (b.tax - capped) * rate };
  };
  // Takes the income above the limit off: other normal income first, then special income, gains and dividend
  const cut = (o, over) => {
    const n = { ...o, idx: { ...o.idx }, flat: o.flat.map(f => ({ ...f })) }; let x = over, d = Math.min(x, n.normal - n.dividend); n.normal -= d; x -= d;
    for (const f of n.flat) { d = Math.min(x, f.amt); if (d) { f.tax *= (f.amt - d) / f.amt; f.amt -= d; x -= d; } }
    for (const k of ['g111A', 'g112', 'g112A']) { d = Math.min(x, n[k]); n[k] -= d; x -= d; if (k === 'g112') { n.idx.taxable = min0(n.idx.taxable - d); n.idx.gain = Math.min(n.idx.gain, n.g112); } }
    d = Math.min(x, n.dividend); n.normal -= d; n.dividend -= d; return n;
  };
  const taxOn = (m, o) => {
    const b = basicTax(m, o), s = surcharge(m, o, b); let relief = 0;
    if (s.over) { const n = cut(o, s.over), nb = basicTax(m, n); relief = min0(b.tax + s.amount - nb.tax - surcharge(m, n, nb).amount - s.over); }
    const sc = s.amount - relief;
    return { ...b, surchargeRate: s.rate, surchargeFull: s.amount, marginalRelief: relief, surcharge: sc, cess: (b.tax + sc) * .04, total: (b.tax + sc) * 1.04 };
  };
  // MAT and AMT: one rate on one amount
  const minimumTax = (m, amount, rate) => {
    const t = amount * rate; let sc = 0, prev = 0;
    for (const [above, r] of steps(m)) { if (amount > above) sc = Math.min(t * r, above * rate * (1 + prev) + amount - above - t); prev = r; }
    return { amount, rate, tax: t, surcharge: min0(sc), total: (t + min0(sc)) * 1.04 };
  };

  // ---------- Interest
  const day = s => { const [y, mo, d] = s.split('-').map(Number); return { y, mo, d, last: new Date(Date.UTC(y, mo, 0)).getUTCDate() === d }; };
  const months = (from, to) => { if (!from || !to || to <= from) return 0; const a = day(from), b = day(to); return (b.y - a.y) * 12 + b.mo - a.mo + (!a.last && b.d > a.d ? 1 : 0); };
  const down100 = v => Math.floor(min0(v) / 100) * 100;

  function calc(input) {
    const m = { ...I.empty(input.who), ...input }, errors = [], notes = [], out = m.rows.map(() => 0), used = m.rows.map(() => true);
    if (!person(m)) m.regime = 'new'; if (m.who !== 'd') m.opt = 'Normal'; if (m.who === 'x') m.res = 'nr'; if ('fd'.includes(m.who)) m.res = 'r'; m.age = num(m.age);
    const bad = (i, text) => errors.push({ i, text }), note = (i, text) => notes.push({ i, text });
    const old = person(m) ? m.regime === 'old' : !['115BAA', '115BAB'].includes(m.opt);   // old = all deductions are open
    const R = m.rows.map((r, i) => ({ ...r, i, d: I.ITEM[r.k] })), sec = {}; for (const [s] of I.SECTIONS) sec[s] = R.filter(r => r.d.s === s);
    const open = new Set(I.sections(m).map(s => s[0]));
    for (const r of R) {
      const main = r.d.fields.filter(f => 'np'.includes(f[2]) && !f[3]);
      if (!open.has(r.d.s) || !I.menu(m, r.d.s).includes(r.d)) { used[r.i] = false; note(r.i, 'Not for this type of client, so it is not counted.'); }
      else if (main.length && !r.d.fields.some(f => num(r[f[0]]))) bad(r.i, 'Enter the amount, or remove the row.');
      if (used[r.i] && r.d.old && !old && r.d.s !== 'via') { used[r.i] = false; note(r.i, `Not allowed ${person(m) ? 'in the new regime' : 'under ' + m.opt}, so it is counted as 0.`); }
      if (r.d.one && r.d.s !== 'via' && R.some(q => q.k === r.k && q.i < r.i)) bad(r.i, 'Add this only once.');
      for (const f of r.d.fields) if (f[2] === 'n' && num(r[f[0]]) < 0 && !['bp.np', 'hp.f16'].includes(r.k)) bad(r.i, 'Enter the amount without a minus sign.');
    }
    const on = s => sec[s].filter(r => used[r.i]), get = k => R.filter(r => r.k === k && used[r.i]), val = (k, f = 'v') => sum(get(k).map(r => num(r[f])));
    const put = (r, v) => out[r.i] = v;

    // ---------- Salary
    const basicDa = val('sal.basic') + val('sal.da') + val('sal.f16', 'basic'), nps = val('sal.nps') + val('sal.f16', 'nps'), hraIn = val('sal.hra') + val('sal.f16', 'hra');
    const npsRate = old && m.employer !== 'govt' ? .1 : .14, noBasic = get('sal.f16').filter(r => num(r.npsOk) && !num(r.basic));   // no basic pay in Form 16: its own 10(f) limit is used
    const npsBase = basicDa + sum(noBasic.map(r => Math.ceil(num(r.npsOk) / npsRate))), npsIn = nps - sum(noBasic.map(r => min0(num(r.nps) - num(r.npsOk))));
    const sal = { gross: 0, exempt: 0, standard: 0, entertainment: 0, ptax: 0, income: 0 };
    for (const r of on('sal')) {
      if (r.k === 'sal.f16') { sal.gross += put(r, num(r.v) + num(r.b) + num(r.c)); if (num(r.basic) + num(r.nps) + num(r.hra) > num(r.v)) bad(r.i, 'Basic, HRA and NPS cannot be more than the salary.'); }
      else if (r.d.sign === '+') sal.gross += put(r, num(r.v));
      else if (r.k === 'sal.xhra') { sal.exempt += put(r, min0(Math.min(hraIn, num(r.rent) - .1 * basicDa, (r.metro ? .5 : .4) * basicDa))); note(r.i, `Lowest of HRA received ${inr(hraIn)}, rent less 10% of basic, and ${r.metro ? 50 : 40}% of basic.`); if (!hraIn || !basicDa) bad(r.i, 'Enter HRA received and basic salary.'); }
      else if (r.k === 'sal.ent') { sal.entertainment += put(r, m.employer === 'govt' ? Math.min(num(r.v), 5000, basicDa / 5) : 0); if (m.employer !== 'govt') note(r.i, 'Only for a government employee.'); }
      else if (r.k === 'sal.ptax') sal.ptax += put(r, num(r.v));
      else { const cap = (m.employer === 'govt' && r.d.gcap) || r.d.cap || X; sal.exempt += put(r, Math.min(num(r.v), cap)); if (num(r.v) > cap) note(r.i, `Limited to ${inr(cap)}.`); }
    }
    const net = min0(sal.gross - sal.exempt); sal.standard = Math.min(net, m.who !== 'i' ? 0 : old ? 50000 : 75000); sal.income = min0(net - sal.standard - sal.entertainment - sal.ptax);

    // ---------- House property
    let selfUsed = 0, hp = 0; const selfs = on('hp').filter(r => r.k === 'hp.self');
    for (const r of on('hp')) {
      if (r.d.type) {
        const h = H.calc({ ...H.empty(), ...r, share: r.share || '100', regime: person(m) && m.regime === 'new' ? 'new' : 'old', type: r.d.type, otherSelfInterest: selfUsed });
        if (r.d.type === 'self') { selfUsed += h.interest; if (selfs.indexOf(r) > 1) bad(r.i, 'Only two houses can be self-occupied. Use Deemed let-out property.'); }
        hp += put(r, h.income); h.notes.filter(x => !/^Loss/.test(x.text)).forEach(x => note(r.i, x.text));
        if (num(r.unrealised) > num(r.rent)) bad(r.i, 'Unpaid rent cannot be more than the rent.');
      } else hp += put(r, r.k === 'hp.arrears' ? num(r.v) * .7 : num(r.v));
    }

    // ---------- Other sources (needed early for head office costs)
    const osRows = on('os'), os = O.calc({ regime: old ? 'old' : 'new', status: I.nonRes(m) ? 'nr' : 'res', rows: osRows.map(r => ({ ...O.row(r.d.os), ...r, k: r.d.os })) });
    os.errors.filter(e => !/^Enter the amount|^Dates|only once/.test(e.text)).forEach(e => note(osRows[e.i].i, e.text.replace('Open Details and enter', 'Press … and enter'))); os.notes.filter(e => !/Open Details/.test(e.text)).forEach(e => note(osRows[e.i].i, e.text));
    osRows.forEach((r, j) => put(r, r.k === 'os.race' ? os.race : os.lines[j].income));
    const flat = [], apart = []; // apart: 115BBE (25% surcharge always) and treaty income (no surcharge or cess)
    osRows.forEach(r => { const v = num(r.v), rate = r.d.os && O.ITEM[r.d.os].rate; if (rate === undefined || !v) return;
      if (r.k === 'os.nrdtaa') { apart.push({ label: 'Treaty income', amt: v, tax: v * num(r.trate) / 100 }); if (!num(r.trate)) bad(r.i, 'Enter the treaty rate.'); note(r.i, 'Needs a tax residency certificate and Form 10F.'); }
      else if (r.k === 'os.pf6') flat.push({ amt: v, tax: num(r.ttax) });
      else if (rate === 60) apart.push({ label: 'Unexplained income, 115BBE', amt: v, tax: v * .6 * 1.25 * 1.04 });
      else flat.push({ amt: v, tax: v * rate / 100, cap: /div|gdr/.test(r.k) }); });
    const dividend = min0(sum(osRows.filter(r => ['os.div', 'os.deemed', 'os.buyback', 'os.fordiv', 'os.ptdiv'].includes(r.k)).map(r => num(r.v))) - (os.deductions.find(d => /dividend/.test(d[0]))?.[1] || 0));

    // ---------- Charitable company, section 11
    let trust = 0, taxedAnon = 0; if (open.has('trust')) {
      on('trust').forEach(r => put(r, num(r.v))); const rec = val('trust.rec'), anon = val('trust.anon'), taxed = min0(anon - Math.max(LAKH, .05 * (rec + anon))), base = rec + anon - taxed - val('trust.corpus');
      trust = min0(base - .15 * base - val('trust.app') - val('trust.acc')); taxedAnon = taxed; if (taxed) flat.push({ amt: taxed, tax: taxed * .3 });
    }

    // ---------- Business
    const skip = ['np', 'ad', 'ada', 'ae', 'spp', 'spl', 'sb', 'sbl', 'partner', 'block', 'ho'].map(k => 'bp.' + k);
    let books = 0, presumptive = 0, dep = 0; const bp = {};
    for (const r of on('bp')) {
      const v = num(r.v);
      if (r.k === 'bp.np') books += put(r, v - num(r.oth));
      else if (r.k === 'bp.ad') { const t = num(r.dig) + num(r.cash), limit = num(r.cash) <= .05 * t ? 3 * CR : 2 * CR; presumptive += put(r, Math.max(.06 * num(r.dig) + .08 * num(r.cash), num(r.more))); if (t > limit) bad(r.i, `Turnover is above the 44AD limit of ${inr(limit)}.`); }
      else if (r.k === 'bp.ada') { const limit = num(r.cash) <= .05 * v ? 75 * LAKH : 50 * LAKH; presumptive += put(r, Math.max(.5 * v, num(r.more))); if (v > limit) bad(r.i, `Receipts are above the 44ADA limit of ${inr(limit)}.`); }
      else if (r.k === 'bp.ae') presumptive += put(r, Math.max(1000 * num(r.ton) + 7500 * num(r.mon), num(r.more)));
      else if (r.k === 'bp.block') { const full = min0(Math.min(num(r.open) + num(r.full), num(r.open) + num(r.full) + num(r.half) - num(r.sold))), half = min0(num(r.open) + num(r.full) + num(r.half) - num(r.sold) - full), rate = (r.rate ? num(r.rate) : 0) / 100, x = put(r, Math.round((full + half / 2) * rate)); if (!rate) bad(r.i, 'Choose the rate.'); dep += x; books -= x; if (num(r.sold) > num(r.open) + num(r.full) + num(r.half)) note(r.i, 'Sale value is more than the block. Enter the extra under Capital Gains, 50.'); }
      else if (r.d.pct) presumptive += put(r, v * r.d.pct / 100);
      else if (!skip.includes(r.k)) { put(r, v); books += r.d.sign === '+' ? v : -v; if (['bp.depit', 'bp.adddep'].includes(r.k)) dep += v; }
      if (['bp.ad', 'bp.ada'].includes(r.k) && (m.res === 'nr' || m.llp)) bad(r.i, m.llp ? 'Not allowed for an LLP.' : 'Only for a resident.');
    }
    const partner = get('bp.partner')[0];
    if (partner) {
      const intp = num(partner.intp), rem = num(partner.rem), rate = num(partner.rate), allowedInt = rate > 12 ? intp * 12 / rate : intp, bookProfit = books + rem + intp - allowedInt;
      const limit = bookProfit <= 0 ? 300000 : Math.max(300000, .9 * Math.min(600000, bookProfit)) + .6 * min0(bookProfit - 600000), allowed = Math.min(rem, limit);
      put(partner, rem - allowed + intp - allowedInt); books += out[partner.i]; bp.partner = { bookProfit, limit, allowed, allowedInt };
      note(partner.i, `Allowed: salary ${inr(allowed)} and interest ${inr(allowedInt)}. The rest is added back.`); if (intp && !rate) bad(partner.i, 'Enter the rate of interest.');
    }
    const ho = get('bp.ho')[0]; if (ho) { const allowed = Math.min(num(ho.v), min0(.05 * (books + hp + os.net))); books -= put(ho, allowed); if (allowed < num(ho.v)) note(ho.i, `Limited to 5% of adjusted total income: ${inr(allowed)}.`); }
    for (const k of ['spp', 'spl', 'sb', 'sbl']) get('bp.' + k).forEach(r => put(r, num(r.v)));
    const h = { sal: sal.income, hp, bus: books + presumptive, spec: val('bp.spp') - val('bp.spl'), sb: val('bp.sb') - val('bp.sbl'), stn: 0, fpi: 0, g111A: 0, g112: 0, g112A: 0, os: os.net, race: os.race };
    const business = on('bp').length > 0;

    // ---------- Capital gains
    let ecLeft = 50 * LAKH, vda = 0, stl = 0, ltl = 0; const lands = [];
    for (const r of on('cg')) {
      let S = num(r.sale), C = num(r.cost); if (num(r.stamp) > 1.1 * S) { S = num(r.stamp); note(r.i, 'Stamp duty value is used as the sale value, 50C.'); }
      if (num(r.fmv)) C = Math.max(C, Math.min(num(r.fmv), S));
      if (r.d.cls === 'vda') { vda += put(r, min0(S - C)); if (S < C) note(r.i, 'This loss cannot be used against any income or carried forward.'); continue; }
      const netSale = S - num(r.exp); let g = r.gain !== undefined && r.d.fields[0][0] === 'gain' ? num(r.gain) : netSale - C - num(r.imp), x = 0;
      if (g > 0) { const p = person(m); if (p) { x += Math.min(num(r.x54), 10 * CR) + num(r.x54b) + (num(r.x54f) ? g * Math.min(1, Math.min(num(r.x54f), 10 * CR) / netSale) : 0); }
        const e = Math.min(num(r.ec), ecLeft, min0(g - x)); ecLeft -= e; if (num(r.ec) > e) note(r.i, `54EC bonds counted: ${inr(e)}.`); x = Math.min(g, x + e + num(r.xo)); if (x) note(r.i, `Exemption allowed: ${inr(x)}.`); }
      const cii = I.CII[r.year]; put(r, g - x);
      if (r.d.index && !r.year) note(r.i, 'Choose the year of purchase. It is used to compare the tax with indexation.');
      if (g - x > 0) { h[r.d.cls] += g - x; if (r.d.index && cii && person(m) && m.res !== 'nr') lands.push({ gain: g - x, idx: min0(netSale - C * 376 / cii - num(r.imp) - x) }); } else if (['g112', 'g112A'].includes(r.d.cls)) ltl -= g; else stl -= g;
    }
    if (vda) flat.push({ amt: vda, tax: vda * .3 });
    const before = { sal: sal.income, hp, bp: h.bus + h.spec + h.sb, cg: sum(on('cg').map(r => out[r.i])), os: os.net + os.race + sum(flat.map(f => f.amt)) - vda + sum(apart.map(a => a.amt)), trust };
    before.os -= taxedAnon; before.trust += taxedAnon;
    const ST = ['stn', 'fpi', 'g111A'], LT = ['g112', 'g112A'], GAINS = [...ST, ...LT];
    // ---------- Set-off
    const setoff = [], cf = {};
    const use = (label, loss, keys) => { let left = loss; for (const k of keys) { const u = Math.min(left, min0(h[k])); if (u > 0) { h[k] -= u; left -= u; } } if (loss - left > 0) setoff.push({ label, amount: loss - left }); return left; };
    const lose = k => { const v = min0(-h[k]); h[k] = Math.max(0, h[k]); return v; };
    let capST = use('Short-term capital loss', stl, GAINS), capLT = use('Long-term capital loss', ltl, LT);
    const specLoss = lose('spec'), sbLoss = lose('sb'), raceLoss = lose('race'); let busLoss = lose('bus'), hpLoss = lose('hp'); const osLoss = lose('os');
    const NORMAL = ['os', 'hp', ...GAINS];
    busLoss = use('Business loss', busLoss, ['spec', 'sb', ...NORMAL]);
    use('Loss from other sources', osLoss, ['sal', 'bus', 'spec', 'sb', 'hp', ...GAINS]);
    if (hpLoss) { const can = person(m) && m.regime === 'new' ? 0 : Math.min(2 * LAKH, hpLoss); hpLoss = hpLoss - can + use('House property loss', can, ['sal', 'bus', 'spec', 'sb', 'os', ...GAINS]); }
    const BF = { hp: ['hp'], bp: ['bus', 'spec', 'sb'], sp: ['spec'], sb: ['sb'], st: GAINS, lt: LT, race: ['race'], dep: ['bus', 'spec', 'sb', 'os', 'hp', ...GAINS] }, late = m.filed && m.filed > m.due;
    const names = { hp: 'House property loss', bp: 'Business loss', sp: 'Intraday (speculative) loss', sb: 'Specified business loss', dep: 'Unabsorbed depreciation', st: 'Short-term capital loss', lt: 'Long-term capital loss', race: 'Race horse loss' };
    for (const k in BF) { const v = val('bf.' + k); if (!v) continue; const left = use(names[k] + ' of earlier years', v, BF[k]); let done = v - left; for (const r of get('bf.' + k)) { const u = Math.min(done, num(r.v)); put(r, u); done -= u; } if (left) (cf[k] ??= { now: 0, before: 0 }).before = left; }
    const depLoss = Math.min(busLoss, dep);
    for (const [k, v] of Object.entries({ hp: hpLoss, bp: busLoss - depLoss, dep: depLoss, sp: specLoss, sb: sbLoss, st: capST, lt: capLT, race: raceLoss })) if (v > 0) (cf[k] ??= { now: 0, before: 0 }).now = v;
    const carry = Object.entries(cf).map(([k, v]) => ({ k, label: names[k], now: late && !['hp', 'dep'].includes(k) ? 0 : v.now, lost: late && !['hp', 'dep'].includes(k) ? v.now : 0, before: v.before, years: { sp: 4, race: 4, sb: 'no limit', dep: 'no limit' }[k] || 8 }));

    // ---------- Total income
    const cgTotal = sum(GAINS.map(k => h[k])) + vda, apartAmt = sum(apart.map(a => a.amt)), flatAmt = sum(flat.map(f => f.amt));
    const heads = { sal: h.sal, hp: h.hp, bp: h.bus + h.spec + h.sb, cg: cgTotal, os: h.os + h.race + flatAmt - vda - taxedAnon + apartAmt, trust: trust + taxedAnon };
    const bfUsed = sum(on('bf').map(r => out[r.i])), gti = sum(Object.values(heads)), slabIncome = h.sal + h.hp + h.bus + h.spec + h.sb + h.stn + h.os + h.race + trust;
    const viaRows = on('via').filter(r => r.k !== 'via.ccd2'), viaIn = viaRows.map(r => ({ ...r, k: r.d.via, v: r.d.via === 'm' ? Math.min(num(r.v), sum(osRows.filter(q => q.k === 'os.div').map(q => num(q.v)))) : r.v }));
    const auto = nps > 0 && m.who === 'i'; if (auto) viaIn.unshift({ k: 'ccd2', v: npsIn });
    const via = D.calc({ ...D.empty(), who: { i: 'ind', h: 'huf', f: 'firm', d: 'co', x: 'co' }[m.who], regime: old ? 'old' : 'new', age: m.age, resident: m.res !== 'nr', onTime: !late, employer: m.employer, gti: slabIncome, basicDa: npsBase, salary171: sal.gross, hra: get('sal.xhra').length + get('sal.xhra16').length > 0, business, savings: os.savings, deposits: os.deposits, rows: viaIn });
    const at = j => auto ? (j ? viaRows[j - 1].i : null) : viaRows[j]?.i ?? null;
    viaRows.forEach((r, j) => put(r, via.rows[j + (auto ? 1 : 0)])); via.errors.filter(e => !/^Enter the amount/.test(e.text)).forEach(e => bad(at(e.i), e.text)); via.notes.forEach(e => note(at(e.i), e.text.replace('in the new regime', person(m) ? 'in the new regime' : 'under ' + m.opt)));
    get('via.ccd2').forEach(r => { put(r, auto ? via.rows[0] : 0); note(r.i, auto ? 'Counted once, from the salary rows.' : "Add the employer's NPS contribution under Income from Salaries. This row then fills by itself."); });
    const ccd2 = auto ? via.rows[0] : 0; if (auto && !npsBase) bad(null, '80CCD(2): enter basic and DA under Income from Salaries.');
    const ti = r10(gti - via.total), normal = slabIncome - via.total + (ti - (gti - via.total));
    on('ex').forEach(r => put(r, num(r.v)));
    const agri = val('ex.agri');

    // ---------- Tax
    const landGain = Math.min(sum(lands.filter(l => l.idx * .2 < l.gain * .125).map(l => l.gain)), h.g112), saved = sum(lands.filter(l => l.idx * .2 < l.gain * .125).map(l => l.gain - l.idx));
    if (h.fpi) flat.push({ amt: h.fpi, tax: h.fpi * .3 });
    const o = { normal: min0(normal), dividend: Math.min(dividend, min0(normal)), g111A: h.g111A, g112: h.g112, g112A: h.g112A, idx: { gain: landGain, taxable: min0(landGain - saved) }, flat, extra: apartAmt, agri };
    const T = taxOn(m, o), apartTax = sum(apart.map(a => a.tax)), regular = T.total + apartTax;
    // MAT u/s 115JB, AMT u/s 115JC
    let minimum = null; const npTyped = val('bp.np'), npOther = val('bp.np', 'oth');
    if (open.has('mat')) {
      const others = npOther ? 0 : sum(get('hp.let').map(r => num(r.rent) - num(r.municipal))) + (m.who === 'x' ? os.normal : os.normal + sum(on('cg').map(r => num(r.sale) - num(r.cost) - num(r.exp) + num(r.gain))));
      on('mat').forEach(r => put(r, num(r.v))); const adj = sum(on('mat').map(r => r.d.sign === '+' ? num(r.v) : -num(r.v))), book = min0(npTyped + others + adj);
      if (get('bp.np').length || on('mat').length) minimum = { kind: 'MAT', section: '115JB', profit: npTyped, others, adj, ...minimumTax(m, book, .15) };
    }
    const partC = ['ia', 'iab', 'iac', 'ib', 'iba', 'ic', 'ie', 'jja', 'jjaa', 'la1', 'la1a', 'qqb', 'rrb'], special = sum(viaRows.filter(r => partC.includes(r.d.via)).map(r => out[r.i]));
    if ('ihf'.includes(m.who) && special && (m.who === 'f' || m.regime === 'old')) { const adjusted = ti + special; if (m.who === 'f' || adjusted > 20 * LAKH) minimum = { kind: 'AMT', section: '115JC', special, ...minimumTax(m, adjusted, .185) }; }
    let tax = Math.max(regular, minimum?.total || 0); const credit = min0((minimum?.total || 0) - regular);
    const ck = person(m) || m.who === 'f' ? 'amt' : 'mat', room = min0(regular - (minimum?.total || 0)); let creditUsed = 0;
    for (const r of get('rel.' + ck)) { const u = Math.min(num(r.v), room - creditUsed); creditUsed += put(r, u); if (u < num(r.v)) note(r.i, `Used now: ${inr(u)}. Balance is carried forward.`); }
    let relief = 0; for (const k of ['r89', 'r89a', 'ftc']) for (const r of get('rel.' + k)) relief += put(r, Math.min(num(r.v), min0(tax - creditUsed - relief)));
    const totalTax = Math.round(tax - creditUsed - relief);

    // ---------- Taxes paid, interest and fee
    const tds = sum(['sal', 'oth', 'prop', 'vda', 'tcs'].map(k => val('paid.' + k))), a = get('paid.adv')[0] || {}, q = ['q1', 'q2', 'q3', 'q4', 'q5'].map(k => num(a[k])), advance = sum(q), sats = get('paid.sat'), sat = sum(sats.map(r => num(r.v)));
    on('paid').forEach(r => put(r, r.k === 'paid.adv' ? advance : num(r.v)));
    const assessed = totalTax - tds, presumptiveOnly = person(m) || m.who === 'f' ? business && on('bp').every(r => ['bp.ad', 'bp.ada'].includes(r.k)) : false;
    const noAdvance = m.who === 'i' && m.res !== 'nr' && m.age >= 60 && !business || assessed < 10000;
    const satBy = sum(sats.filter(r => r.date && r.date <= m.due).map(r => num(r.v)));
    const i234A = months(m.due, m.filed) * down100(totalTax - tds - advance - satBy) * .01;
    let i234B = 0; if (!noAdvance && m.filed && advance < .9 * assessed) {
      let owed = assessed - advance, from = '2026-03-31'; for (const r of sats.filter(r => r.date && r.date > from).sort((x, y) => x.date < y.date ? -1 : 1)) { const x = months(from, r.date) * down100(owed) * .01; i234B += x; owed = min0(owed - min0(num(r.v) - x)); const e = day(r.date); from = `${e.y}-${String(e.mo).padStart(2, '0')}-${new Date(Date.UTC(e.y, e.mo, 0)).getUTCDate()}`; }
      i234B += months(from, m.filed) * down100(owed) * .01; }
    let i234C = 0; if (!noAdvance) { const run = [q[0], q[0] + q[1], q[0] + q[1] + q[2], q[0] + q[1] + q[2] + q[3]];
      if (presumptiveOnly) i234C = down100(assessed - run[3]) * .01;
      else [[.15, .12, 3], [.45, .36, 3], [.75, .75, 3], [1, 1, 1]].forEach(([need, safe, n], j) => { if (run[j] < safe * assessed) i234C += down100(need * assessed - run[j]) * .01 * n; }); }
    const c = get('paid.c234')[0]; if (c) i234C = num(c.v); else if (i234C && (cgTotal || dividend || flatAmt)) note(null, '234C: if a gain or dividend came after an instalment date, use "Change interest u/s 234C" under Taxes paid.');
    const mustFile = !person(m) || gti > exemptLimit(m), fee = late && mustFile ? (ti <= 5 * LAKH ? 1000 : 5000) : 0;
    const interest = Math.round(i234A) + Math.round(i234B) + Math.round(i234C), balance = r10(totalTax + interest + fee - tds - advance - sat);

    // ---------- Return form and general checks
    const has = k => R.some(r => used[r.i] && r.k === k), simpleCg = on('cg').every(r => ['cg.l112a'].includes(r.k)) && h.g112A <= 125000 && !carry.length && !on('bf').length;
    const houses = on('hp').filter(r => r.d.type).length, plain = m.res === 'r' && ti <= 50 * LAKH && simpleCg && houses <= 2 && agri <= 5000 && via.form < (business ? 3 : 2) && !osRows.some(r => O.ITEM[r.d.os].itr2) && !has('rel.ftc');
    const itr = m.who === 'd' ? (m.opt === 'Section 11' ? 'ITR-7' : 'ITR-6') : m.who === 'x' ? 'ITR-6' : business ? (plain && !m.llp && on('bp').every(r => r.d.presumptive) ? 'ITR-4' : m.who === 'f' ? 'ITR-5' : 'ITR-3') : m.who === 'f' ? 'ITR-5' : has('ex.share') ? 'ITR-3' : m.who === 'i' && plain ? 'ITR-1' : 'ITR-2';
    const letter = { i: 'P', h: 'H', f: 'F', d: 'C', x: 'C' }[m.who], status = I.STATUS.find(s => s[0] === m.who)[1];
    if (!m.name.trim()) bad(null, 'Enter the name of the client.');
    if (!/^[A-Z]{5}\d{4}[A-Z]$/.test(m.pan || '')) bad(null, 'PAN should look like ABCDE1234F.'); else if (m.pan[3] !== letter) bad(null, `The 4th letter of the PAN should be ${letter} for ${/^[AEIOUH]/.test(status) ? 'an' : 'a'} ${status === 'Individual' ? 'individual' : status}.`);
    if (!m.filed) note(null, 'Enter the filing date. Interest and late fee depend on it.');
    else if (m.filed > '2026-12-31') bad(null, 'A belated return is allowed only up to 31 December 2026. After that, use an updated return (ITR-U).');
    if (late && person(m) && m.regime === 'old') bad(null, 'The old regime is not allowed in a return filed after the due date.');
    if (m.who === 'd' && ['115BAA', '115BAB'].includes(m.opt)) note(null, `${m.opt} needs Form ${m.opt === '115BAA' ? '10-IC' : '10-ID'} on time.`);
    if (business && person(m) && m.regime === 'old') note(null, 'Business income: the old regime needs Form 10-IEA by the due date.');
    if (minimum && m.who !== 'x') note(null, minimum.kind === 'MAT' ? 'MAT needs Form 29B from a CA.' : 'AMT needs Form 29C from a CA.');
    if (carry.some(x => x.lost)) note(null, 'The return is late, so business and capital losses of this year cannot be carried forward.');

    return { m, out, used, sal, before, heads, bfUsed, unusedLoss: gti - sum(Object.values(before)) + bfUsed, setoff, carry, gti, via: { total: via.total, ccd2, auto, limited: via.limited }, ti, agri, tax: T, apart, apartTax, regular, minimum, credit, creditUsed, relief, totalTax, tds, advance, i234A: Math.round(i234A), i234B: Math.round(i234B), i234C: Math.round(i234C), interest, fee, sat, balance, refund: min0(-balance), pay: min0(balance), itr, late, flat, gains: { ...Object.fromEntries(GAINS.map(k => [k, h[k]])), vda }, os: { deductions: os.deductions }, partner: bp.partner, normal: o.normal, errors, notes };
  }
  // The same client under each choice of regime or tax option
  function compare(m) {
    const list = person(m) ? [['new', 'New regime'], ['old', 'Old regime']] : m.who === 'd' && ['Normal', '115BAA'].includes(m.opt) ? [['Normal', 'Normal rate'], ['115BAA', '115BAA, 22%']] : [];
    return list.map(([k, label]) => { const r = calc({ ...m, [person(m) ? 'regime' : 'opt']: k }); return { k, label, ti: r.ti, tax: r.totalTax, now: (person(m) ? m.regime : m.opt) === k, closed: k === 'old' && r.late }; });
  }
  return { calc, compare, num, inr };
})();
if (typeof module !== 'undefined') module.exports = Compute;
