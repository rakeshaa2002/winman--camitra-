/* CA Mitra, income from other sources. AY 2026-27 (FY 2025-26), Income-tax Act, 1961, sections 56 to 59.
   Dropdown list, field list and calc(form): plain data in, plain data out. No dependencies. */
const Other = (() => {
  const GROUPS = ['Common', 'Interest', 'Dividend', 'Provident fund', 'Gifts u/s 56(2)(x)', 'Rent', 'Winnings and special rates', 'Other income', 'Clubbed income', 'Pass-through income', 'Non-resident'];
  /* [code, group, name, section, item in Schedule OS, settings]
     rate: special rate in %. Missing = normal slab rates.
     box: extra amounts asked in Details. exp = expenses, dep = depreciation, paid = price paid, not = not allowed u/s 58.
     q: the return asks when it was received (5 periods). itr2: cannot go in ITR-1. nr: only for a non-resident. res: only for a resident. one: add once. */
  const LIST = [
    ['sb', 0, 'Bank Interest: savings account', '56', '1b(i)', {}],
    ['fd', 0, 'Bank Interest: fixed or recurring deposit', '56', '1b(ii)', {}],
    ['refund', 0, 'Interest on income-tax refund', '56', '1b(iii)', {}],
    ['div', 0, 'Dividends: shares and mutual funds', '56(2)(i)', '1a(i)', { box: ['exp'], q: 1 }],
    ['fam', 0, 'Family pension', '57(iia)', '1e', { one: 1 }],

    ['po', 1, 'Post office Interest: deposits, MIS, Senior Citizen Scheme', '56', '1b(ii)', {}],
    ['coop', 1, 'Co-operative society Interest', '56', '1b(ii)', {}],
    ['nsc', 1, 'NSC Interest', '56', '1b(ii)', {}],
    ['kvp', 1, 'KVP Interest', '56', '1b(ii)', {}],
    ['bond', 1, 'Interest on bonds, debentures and government securities', '56(2)(id)', '1b(ix)', { box: ['exp'] }],
    ['nbfc', 1, 'Interest from company, NBFC or housing finance deposit', '56', '1b(ix)', {}],
    ['loan', 1, 'Interest on loan given', '56', '1b(ix)', { box: ['exp'] }],
    ['sgb', 1, 'Interest on Sovereign Gold Bonds', '56', '1b(ix)', {}],
    ['comp', 1, 'Interest on compensation or enhanced compensation', '56(2)(viii)', '1b(ix)', { itr2: 1 }],
    ['forint', 1, 'Interest from outside India', '56', '1b(ix)', { itr2: 1 }],
    ['oint', 1, 'Interest: other', '56', '1b(ix)', { box: ['exp'] }],

    ['deemed', 2, 'Dividends: loan from a closely held company (deemed)', '2(22)(e)', '1a(ii)', { box: ['exp'], q: 1 }],
    ['buyback', 2, 'Dividends: share buyback', '2(22)(f)', '1a(iii)', { q: 1 }],
    ['fordiv', 2, 'Dividends: foreign company', '56(2)(i)', '1a(i)', { box: ['exp'], q: 1, itr2: 1 }],

    ['pf1', 3, 'PF Interest: government PF, own contribution above 2.5 lakh', '10(11), first proviso', '1b(v)', {}],
    ['pf2', 3, 'PF Interest: government PF, above 5 lakh, no employer contribution', '10(11), second proviso', '1b(vi)', {}],
    ['pf3', 3, 'PF Interest: EPF, own contribution above 2.5 lakh', '10(12), first proviso', '1b(vii)', {}],
    ['pf4', 3, 'PF Interest: EPF, above 5 lakh, no employer contribution', '10(12), second proviso', '1b(viii)', {}],
    ['pf5', 3, 'PF Interest: EPF withdrawn early, on own contribution', '56', '1b(ix)', {}],
    ['pf6', 3, 'PF: accumulated balance of EPF withdrawn early', '111', '2c', { rate: 'as per s.111', itr2: 1 }],

    ['gmoney', 4, 'Gifts taxable: money received', '56(2)(x)(a)', '1d(i)', {}],
    ['gland', 4, 'Gifts taxable: land or building received free', '56(2)(x)(b)(A)', '1d(ii)', { amt: 'Stamp duty value' }],
    ['gland2', 4, 'Gifts taxable: land or building bought below stamp value', '56(2)(x)(b)(B)', '1d(iii)', { amt: 'Stamp duty value', box: ['paid'] }],
    ['gprop', 4, 'Gifts taxable: shares, jewellery or other property received free', '56(2)(x)(c)(A)', '1d(iv)', { amt: 'Fair market value' }],
    ['gprop2', 4, 'Gifts taxable: shares, jewellery or other property bought below value', '56(2)(x)(c)(B)', '1d(v)', { amt: 'Fair market value', box: ['paid'] }],

    ['plant', 5, 'Rental income: machinery, plant or furniture', '56(2)(ii)', '1c', { box: ['exp', 'dep'] }],
    ['plantb', 5, 'Rental income: machinery together with building', '56(2)(iii)', '1c', { box: ['exp', 'dep'] }],
    ['vland', 5, 'Rental income: vacant land', '56', '1e', { box: ['exp'] }],
    ['sublet', 5, 'Rental income: sub-letting', '56', '1e', { box: ['exp'] }],

    ['lottery', 6, 'Winnings: lottery, card game, betting, horse race', '115BB', '2a(i)', { rate: 30, q: 1, itr2: 1 }],
    ['game', 6, 'Winnings: online games, net', '115BBJ', '2a(ii)', { rate: 30, q: 1, itr2: 1 }],
    ['race', 6, 'Race horses: owning and keeping', '56, 74A', '8', { box: ['exp', 'not'], itr2: 1, one: 1, own: 1 }],
    ['s68', 6, 'Unexplained: cash credit', '68, 115BBE', '2b', { rate: 60, itr2: 1 }],
    ['s69', 6, 'Unexplained: investment', '69, 115BBE', '2b', { rate: 60, itr2: 1 }],
    ['s69a', 6, 'Unexplained: money or jewellery', '69A, 115BBE', '2b', { rate: 60, itr2: 1 }],
    ['s69b', 6, 'Unexplained: investment not fully shown in books', '69B, 115BBE', '2b', { rate: 60, itr2: 1 }],
    ['s69c', 6, 'Unexplained: expenditure', '69C, 115BBE', '2b', { rate: 60, itr2: 1 }],
    ['s69d', 6, 'Unexplained: hundi borrowing or repayment not through bank', '69D, 115BBE', '2b', { rate: 60, itr2: 1 }],
    ['patent', 6, 'Royalty from patent registered in India', '115BBF', '2d(xvii)', { rate: 10, itr2: 1, res: 1 }],
    ['carbon', 6, 'Carbon credit transfer', '115BBG', '2d(xviii)', { rate: 10, itr2: 1 }],
    ['gdr', 6, 'Dividends: GDR, resident employee', '115ACA', '2d(xi)', { rate: 10, itr2: 1, res: 1 }],

    ['ret1', 7, 'Section 89A - Income from retirement benefit a/c: notified country', '89A', '1e', { q: 1 }],
    ['ret2', 7, 'Income from foreign retirement benefit a/c: other country', '56', '1e', { itr2: 1 }],
    ['ret3', 7, 'Section 89A - Income on which relief was taken earlier', '89A', '1e', { itr2: 1 }],
    ['advance', 7, 'Advance forfeited on sale of a capital asset', '56(2)(ix)', '1e', {}],
    ['termin', 7, 'Compensation on ending or changing employment', '56(2)(xi)', '1e', {}],
    ['trust', 7, 'REIT or InvIT: specified sum', '56(2)(xii)', '1e', { itr2: 1 }],
    ['lic', 7, 'Life insurance policy amount, taxable', '56(2)(xiii)', '1e', {}],
    ['keyman', 7, 'Keyman insurance amount', '56(2)(iv)', '1e', {}],
    ['fees', 7, 'Fees: sitting, exam or occasional commission', '56', '1e', { box: ['exp'] }],
    ['mp', 7, 'MP or MLA salary', '56', '1e', {}],
    ['roy', 7, 'Royalty or article income, occasional', '56', '1e', { box: ['exp'] }],
    ['foragri', 7, 'Agricultural income from outside India', '56', '1e', { box: ['exp'], itr2: 1 }],
    ['s59', 7, 'Earlier deduction recovered', '59', '5', { itr2: 1 }],
    ['oth', 7, 'Other', '56', '1e', { box: ['exp', 'not'], name: 1 }],

    ['minor', 8, "Minor child's income", '64(1A)', 'As per its nature', { box: [], name: 1 }],
    ['club', 8, "Other person's income", '60 to 64', 'As per its nature', { box: ['exp'], name: 1 }],

    ['ptint', 9, 'REIT, InvIT or AIF: interest', '115UA, 115UB', '1b(iv)', { itr2: 1 }],
    ['ptdiv', 9, 'REIT, InvIT or AIF: dividend', '115UA, 115UB', '1a(i)', { itr2: 1, q: 1 }],
    ['ptoth', 9, 'REIT, InvIT or AIF: other income', '115UA, 115UB', '1e', { itr2: 1 }],

    ['nrdiv', 10, 'Non-resident: dividend from an Indian company', '115A(1)(a)(i)', '2d(i)', { rate: 20, q: 1 }],
    ['nrifsc', 10, 'Non-resident: dividend from an IFSC unit', '115A(1)(a)(A), proviso', '2d(ia)', { rate: 10, q: 1 }],
    ['nrint', 10, 'Non-resident: interest on foreign currency loan', '115A(1)(a)(ii)', '2d(ii)', { rate: 20 }],
    ['nridf', 10, 'Non-resident: interest from infrastructure debt fund', '115A(1)(a)(iia)', '2d(iii)', { rate: 5 }],
    ['nrlc5', 10, 'Non-resident: interest u/s 194LC, 5%', '115A(1)(a)(iiaa)', '2d(iv)', { rate: 5 }],
    ['nrlc4', 10, 'Non-resident: interest u/s 194LC, IFSC bonds, 4%', '115A(1)(a)(iiaa)', '2d(xvi)', { rate: 4 }],
    ['nrlc9', 10, 'Non-resident: interest u/s 194LC, IFSC bonds, 9%', '115A(1)(a)(iiaa)', '2d(xxi)', { rate: 9 }],
    ['nrld', 10, 'Non-resident: interest u/s 194LD', '115A(1)(a)(iiab)', '2d(v)', { rate: 5 }],
    ['nrlba', 10, 'Non-resident: business trust interest u/s 194LBA', '115A(1)(a)(iiac)', '2d(vi)', { rate: 5 }],
    ['nrunit', 10, 'Non-resident: mutual fund units bought in foreign currency', '115A(1)(a)(iii)', '2d(vii)', { rate: 20 }],
    ['nrroy', 10, 'Non-resident: royalty or technical fees', '115A(1)(b)', '2d(viii)', { rate: 20 }],
    ['nrbond', 10, 'Non-resident: interest on foreign currency bonds', '115AC', '2d(ix)', { rate: 10 }],
    ['nrgdr', 10, 'Non-resident: GDR dividend', '115AC', '2d(x)', { rate: 10, q: 1 }],
    ['nrsport', 10, 'Non-resident: sportsman or entertainer income', '115BBA', '2d(xiv)', { rate: 20 }],
    ['nrinv', 10, 'Non-resident: NRI investment income', '115E', '2d(xix)', { rate: 20 }],
    ['nrdtaa', 10, 'Non-resident: income taxed at a treaty (DTAA) rate', '90', '2f', { rate: 'as per treaty', name: 1 }]]
    .map(([k, g, label, sec, os, o]) => ({ k, group: GROUPS[g], label, sec, os, ...o, itr2: !!(o.itr2 || g === 10), nr: g === 10 }));
  const ITEM = Object.fromEntries(LIST.map(d => [d.k, d]));
  const BOX = { exp: 'Expenses', dep: 'Depreciation', paid: 'Price paid', not: 'Not allowed u/s 58' };
  const EXPNAME = { div: 'Interest paid on loan for it', deemed: 'Interest paid on loan for it', fordiv: 'Interest paid on loan for it' };
  const PERIODS = ['Up to 15 Jun', '16 Jun to 15 Sep', '16 Sep to 15 Dec', '16 Dec to 15 Mar', '16 to 31 Mar'];

  const num = v => { const n = Math.round(Number(String(v ?? '').replace(/[,\s₹]/g, ''))); return Number.isFinite(n) && n > 0 ? n : 0; };
  const inr = n => (n < 0 ? '-' : '') + Math.abs(Math.round(n)).toLocaleString('en-IN');
  const menu = status => LIST.filter(d => status === 'nr' ? !d.res : !d.nr).sort((a, b) => a.label.localeCompare(b.label));
  const row = (k, v = '') => ({ k, v, from: '', exp: '', dep: '', paid: '', not: '', q: ['', '', '', '', ''] });
  const empty = () => ({ regime: 'new', status: 'res', form: 'ITR-1', rows: [] });

  function calc(f) {
    const old = f.regime === 'old', errors = [], notes = [];
    const bad = (i, text) => errors.push({ i, text }), note = (i, text) => notes.push({ i, text });
    const R = f.rows.map(r => ({ ...r, d: ITEM[r.k], v: num(r.v), exp: num(r.exp), dep: num(r.dep), paid: num(r.paid), not: num(r.not) }));
    const sum = (ks, p = 'v') => R.filter(r => ks.includes(r.k)).reduce((t, r) => t + r[p], 0);

    // s.56(2)(x): nothing is taxed up to 50,000. Above it, the whole amount is taxed, or the whole difference if a price was paid.
    const money = sum(['gmoney']), free = sum(['gprop']), gap = R.filter(r => r.k === 'gprop2').reduce((t, r) => t + Math.max(0, r.v - r.paid), 0);
    const incomeOf = r => {
      if (r.k === 'gmoney') return money > 50000 ? r.v : 0;
      if (r.k === 'gprop') return free > 50000 ? r.v : 0;
      if (r.k === 'gprop2') return gap > 50000 ? Math.max(0, r.v - r.paid) : 0;
      if (r.k === 'gland') return r.v > 50000 ? r.v : 0;
      if (r.k === 'gland2') return r.v - r.paid > Math.max(50000, r.paid * 0.1) ? r.v - r.paid : 0;
      return r.v;
    };
    const lines = R.map((r, i) => {
      const income = incomeOf(r), q = (r.q || []).reduce((t, x) => t + num(x), 0);
      if (r.d.group.startsWith('Gifts') && r.v) note(i, income ? 'Do not add gifts from relatives, on marriage, or by will.' : 'Not taxed, because it is within the limit.');
      if (!r.v) bad(i, 'Enter the amount, or remove the line.');
      if (r.d.name && !String(r.from || '').trim()) bad(i, 'Open Details and enter the name.');
      if (r.d.q && q && q !== r.v) bad(i, `Dates add up to ${inr(q)}, but the amount is ${inr(r.v)}.`);
      if (r.d.q && !q && r.v) note(i, 'Open Details and add when it was received. The return asks for it.');
      return { income, special: r.d.rate !== undefined, own: !!r.d.own };
    });
    for (const d of LIST.filter(d => d.one)) if (R.filter(r => r.k === d.k).length > 1) bad(R.findIndex(r => r.k === d.k), 'Add this only once.');

    const normal = lines.reduce((t, l) => t + (l.special || l.own ? 0 : l.income), 0);
    // s.57 and clause 10(32)
    const deductions = [], less = (label, v) => { if (v) deductions.push([label, v]); };
    const divs = ['div', 'deemed', 'fordiv'], divExp = sum(divs, 'exp'), divCap = Math.round(sum(divs) * 0.2);
    less('Interest on loan for dividend', Math.min(divExp, divCap));
    if (divExp > divCap) note(R.findIndex(r => divs.includes(r.k) && r.exp), `Loan interest is limited to 20% of dividend: ${inr(divCap)}.`);
    const fam = sum(['fam']);
    less('Family pension deduction', Math.min(Math.round(fam / 3), old ? 15000 : 25000));
    less('50% of interest on compensation', Math.round(sum(['comp']) / 2));
    const minors = R.filter(r => r.k === 'minor');
    if (old) less('Minor child exemption, 1,500 each', minors.reduce((t, r) => t + Math.min(1500, r.v), 0));
    const plain = R.filter(r => r.d.box?.includes('exp') && !divs.includes(r.k) && !r.d.own);
    less('Expenses', plain.reduce((t, r) => t + (r.v ? r.exp : 0), 0));
    less('Depreciation', plain.reduce((t, r) => t + (r.v ? r.dep : 0), 0));
    const added = plain.reduce((t, r) => t + r.not, 0);
    const less57 = deductions.reduce((t, x) => t + x[1], 0), net = normal - less57 + added;

    const special = {};
    R.forEach((r, i) => { if (lines[i].special && r.v) { const s = special[r.d.rate] ??= { rate: r.d.rate, amount: 0 }; s.amount += r.v; } });
    const specials = Object.values(special), specialTotal = specials.reduce((t, s) => t + s.amount, 0);
    const horse = R.find(r => r.d.own), race = horse ? horse.v - horse.exp + horse.not : 0;
    if (race < 0) note(R.indexOf(horse), 'Loss: carry forward for 4 years, only against race horse income.');
    const total = net + specialTotal + Math.max(0, race);

    if (f.status === 'nr' && sum(divs)) note(R.findIndex(r => divs.includes(r.k)), 'For a non-resident, use the items that start with Non-resident.');
    const needs2 = R.some(r => r.v && (r.d.itr2 || (r.d.box?.length && (r.exp || r.dep || r.not)))) || f.status === 'nr';
    // Totals by Schedule OS item. The return takes savings, deposit and refund interest once each.
    const schedule = {};
    R.forEach((r, i) => { if (lines[i].income) schedule[r.d.os] = (schedule[r.d.os] || 0) + lines[i].income; });
    return { lines, normal, deductions, less57, added, net, specials, specialTotal, race, total, needsItr2: needs2, savings: sum(['sb']), deposits: sum(['fd', 'po', 'coop']), schedule, errors, notes };
  }
  return { GROUPS, LIST, ITEM, BOX, EXPNAME, PERIODS, menu, row, empty, calc, num, inr };
})();
if (typeof module !== 'undefined') module.exports = Other;
