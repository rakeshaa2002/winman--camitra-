/* CA Mitra computation sheet: every row of every dropdown. AY 2026-27 (FY 2025-26), Income-tax Act, 1961.
   Who: i = individual, h = HUF, f = firm or LLP, d = domestic company, x = foreign company. */
const Items = (() => {
  const O = typeof require !== 'undefined' ? require('./other.js') : Other, D = typeof require !== 'undefined' ? require('./deductions.js') : Deductions;
  const STATUS = [['i', 'Individual'], ['h', 'HUF'], ['f', 'Partnership firm or LLP'], ['d', 'Domestic company'], ['x', 'Foreign company']];
  const SECTIONS = [['sal', 'Income from Salaries', 'i'], ['hp', 'Income from House Property', 'ihfdx'], ['trust', 'Charitable income, section 11', 'd'], ['bp', 'Profits and gains of Business or Profession', 'ihfdx'], ['cg', 'Capital Gains', 'ihfdx'],
    ['os', 'Income from other sources', 'ihfdx'], ['bf', 'Losses brought forward', 'ihfdx'], ['via', 'Deductions under Chapter VI-A', 'ihfdx'], ['ex', 'Exempt and agricultural income', 'ihfdx'], ['mat', 'Book profit for MAT', 'dx'], ['rel', 'Reliefs and tax credits', 'ihfdx'], ['paid', 'Taxes paid', 'ihfdx']];
  // Inflation index, from the year of purchase
  const CII = { '2001-02 or earlier': 100, '2002-03': 105, '2003-04': 109, '2004-05': 113, '2005-06': 117, '2006-07': 122, '2007-08': 129, '2008-09': 137, '2009-10': 148, '2010-11': 167, '2011-12': 184, '2012-13': 200, '2013-14': 220, '2014-15': 240, '2015-16': 254, '2016-17': 264, '2017-18': 272, '2018-19': 280, '2019-20': 289, '2020-21': 301, '2021-22': 317, '2022-23': 331, '2023-24': 348, 'April to 22 July 2024': 363, 'After 22 July 2024': 0 };

  /* Field: [code, label, type, more]. type n = amount, t = text, c = tick, d = date, p = percent, or a list of choices. more = shown after pressing … */
  const n = (k, l, more) => [k, l, 'n', more], t = (k, l) => [k, l, 't', 1], c = (k, l, more) => [k, l, 'c', more];
  const LIST = [];
  // sign: + adds, - reduces. one: add once. o: other settings used by compute.js
  const add = (s, who, k, label, fields = [n('v', 'Amount')], o = {}) => LIST.push({ s, who, k: s + '.' + k, label, fields, sign: '+', ...o });

  // Salary
  add('sal', 'i', 'f16', 'Salary as per Form 16, total', [n('v', 'Salary u/s 17(1), item 1(a)'), n('basic', 'Of this, basic and DA'), n('nps', "Of this, employer's NPS contribution"), n('hra', 'Of this, HRA received', 1), n('npsOk', 'NPS deduction allowed, item 10(f)', 1), n('b', 'Perquisites u/s 17(2), item 1(b)', 1), n('c', 'Profits in lieu u/s 17(3), item 1(c)', 1), t('emp', 'Employer'), t('tan', 'TAN of employer')]);
  for (const [k, l] of [['basic', 'Basic salary'], ['da', 'Dearness allowance, counts for retirement'], ['da2', 'Dearness allowance, does not count for retirement'], ['hra', 'House rent allowance (HRA) received'], ['nps', "Employer's contribution to NPS"], ['allow', 'Bonus, commission and other taxable allowances'], ['special', 'Special allowance'], ['ot', 'Overtime'], ['lta', 'Leave travel allowance'], ['edu', 'Children education and hostel allowance'], ['duty', 'Travel or conveyance allowance for duty'], ['trans', 'Transport allowance'], ['entall', 'Entertainment allowance'],
    ['pen', 'Pension'], ['cpen', 'Commuted pension'], ['grat', 'Gratuity'], ['leave', 'Leave encashment'], ['arr', 'Arrears of salary'], ['adv', 'Advance salary'], ['ups', 'UPS lump sum'], ['oth', 'Other salary'],
    ['house', 'Perquisite: house given by employer'], ['car', 'Perquisite: car given by employer'], ['loan', 'Perquisite: interest-free or cheap loan'], ['esop', 'Perquisite: ESOP or sweat equity shares'], ['epf', 'Perquisite: employer PF, NPS and superannuation above 7.5 lakh'], ['gift', 'Perquisite: gifts'], ['meal', 'Perquisite: free meals'], ['school', 'Perquisite: school fees paid by employer'], ['help', 'Perquisite: domestic help, gas, electricity, water'], ['club', 'Perquisite: club, credit card and holidays'], ['asset', 'Perquisite: use or purchase of employer assets'], ['ptx', 'Perquisite: tax paid by employer'], ['perq', 'Perquisite: other'],
    ['vrs', 'Voluntary retirement compensation'], ['retr', 'Retrenchment compensation'], ['pfw', 'PF withdrawn before 5 years'], ['pils', 'Other profits in lieu of salary'], ['foreign', 'Salary from a foreign employer']]) add('sal', 'i', k, l);
  add('sal', 'i', 'xhra', 'Less: HRA exempt, 10(13A)', [n('rent', 'Rent paid in the year'), c('metro', 'Lives in Delhi, Mumbai, Kolkata or Chennai'), t('landlord', 'Name of landlord'), t('pan', 'PAN of landlord')], { sign: '-', old: 1, one: 1 });
  add('sal', 'i', 'xhra16', 'Less: HRA exempt, amount as per Form 16', undefined, { sign: '-', old: 1 });
  for (const [k, l, o] of [['x14', 'Special allowances, 10(14), as per Form 16', {}], ['xlta', 'Leave travel, 10(5)', { old: 1 }], ['xedu', 'Children education and hostel, 10(14)', { old: 1, cap: 9600 }], ['xduty', 'Travel or conveyance for duty, 10(14)', {}], ['xtrans', 'Transport, disabled employee, 10(14)', { cap: 38400 }], ['xgrat', 'Gratuity, 10(10)', { cap: 2000000, gcap: 2500000 }], ['xleave', 'Leave encashment on retirement, 10(10AA)', { cap: 2500000, gcap: Infinity }], ['xcpen', 'Commuted pension, 10(10A)', {}], ['xvrs', 'Voluntary retirement, 10(10C)', { cap: 500000 }], ['xretr', 'Retrenchment, 10(10B)', { cap: 500000 }], ['xptx', 'Tax on perquisites paid by employer, 10(10CC)', {}], ['xabroad', 'Government posting abroad, 10(7)', {}], ['xoth', 'Other exempt allowance, section 10', {}]]) add('sal', 'i', k, 'Less: ' + l, undefined, { sign: '-', ...o });
  add('sal', 'i', 'ent', 'Less: Entertainment allowance, 16(ii)', undefined, { sign: '-', old: 1, govt: 1, one: 1 });
  add('sal', 'i', 'ptax', 'Less: Professional tax, 16(iii)', undefined, { sign: '-', old: 1, one: 1 });

  // House property. Rent fields are for the full house, interest is the client's own share
  const addr = [t('address', 'Address'), t('tenant', 'Tenant name and PAN'), t('lender', 'Lender and loan account')], share = ['share', "Client's share, %", 'p', 1];
  add('hp', 'ih', 'self', 'Self-occupied house', [n('interest', 'Interest on home loan'), n('preInterest', 'One-fifth of interest before completion', 1), c('limit30', 'Old loan, repair loan, or not completed in 5 years', 1), ...addr.filter(a => a[0] !== 'tenant')], { type: 'self' });
  add('hp', 'ihfdx', 'let', 'Let-out property', [n('rent', 'Rent received or due'), n('municipal', 'Municipal tax paid'), n('interest', 'Interest on loan'), n('expected', 'Expected rent, if higher', 1), c('vacant', 'Vacant for part of the year', 1), n('unrealised', 'Unpaid rent', 1), n('preInterest', 'One-fifth of interest before completion', 1), share, ...addr], { type: 'let' });
  add('hp', 'ihfdx', 'deemed', 'Deemed let-out property', [n('expected', 'Expected rent for the year'), n('municipal', 'Municipal tax paid'), n('interest', 'Interest on loan'), n('preInterest', 'One-fifth of interest before completion', 1), share, ...addr], { type: 'deemed' });
  add('hp', 'i', 'f16', 'House property income or loss, as per Form 16 item 7(a)');
  add('hp', 'ihfdx', 'arrears', 'Arrears of rent or unpaid rent received, 25A');
  add('hp', 'ihfdx', 'pti', 'House property income from a REIT or fund, pass-through');

  add('trust', 'd', 'rec', 'Donations and other receipts'); add('trust', 'd', 'anon', 'Anonymous donations, taxable u/s 115BBC');
  add('trust', 'd', 'app', 'Less: Spent on charity in India', undefined, { sign: '-' }); add('trust', 'd', 'acc', 'Less: Set apart for a later year, 11(2), Form 10', undefined, { sign: '-' }); add('trust', 'd', 'corpus', 'Less: Corpus donations, 11(1)(d)', undefined, { sign: '-' });

  // Business
  add('bp', 'ihfdx', 'np', 'Net profit as per books', [n('v', 'Net profit before tax. Type a minus sign for a loss'), n('oth', 'Of this, rent, interest, dividend and gains shown under other heads', 1)]);
  add('bp', 'ihf', 'ad', 'Small business, 44AD', [n('dig', 'Turnover by bank, UPI or card'), n('cash', 'Turnover in cash'), n('more', 'Profit, if declared higher', 1), t('nature', 'Business name and code'), t('gst', 'GSTIN')], { presumptive: 1, one: 1 });
  add('bp', 'if', 'ada', 'Profession, 44ADA', [n('v', 'Gross receipts'), n('cash', 'Of this, received in cash', 1), n('more', 'Profit, if declared higher', 1), t('nature', 'Profession and code')], { presumptive: 1, one: 1 });
  add('bp', 'ihfd', 'ae', 'Goods vehicles, 44AE', [n('ton', 'Heavy vehicles: total tons x months owned'), n('mon', 'Other vehicles: total months owned'), n('more', 'Profit, if declared higher', 1)], { presumptive: 1 });
  add('bp', 'ihfdx', 'fop', 'F&O profit'); add('bp', 'ihfdx', 'fol', 'Less: F&O loss', undefined, { sign: '-' });
  add('bp', 'ihfdx', 'spp', 'Intraday share trading profit (speculative)'); add('bp', 'ihfdx', 'spl', 'Less: Intraday share trading loss (speculative)', undefined, { sign: '-' });
  add('bp', 'i', 'firm', 'Salary from a partnership firm'); add('bp', 'ih', 'firmint', 'Interest from a partnership firm');
  for (const [k, l] of [['depb', 'Depreciation as per books'], ['tax', 'Income tax and penalty charged in books'], ['a40', 'Payments without TDS, 40(a)'], ['cash', 'Cash payments above the limit, 40A(3)'], ['rel', 'Excess payment to relatives or related parties, 40A(2)'], ['b43', 'Tax, bonus, PF or loan interest not paid by the due date, 43B'], ['msme', 'Payment to small suppliers not made in time, 43B(h)'], ['pf', "Employees' PF or ESI deposited late, 36(1)(va)"], ['personal', 'Personal expenses, 37'], ['capital', 'Capital expenses, 37'], ['csr', 'CSR and donations, 37'], ['prov', 'Provisions, bad debts and gratuity not allowed'], ['fine', 'Fines and expenses for illegal acts, 37'], ['lossa', 'Loss on sale of assets or investments'], ['exexp', 'Expenses for exempt income, 14A'], ['thin', 'Interest above the 94B limit'], ['tp', 'Transfer pricing adjustment, 92CA'], ['back', 'Earlier deduction or debt recovered, 41'], ['icds', 'ICDS adjustment, increase'], ['stockin', 'Stock valuation adjustment, 145A'], ['add', 'Other expenses not allowed']]) add('bp', 'ihfdx', k, 'Add: ' + l);
  add('bp', 'f', 'partner', 'Partner salary and interest, 40(b)', [n('rem', 'Salary paid to working partners'), n('intp', 'Interest paid to partners'), ['rate', 'Rate of that interest, %', 'p']], { one: 1 });
  add('bp', 'ihfdx', 'depit', 'Less: Depreciation as per Income-tax Act, 32', undefined, { sign: '-' });
  add('bp', 'ihfdx', 'block', 'Less: Depreciation worked out by asset block', [n('open', 'Opening value'), n('full', 'Bought and used 180 days or more'), n('half', 'Bought and used less than 180 days'), n('sold', 'Sale value'), ['rate', 'Rate', { '40% computers, software': 40, '30% hired vehicles': 30, '25% patents, know-how': 25, '15% machinery, cars': 15, '10% buildings, furniture': 10, '5% residential buildings': 5 }]], { sign: '-' });
  for (const [k, l, o] of [['adddep', 'Additional depreciation, 32(1)(iia)', { old: 1 }], ['paid43', 'Expenses of earlier years paid now, 43B', {}], ['tds40', 'Earlier 40(a) amount, TDS now paid', {}], ['rd', 'Scientific research, 35', { old: 1 }], ['prelim', 'Preliminary expenses, 35D', {}], ['vrs', 'Voluntary retirement payments, 35DDA', {}], ['exinc', 'Exempt income credited in books', {}], ['icdsl', 'ICDS adjustment, decrease', {}], ['gain', 'Profit on sale of assets credited in books', {}], ['less', 'Other deductions', {}]]) add('bp', 'ihfdx', k, 'Less: ' + l, undefined, { sign: '-', ...o });
  add('bp', 'ihfd', 'sb', 'Specified business, 35AD: profit'); add('bp', 'ihfd', 'sbl', 'Less: Specified business, 35AD: loss', undefined, { sign: '-', old: 1 });
  add('bp', 'x', 'ho', 'Less: Head office costs, 44C', undefined, { sign: '-', one: 1 });
  for (const [k, l, r, w] of [['b44', 'Shipping, 44B', 7.5, 'ihfx'], ['bb', 'Oil exploration services, 44BB', 10, 'ihfx'], ['bba', 'Aircraft operation, 44BBA', 5, 'ihfx'], ['bbb', 'Turnkey power projects, 44BBB', 10, 'x'], ['bbc', 'Cruise ships, 44BBC', 20, 'ihfx'], ['bbd', 'Services for electronics manufacturing, 44BBD', 25, 'ihfx']]) add('bp', w, k, `${l}: ${r}% of receipts`, [n('v', 'Receipts')], { pct: r, nr: 1 });

  // Capital gains
  const sale = [n('sale', 'Sale value'), n('cost', 'Purchase cost'), n('exp', 'Transfer expenses', 1), n('imp', 'Cost of improvement', 1)];
  const x54 = [n('x54', 'New house bought, 54', 1), n('x54f', 'New house bought, 54F', 1), n('x54b', 'New farm land bought, 54B', 1)], ec = n('ec', 'Bonds bought in 6 months, 54EC'), xo = n('xo', 'Other exemption: 54D, 54G, 54GA, 54GB', 1);
  const G = (who, k, label, cls, f = sale, o = {}) => add('cg', who, k, label, f, { cls, ...o });
  G('ihfdx', 's111', 'Listed shares or equity funds, held up to 12 months, 111A', 'g111A');
  G('ihfdx', 'l112a', 'Listed shares or equity funds, held over 12 months, 112A', 'g112A', [...sale.slice(0, 3), n('fmv', 'Price on 31 January 2018, if bought before', 1), x54[1]]);
  G('ihfdx', 'land', 'Land or building, held over 24 months, 112', 'g112', [sale[0], sale[1], ['year', 'Year of purchase', CII], n('stamp', 'Stamp duty value', 1), sale[2], n('imp', 'Cost of improvement', 1), ...x54, ec, xo], { index: 1 });
  G('ihfdx', 'lands', 'Land or building, held up to 24 months', 'stn', [sale[0], sale[1], n('stamp', 'Stamp duty value', 1), sale[2], sale[3], x54[2]]);
  G('ihfdx', 'gold', 'Gold, jewellery or other asset, held over 24 months, 112', 'g112', [...sale, x54[1]]);
  G('ihfdx', 'unl', 'Unlisted shares, held over 24 months, 112', 'g112', [...sale, x54[1]]);
  G('ihfdx', 'listed', 'Listed bonds, ETFs or units, held over 12 months, 112', 'g112', [...sale, x54[1]]);
  G('ihfdx', 'sother', 'Gold, unlisted shares or other asset, short-term', 'stn');
  G('ihfdx', 'debt', 'Debt mutual fund or market-linked debenture, 50AA', 'stn');
  G('ihfdx', 'depa', 'Depreciable asset, 50', 'stn', [n('sale', 'Sale value'), n('cost', 'Opening value plus purchases'), sale[2]]);
  G('ihfdx', 'slumpl', 'Sale of a whole business, held over 36 months, 50B', 'g112', [n('sale', 'Sale value'), n('cost', 'Net worth'), sale[2]]); G('ihfdx', 'slumps', 'Sale of a whole business, held up to 36 months, 50B', 'stn', [n('sale', 'Sale value'), n('cost', 'Net worth'), sale[2]]);
  G('ihfdx', 'buyl', 'Share buyback, cost of shares held over 12 months (loss), 46A', 'g112', [n('cost', 'Cost of shares bought back')]); G('ihfdx', 'buys', 'Share buyback, cost of shares held up to 12 months (loss), 46A', 'stn', [n('cost', 'Cost of shares bought back')]);
  G('ih', 'jda', 'Joint development of land, 45(5A)', 'g112', [n('sale', 'Stamp value of share plus cash'), n('cost', 'Purchase cost'), ...x54, ec]);
  G('ihfdx', 'acq', 'Compulsory acquisition compensation, 45(5)', 'g112', [n('sale', 'Compensation received'), n('cost', 'Purchase cost'), ...x54.slice(0, 1), ec, xo]);
  G('ihfdx', 'conv', 'Capital asset converted to stock, 45(2), long-term', 'g112', [n('sale', 'Market value on conversion'), n('cost', 'Purchase cost')]);
  G('ihfdx', 'stsimple', 'Other short-term gain, amount only', 'stn', [n('gain', 'Gain')]); G('ihfdx', 'pts', 'Short-term gain from a REIT or fund, 111A', 'g111A', [n('gain', 'Gain')]); G('ihfdx', 'ptl', 'Long-term gain from a REIT or fund, 112A', 'g112A', [n('gain', 'Gain')]);
  G('ihfdx', 'vda', 'Crypto and other virtual digital assets, 115BBH', 'vda', [sale[0], sale[1]]);
  G('ihfx', 'fpi', 'Foreign portfolio investor: other short-term gain, 115AD', 'fpi', sale, { nr: 1 }); G('ihfx', 'gdr', 'Non-resident: bonds or GDR, long-term, 115AC', 'g112', sale, { nr: 1 });

  // Other sources: the 81-item list. A firm or company does not get the items that belong to a person
  const person = ['fam', 'pf1', 'pf2', 'pf3', 'pf4', 'pf5', 'pf6', 'gdr', 'ret1', 'ret2', 'ret3', 'termin', 'mp', 'minor', 'club', 'nrsport', 'nrinv'], huf = person.filter(k => k !== 'club');
  for (const d of O.LIST) add('os', d.nr ? (person.includes(d.k) ? 'i' : 'ihfx') : person.includes(d.k) ? (huf.includes(d.k) ? 'i' : 'ih') : d.res ? 'ihfd' : 'ihfdx', d.k, d.label, [n('v', d.amt || 'Amount'), ...(d.box || []).map(b => n(b, 'Less: ' + O.BOX[b], b !== 'paid')).map(b => b[0] === 'not' ? n('not', O.BOX.not, 1) : b),
    ...(d.k === 'nrdtaa' ? [['trate', 'Treaty rate, %', 'p']] : []), ...(d.k === 'pf6' ? [n('ttax', 'Tax worked out u/s 111')] : []), t('from', 'Name of payer or person')], { nr: d.nr && 1, res: d.res && 1, one: d.one, os: d.k });

  for (const [k, l, w, o] of [['hp', 'House property loss', 'ihfdx'], ['bp', 'Business loss', 'ihfdx'], ['sp', 'Intraday (speculative) loss', 'ihfdx'], ['sb', 'Specified business loss, 35AD', 'ihfd'], ['dep', 'Unabsorbed depreciation', 'ihfdx'], ['st', 'Short-term capital loss', 'ihfdx'], ['lt', 'Long-term capital loss', 'ihfdx'], ['race', 'Race horse loss', 'ihfdx']]) add('bf', w, k, l, [n('v', 'Amount'), t('year', 'Assessment year of the loss')], o);

  // Deductions: the 62-item list
  const map = { ind: 'i', huf: 'h', firm: 'f', co: 'd' };
  for (const d of D.LIST) { const who = d.who.map(w => map[w] || '').join(''); if (who) add('via', who + (who.includes('d') && !['iac', 'm'].includes(d.k) ? 'x' : ''), d.k, d.label, [...(d.auto ? [] : [n('v', d.amt || 'Amount')]), ...d.box.map(b => [b, D.BOX[b][0], D.BOX[b][1], 1])], { via: d.k, auto: d.auto, one: d.one, old: !d.both && 1, res: d.res && 1 }); }

  add('ex', 'ihfdx', 'agri', 'Agricultural income, net');
  for (const [k, l, w] of [['share', "Partner's share of firm profit, 10(2A)", 'ihfdx'], ['hufshare', 'Share from an HUF, 10(2)', 'i'], ['ppf', 'PPF and EPF interest or withdrawal, 10(11), 10(12)', 'i'], ['lic', 'Life insurance amount, 10(10D)', 'ih'], ['nps', 'NPS withdrawal, 10(12A)', 'i'], ['taxfree', 'Tax-free bond interest, 10(15)', 'ihfdx'], ['nre', 'NRE and FCNR account interest, 10(4), 10(15)', 'i'], ['schol', 'Scholarship and awards, 10(16), 10(17A)', 'i'], ['relgift', 'Gifts from relatives, on marriage or by will', 'ih'], ['ssy', 'Sukanya Samriddhi interest', 'i'], ['oth', 'Other exempt income', 'ihfdx']]) add('ex', w, k, l);

  for (const [k, l] of [['tax', 'Income tax and deferred tax charged'], ['res', 'Transfer to reserves'], ['prov', 'Provision for uncertain liabilities or fall in asset value'], ['subl', 'Loss of subsidiaries'], ['div', 'Dividend paid or proposed'], ['exexp', 'Expenses for exempt income'], ['oth', 'Other additions']]) add('mat', 'dx', k, 'Add: ' + l);
  for (const [k, l] of [['wres', 'Withdrawn from reserves'], ['bf', 'Earlier loss or depreciation in books, whichever is lower'], ['ex', 'Exempt income in books'], ['reval', 'Depreciation on revaluation'], ['dtax', 'Deferred tax credited'], ['fc', 'Foreign company: gains, royalty, interest and fees taxed below 15%'], ['sick', 'Profit of a sick company'], ['oth', 'Other reductions']]) add('mat', k === 'fc' ? 'x' : 'dx', 'l' + k, 'Less: ' + l, undefined, { sign: '-' });

  add('rel', 'i', 'r89', 'Relief u/s 89, arrears of salary, Form 10E'); add('rel', 'i', 'r89a', 'Relief u/s 89A, foreign retirement account, Form 10-EE'); add('rel', 'ihfd', 'ftc', 'Relief u/s 90, 90A or 91, tax paid abroad, Form 67');
  add('rel', 'dx', 'mat', 'MAT credit from earlier years, 115JAA'); add('rel', 'ihf', 'amt', 'AMT credit from earlier years, 115JD');

  const payer = [t('party', 'Name of deductor'), t('tan', 'TAN')];
  for (const [k, l, w] of [['sal', 'TDS on salary', 'i'], ['oth', 'TDS on other income', 'ihfdx'], ['prop', 'TDS on sale of property or rent, Form 26QB, 26QC', 'ihfdx'], ['vda', 'TDS on crypto, 194S', 'ihfdx'], ['tcs', 'TCS', 'ihfdx']]) add('paid', w, k, l, [n('v', 'Amount'), ...payer]);
  add('paid', 'ihfdx', 'adv', 'Advance tax', [n('q1', 'Paid by 15 June 2025'), n('q2', 'Paid 16 June to 15 September'), n('q3', 'Paid 16 September to 15 December'), n('q4', 'Paid 16 December to 15 March'), n('q5', 'Paid 16 to 31 March 2026')], { one: 1 });
  add('paid', 'ihfdx', 'sat', 'Self-assessment tax', [n('v', 'Amount'), ['date', 'Date paid', 'd'], t('bsr', 'BSR code and challan number')]);
  add('paid', 'ihfdx', 'c234', 'Change interest u/s 234C (gain or dividend came later)', [n('v', 'Correct interest u/s 234C')], { one: 1 });

  const ITEM = Object.fromEntries(LIST.map(d => [d.k, d]));
  const nonRes = m => m.who === 'x' || m.res === 'nr';
  const menu = (m, s) => LIST.filter(d => d.s === s && d.who.includes(m.who) && !(d.nr && !nonRes(m)) && !(d.res && nonRes(m)));
  const sections = m => SECTIONS.filter(s => s[2].includes(m.who) && (s[0] !== 'trust' || m.opt === 'Section 11') && (s[0] !== 'mat' || (m.who === 'x' ? m.pe === 'normal' : ['Normal', '115BA'].includes(m.opt))));
  // Boxes of one row. A firm or company cannot claim 54, 54F or 54B
  const fields = (m, d) => d.fields.filter(f => 'ih'.includes(m.who) || !/^x54/.test(f[0]));
  // Rows that most clients use. They stay open in the sheet with a blank box. Every other row is in the dropdown
  const USUAL = {
    i: { sal: 'f16 basic da hra special allow nps pen xhra ptax', hp: 'self let', bp: 'np ad ada depb add depit', cg: 's111 l112a land', os: 'sb fd div refund fam', bf: 'hp bp st lt', via: 'li epf ppf elss principal tuition ccd1b d1 d2 e g4 tta ttb', ex: 'agri ppf', rel: 'r89', paid: 'sal oth tcs adv sat' },
    h: { hp: 'self let', bp: 'np ad depb add depit', cg: 's111 l112a land', os: 'sb fd div refund', bf: 'hp bp st lt', via: 'li ppf d1 g4 tta', ex: 'agri', paid: 'oth tcs adv sat' },
    f: { hp: 'let', bp: 'np partner ad depb add depit', cg: 's111 l112a land', os: 'fd div refund', bf: 'bp dep st lt', via: 'g4', ex: 'share', rel: 'amt', paid: 'oth tcs adv sat' },
    d: { hp: 'let', trust: 'rec app acc', bp: 'np depb tax a40 b43 add depit', cg: 's111 l112a land', os: 'fd div refund', bf: 'bp dep st lt', via: 'g4 jjaa m', mat: 'tax lbf', rel: 'mat', paid: 'oth tcs adv sat' },
    x: { hp: 'let', bp: 'np depb add depit ho', cg: 's111 l112a', os: 'fd nrdiv nrint nrroy nrdtaa', bf: 'bp dep st lt', via: 'g4', paid: 'oth tcs adv sat' },
  };
  // In the new regime, rows of the old regime are only in the dropdown
  const oldRules = m => 'ih'.includes(m.who) ? m.regime === 'old' : !['115BAA', '115BAB'].includes(m.opt);
  // The Form 16 total already has the salary items in it, so only one of the two ways stays open
  const twice = (m, k) => { const has = x => m.rows.some(r => x(r.k)), item = x => /^sal\.(basic|da|hra|special|allow|nps|pen)$/.test(x); return item(k) ? has(x => x === 'sal.f16') : k === 'sal.f16' && has(item); };
  const usual = (m, s) => { const u = (USUAL[m.who][s] || '').split(' '); return menu(m, s).filter(d => u.includes(d.k.slice(s.length + 1)) && !(s === 'sal' && twice(m, d.k)) && (!d.old || oldRules(m))); };
  const row = (k, v = {}) => ({ k, ...v });
  const empty = who => ({ who, name: '', pan: '', dob: '', regime: 'new', opt: 'Normal', res: 'r', age: 30, employer: 'other', llp: false, turn: '', pe: 'normal', country: '', due: who === 'd' || who === 'x' ? '2026-11-21' : '2026-07-31', filed: '', rows: [] });
  return { fields, row, empty, STATUS, SECTIONS, CII, LIST, ITEM, menu, USUAL, usual, sections, nonRes };
})();
if (typeof module !== 'undefined') module.exports = Items;
