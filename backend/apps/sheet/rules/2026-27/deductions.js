/* CA Mitra, deductions under Chapter VI-A. AY 2026-27 (FY 2025-26), Income-tax Act, 1961.
   Dropdown list and calc(form): plain data in, plain data out. No dependencies. */
const Deductions = (() => {
  const WHO = [['ind', 'Individual'], ['huf', 'HUF'], ['firm', 'Partnership firm or LLP'], ['co', 'Domestic company'], ['coop', 'Co-operative society'], ['aop', 'AOP, BOI or other']];
  // Boxes in the … window: code: [label, type]. type: n = amount, t = text, d = date, c = tick
  const BOX = {
    policy: ['Policy or account number', 't'], pran: ['PRAN', 't'], insurer: ['Insurance company', 't'], senior: ['Patient or insured person is 60 or above', 'c'],
    lender: ['Bank or lender', 't'], account: ['Loan account number', 't'], date: ['Loan sanction date', 'd'], loan: ['Loan amount', 'n'], balance: ['Balance on 31 March', 'n'], stamp: ['Stamp duty value of house', 'n'], vehicle: ['Vehicle registration number', 't'],
    donee: ['Name of donee', 't'], address: ['Address of donee', 't'], pan: ['PAN of donee', 't'], ref: ['Transaction reference number', 't'], ifsc: ['IFSC of bank', 't'], cash: ['Part paid in cash', 'n'], arn: ['Donation reference number (ARN)', 't'], clause: ['Clause of 80GGA', 't'],
    party: ['Name of party or trust', 't'], ppan: ['PAN of party or trust', 't'], paid: ['Date of payment', 'd'],
    severe: ['Severe disability (80% or more)', 'c'], relation: ['Relation', 't'], dpan: ['PAN of dependant', 't'], aadhaar: ['Aadhaar of dependant', 't'], ia: ['Form 10-IA acknowledgement number', 't'], iadate: ['Form 10-IA filing date', 'd'], udid: ['UDID number', 't'],
    disease: ['Name of disease', 't'], back: ['Amount received from insurer or employer', 'n'], months: ['Months of rent', 'n'], ba: ['Form 10BA acknowledgement number', 't'],
    audit: ['Report form acknowledgement number', 't'], start: ['Date of incorporation', 'd'], cert: ['DPIIT certificate number', 't'] };
  const LOAN = ['lender', 'account', 'date', 'loan', 'balance'], DON = ['donee', 'address', 'pan', 'ref', 'ifsc', 'cash'];
  const P = ['ind', 'huf'], I = ['ind'], ALL = WHO.map(w => w[0]);
  /* [code, name, who, settings]
     both: allowed in the new regime too. box: … window. need: the return asks for these. itr: lowest return form (1, 2 or 3).
     due: only if the return is filed by the due date, s.80AC. res: only for a resident. one: add once. auto: amount fills by itself. amt: what to type. */
  const c80 = (k, l, who = P) => [k, '80C: ' + l, who, { box: ['policy'], need: ['policy'], g: 'c' }];
  const LIST = [
    c80('li', 'Life insurance premium'), c80('epf', 'Employee PF (EPF)', I), c80('ppf', 'Public Provident Fund (PPF)'), c80('elss', 'ELSS tax saving mutual fund'), c80('principal', 'Home loan principal repaid'),
    c80('stamp', 'Stamp duty and registration of house'), c80('tuition', 'Children tuition fees', I), c80('fd5', 'Tax saving fixed deposit, 5 years'), c80('nsc', 'NSC, with interest reinvested'), c80('ssy', 'Sukanya Samriddhi account', I),
    c80('scss', 'Senior Citizen Savings Scheme', I), c80('potd', 'Post office time deposit, 5 years', I), c80('ulip', 'ULIP'), c80('annuity', 'Deferred annuity', I), c80('supf', 'Superannuation fund', I), c80('nabard', 'NABARD bonds'), c80('tier2', 'NPS Tier II, Central Government employee', I), c80('c80o', 'Other eligible investment'),
    ['ccc', '80CCC: Pension fund of LIC or other insurer', I, { box: ['policy'], need: ['policy'], g: 'c' }],
    ['ccd1', '80CCD(1): Own contribution to NPS', I, { box: ['pran'], need: ['pran'], g: 'c' }],
    ['ccd1b', '80CCD(1B): Own contribution to NPS, extra 50,000', I, { box: ['pran'], need: ['pran'] }],
    ['ccd2', "80CCD(2): Employer's contribution to NPS", I, { both: 1, one: 1 }],
    ['cch1', '80CCH(1): Own contribution to Agniveer Corpus Fund', I, { one: 1 }],
    ['cch2', '80CCH(2): Government contribution to Agniveer Corpus Fund', I, { both: 1, one: 1 }],
    ['d1', '80D: Health insurance, self, spouse and children', P, { box: ['insurer', 'policy', 'senior'], need: ['insurer', 'policy'] }],
    ['d2', '80D: Health insurance, parents', I, { box: ['insurer', 'policy', 'senior'], need: ['insurer', 'policy'] }],
    ['dc1', '80D: Preventive health check-up, self and family', P, { one: 1 }],
    ['dc2', '80D: Preventive health check-up, parents', I, { one: 1 }],
    ['dm1', '80D: Medical expenses, senior citizen, self or spouse', P, { one: 1 }],
    ['dm2', '80D: Medical expenses, senior citizen parents', I, { one: 1 }],
    ['dd', '80DD: Dependant with disability', P, { auto: 1, res: 1, one: 1, box: ['severe', 'relation', 'dpan', 'aadhaar', 'ia', 'iadate', 'udid'], need: ['relation', 'ia'] }],
    ['ddb', '80DDB: Treatment of specified disease', P, { res: 1, one: 1, box: ['disease', 'senior', 'back'], need: ['disease'] }],
    ['e', '80E: Interest on education loan', I, { box: LOAN, need: LOAN }],
    ['ee', '80EE: Interest on home loan, sanctioned in FY 2016-17', I, { one: 1, box: LOAN, need: LOAN }],
    ['eea', '80EEA: Interest on affordable home loan, sanctioned April 2019 to March 2022', I, { one: 1, box: [...LOAN, 'stamp'], need: [...LOAN, 'stamp'] }],
    ['eeb', '80EEB: Interest on electric vehicle loan', I, { one: 1, box: [...LOAN, 'vehicle'], need: LOAN }],
    ['g1', '80G: Donation, 100% deduction, no limit', ALL, { box: DON, need: ['donee', 'pan'] }],
    ['g2', '80G: Donation, 50% deduction, no limit', ALL, { box: DON, need: ['donee', 'pan'] }],
    ['g3', '80G: Donation, 100% deduction, with limit', ALL, { box: DON, need: ['donee', 'pan'] }],
    ['g4', '80G: Donation, 50% deduction, with limit', ALL, { box: [...DON, 'arn'], need: ['donee', 'pan', 'arn'] }],
    ['gg', '80GG: Rent paid, no HRA received', I, { one: 1, amt: 'Rent paid in the year', box: ['months', 'ba'], need: ['months', 'ba'] }],
    ['gga', '80GGA: Donation for scientific research or rural development', ALL, { box: ['clause', ...DON], need: ['clause', 'donee', 'pan'] }],
    ['ggb', '80GGB: Political contribution by a company', ['co'], { itr: 3, box: ['party', 'ppan', 'paid', 'ref', 'ifsc', 'cash'], need: ['party', 'ppan', 'paid', 'ref'] }],
    ['ggc', '80GGC: Political contribution', ['ind', 'huf', 'firm', 'coop', 'aop'], { box: ['party', 'ppan', 'paid', 'ref', 'ifsc', 'cash'], need: ['party', 'ppan', 'paid', 'ref'] }],
    ['ia', '80-IA: Infrastructure, power and other undertakings', ALL, { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['iab', '80-IAB: Developer of special economic zone', ALL, { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['iac', '80-IAC: Eligible start-up', ['firm', 'co'], { itr: 3, due: 1, box: ['start', 'cert', 'audit'], need: ['start', 'cert', 'audit'] }],
    ['ib', '80-IB: Certain industrial undertakings', ALL, { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['iba', '80-IBA: Affordable housing projects', ALL, { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['ic', '80-IC: Undertakings in special category states', ALL, { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['ie', '80-IE: Undertakings in north-eastern states', ALL, { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['jja', '80JJA: Business of processing bio-degradable waste', ALL, { itr: 3, due: 1 }],
    ['jjaa', '80JJAA: Deduction for Additional employee cost', ALL, { both: 1, itr: 3, due: 1, amt: 'Additional employee cost', box: ['audit'], need: ['audit'] }],
    ['la1', '80LA(1): Offshore banking unit', ['co'], { itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['la1a', '80LA(1A): Unit in IFSC', ALL, { both: 1, itr: 3, due: 1, box: ['audit'], need: ['audit'] }],
    ['m', '80M: Dividend passed on to shareholders', ['co'], { both: 1, itr: 3, due: 1, one: 1 }],
    ['p', '80P: Income of co-operative society', ['coop'], { itr: 3, due: 1 }],
    ['qqb', '80QQB: Royalty of an author', I, { itr: 2, due: 1, res: 1, box: ['audit'], need: ['audit'] }],
    ['rrb', '80RRB: Royalty on patent', I, { itr: 2, due: 1, res: 1, box: ['audit'], need: ['audit'] }],
    ['tta', '80TTA: Savings account interest', P, { auto: 1, one: 1 }],
    ['ttb', '80TTB: Interest of senior citizen', I, { auto: 1, one: 1, res: 1 }],
    ['u', '80U: Client with disability', I, { auto: 1, one: 1, res: 1, box: ['severe', 'ia', 'iadate', 'udid'], need: ['ia'] }]]
    .map(([k, label, who, o]) => ({ k, label, who, box: [], need: [], itr: 1, ...o }));
  const ITEM = Object.fromEntries(LIST.map(d => [d.k, d]));

  const num = v => { const n = Math.round(Number(String(v ?? '').replace(/[,\s₹]/g, ''))); return Number.isFinite(n) && n > 0 ? n : 0; };
  const inr = n => Math.round(n).toLocaleString('en-IN');
  const menu = f => LIST.filter(d => d.who.includes(f.who) && !(d.res && !f.resident));
  const row = (k, v = '') => ({ k, v });
  /* Given by the main sheet: who, regime (for a company, new = 115BAA or 115BAB), age, resident, onTime, employer (govt or other),
     gti = gross total income without special-rate income and capital gains u/s 111A, 112, 112A, basicDa, salary171 = salary u/s 17(1), hra = HRA exemption claimed,
     business = has business income, savings and deposits = interest shown under other sources */
  const empty = () => ({ who: 'ind', regime: 'new', age: 30, resident: true, onTime: true, employer: 'other', gti: '', basicDa: '', salary171: '', hra: false, business: false, savings: '', deposits: '', rows: [] });

  function calc(f) {
    const old = f.regime === 'old' || f.who === 'firm', gti = num(f.gti), pay = num(f.basicDa), senior = f.who === 'ind' && f.age >= 60 && f.resident;
    const R = f.rows.map(r => ({ ...r, d: ITEM[r.k], paid: num(r.v) })), out = R.map(() => 0), notes = [], errors = [];
    const note = (i, text) => notes.push({ i, text }), bad = (i, text) => errors.push({ i, text });
    const on = R.map((r, i) => {
      if (!r.d.who.includes(f.who) || r.d.res && !f.resident) { note(i, 'Not allowed for this client.'); return false; }
      if (!old && !r.d.both) { note(i, 'Not allowed in the new regime. Saved for comparison.'); return false; }
      if (r.d.due && !f.onTime) { note(i, 'Not allowed, because the return is filed after the due date (s.80AC).'); return false; }
      return true;
    });
    // Shares one limit between the rows, in order
    const share = (ks, limit, amount = r => r.paid) => { let left = limit; R.forEach((r, i) => { if (!on[i] || !(typeof ks === 'function' ? ks(r) : ks.includes(r.k))) return;
      const want = amount(r); out[i] = Math.min(want, left); left -= out[i]; if (want > out[i]) note(i, `Limited to ${inr(out[i])}.`); }); return limit - left; };
    const has = k => R.findIndex((r, i) => r.k === k && on[i]);

    // 80C, 80CCC and 80CCD(1) together 1,50,000. 80CCD(1): 10% of salary, or 20% of gross total income if there is no salary
    const ccd1 = Math.round(pay ? pay * 0.1 : gti * 0.2);
    let ccdLeft = ccd1;
    share(r => r.d.g === 'c', 150000, r => { if (r.k !== 'ccd1') return r.paid; const v = Math.min(r.paid, ccdLeft); ccdLeft -= v; return v; });
    share(['ccd1b'], 50000);
    share(['ccd2'], Math.round(pay * (old && f.employer !== 'govt' ? 0.10 : 0.14)));
    if (has('ccd2') >= 0 && !pay) note(has('ccd2'), 'Enter basic and DA in the salary form.');
    share(['cch1', 'cch2'], Math.round(num(f.salary171) * 0.462));

    // 80D: 25,000 for the family and 25,000 for parents, 50,000 where a senior citizen is covered. Check-up up to 5,000 in all, inside the limit
    let check = 5000;
    for (const [ks, own] of [[['d1', 'dc1', 'dm1'], true], [['d2', 'dc2', 'dm2'], false]]) {
      const old60 = own && senior || R.some((r, i) => on[i] && ks.includes(r.k) && (r.senior || r.k.startsWith('dm')));
      share(ks, old60 ? 50000 : 25000, r => { if (!r.k.startsWith('dc')) return r.paid; const v = Math.min(r.paid, check); check -= v; return v; });
    }
    const flat = (k, v) => { const i = has(k); if (i >= 0) out[i] = v; }, cap = (k, limit, amount) => { if (has(k) >= 0) share([k], limit, amount); };
    for (const k of ['dd', 'u']) { const i = has(k); if (i >= 0) out[i] = R[i].severe ? 125000 : 75000; }
    const ddb = has('ddb'); if (ddb >= 0) cap('ddb', R[ddb].senior ? 100000 : 40000, r => Math.max(0, r.paid - num(r.back)));
    share(['e'], Infinity); cap('ee', 50000); cap('eea', 150000); cap('eeb', 150000);
    cap('qqb', 300000); cap('rrb', 300000);
    flat('tta', senior ? 0 : Math.min(10000, num(f.savings))); if (has('tta') >= 0 && senior) note(has('tta'), 'Senior citizens use 80TTB instead.');
    flat('ttb', senior ? Math.min(50000, num(f.savings) + num(f.deposits)) : 0); if (has('ttb') >= 0 && !senior) note(has('ttb'), 'Only for a resident aged 60 or above.');
    share(['jjaa'], Infinity, r => Math.round(r.paid * 0.3));
    share(['ia', 'iab', 'iac', 'ib', 'iba', 'ic', 'ie', 'jja', 'la1', 'la1a', 'm', 'p'], Infinity);

    // Donations: cash above 2,000 is not allowed in 80G and 80GGA. No cash at all for political contributions
    const given = r => r.paid - Math.min(r.paid, num(r.cash)) + (num(r.cash) > 2000 ? 0 : Math.min(r.paid, num(r.cash)));
    if (f.business) R.forEach((r, i) => { if (r.k === 'gga' && on[i]) note(i, 'Not allowed with business income. Claim it u/s 35 in business.'); }); else share(['gga'], Infinity, given);
    share(['ggb', 'ggc'], Infinity, r => r.paid - Math.min(r.paid, num(r.cash)));

    // 80GG and 80G use the income left after the other deductions
    const total = () => out.reduce((t, v) => t + v, 0);
    const gg = has('gg');
    if (gg >= 0) { const left = Math.max(0, gti - total());
      if (f.hra) note(gg, 'Not allowed for the months HRA is claimed.');
      else { const m = Math.min(12, num(R[gg].months)); out[gg] = Math.max(0, Math.round(Math.min(5000 * m, left * 0.25, R[gg].paid - left * 0.1 * m / 12))); note(gg, `Lowest of 5,000 a month, 25% of income, and rent less 10% of income: ${inr(out[gg])}.`); } }
    const limit = Math.round(Math.max(0, gti - total()) * 0.1);
    share(['g1'], Infinity, given); share(['g2'], Infinity, r => Math.round(given(r) * 0.5));
    const used = share(['g3'], limit, given); share(['g4'], Math.round((limit - used) * 0.5), r => Math.round(given(r) * 0.5));

    R.forEach((r, i) => {
      const cash = num(r.cash);
      if (!r.d.auto && !r.paid) bad(i, 'Enter the amount, or remove the row.');
      if (cash > r.paid) bad(i, 'Cash cannot be more than the amount.');
      if (on[i] && cash > 0 && ['ggb', 'ggc'].includes(r.k)) note(i, 'Cash is not allowed.');
      if (on[i] && cash > 2000 && /^g[1-4]$|^gga$/.test(r.k)) note(i, 'Cash above 2,000 is not allowed.');
      const range = { ee: ['2016-04-01', '2017-03-31'], eea: ['2019-04-01', '2022-03-31'], eeb: ['2019-04-01', '2023-03-31'] }[r.k];
      if (range && r.date && (r.date < range[0] || r.date > range[1])) bad(i, 'Loan sanction date is outside the allowed period.');
      if (r.k === 'ee' && num(r.loan) > 3500000) bad(i, 'Loan cannot be more than 35 lakh.');
      if (r.k === 'eea' && num(r.stamp) > 4500000) bad(i, 'Stamp duty value cannot be more than 45 lakh.');
      if (r.k === 'iac' && r.start && r.start <= '2016-04-01') bad(i, 'The start-up must be incorporated after 1 April 2016.');
      const miss = out[i] ? r.d.need.filter(b => !String(r[b] ?? '').trim()).map(b => BOX[b][0]) : [];
      if (miss.length) note(i, `The return also asks for: ${miss.join(', ')}.`);
    });
    if (has('ee') >= 0 && has('eea') >= 0) bad(has('eea'), 'Claim only one: 80EE or 80EEA.');
    for (const d of LIST) if (d.one && R.filter(r => r.k === d.k).length > 1) bad(R.findLastIndex(r => r.k === d.k), 'Add this only once.');
    const sum = total(), allowed = Math.min(sum, gti);
    return { rows: out, sum, total: allowed, limited: sum > gti, limit80G: limit, form: Math.max(1, ...R.map(r => r.d.itr)), errors, notes };
  }
  return { WHO, BOX, LIST, ITEM, menu, row, empty, calc, num, inr };
})();
if (typeof module !== 'undefined') module.exports = Deductions;
