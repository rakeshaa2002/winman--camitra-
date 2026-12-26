/* CA Mitra computation sheet: which document or form each row needs. AY 2026-27 (FY 2025-26), Income-tax Act, 1961.
   need(client, result) gives the list for one client. forRow(key) gives the codes for one dropdown row. */
const Docs = (() => {
  const Rows = typeof require !== 'undefined' ? require('./items.js') : Items;
  const AUDIT = 'One month before the return due date', DUE = 'By the return due date', BEFORE = 'Before filing the return';
  // Forms and reports filed on the income tax portal: code: [text, last date]
  const FORMS = {
    '3cd': ['Tax audit report, Form 3CA or 3CB with 3CD', '21-10-2026'], '29b': ['MAT report from a CA, Form 29B', AUDIT], '29c': ['AMT report from a CA, Form 29C', AUDIT],
    '3ceb': ['Transfer pricing report, Form 3CEB', '31-10-2026'], '3cea': ['Report on sale of a business, Form 3CEA', AUDIT], '10ccb': ['Audit report for the deduction, Form 10CCB', AUDIT],
    '10ccf': ['Report for 80LA, Form 10CCF', AUDIT], '10da': ['Report for 80JJAA, Form 10DA', AUDIT], '3ae': ['Audit report for preliminary expenses, Form 3AE', AUDIT],
    '10b': ['Audit report of the charity, Form 10B or 10BB', AUDIT], '10': ['Statement of income set apart, Form 10', 'Two months before the return due date'],
    '10iea': ['Choice of the old regime, Form 10-IEA', DUE], '10ic': ['Choice of 115BAA, Form 10-IC', DUE], '10id': ['Choice of 115BAB, Form 10-ID', DUE], '3cfa': ['Choice of the 10% patent rate, Form 3CFA', DUE],
    '10e': ['Relief u/s 89, Form 10E', BEFORE], '10ee': ['Foreign retirement account, Form 10-EE', DUE], '67': ['Foreign tax credit, Form 67', '31-03-2027'], '10ba': ['Rent deduction u/s 80GG, Form 10BA', BEFORE],
    '10ia': ['Disability certificate, Form 10-IA', BEFORE], '10f': ['Details for treaty benefit, Form 10F', BEFORE],
  };
  // Documents to collect from the client
  const PAPERS = {
    pan: 'PAN card', aadhaar: 'Aadhaar', bank: 'Bank account number and IFSC for the refund', ais: 'Form 26AS, AIS and TIS', deedhuf: 'PAN and Aadhaar of the karta, and list of members', deed: 'Partnership deed or LLP agreement, with PAN of partners',
    inc: 'Certificate of incorporation, list of directors and shareholders', fs: 'Balance sheet, profit and loss account and notes', audited: 'Audited accounts with the auditor\'s report', dsc: 'Digital signature of the person who signs the return',
    stay: 'Passport or travel record, to prove days in India', trc: 'Tax residency certificate of the other country', nope: 'Declaration of no permanent establishment in India', al: 'List of assets and liabilities on 31-03-2026', fa: 'Details of foreign assets and accounts',
    f16: 'Form 16, Part A and Part B', slips: 'Salary slips or salary certificate', f12ba: 'Form 12BA, perquisite statement', settle: 'Settlement letter from the employer', ppo: 'Pension order or pension certificate', arrears: 'Year-wise arrears statement from the employer', esop: 'ESOP allotment letter and share value on that date',
    pfstat: 'PF statement or passbook', npsstat: 'NPS statement with PRAN', foreignpay: 'Foreign salary statement', posting: 'Government posting order',
    rentrec: 'Rent receipts and rent agreement', landlord: 'PAN of the landlord, as rent is above 1,00,000', c26qc: 'TDS on rent above 50,000 a month, Form 26QC and 16C', travel: 'Travel tickets and bills', school: 'School or hostel fee receipts', duty: 'Employer letter on duty or special allowances', disab: 'Disability certificate',
    loancert: 'Home loan interest certificate from the lender', rentagr: 'Rent agreement and rent received statement', munic: 'Municipal tax receipts', unpaid: 'Record of the old rent and when it was received', pti: 'Income statement from the REIT, InvIT or fund (Form 64B or 64C)',
    reg12: 'Registration order u/s 12AB', donors: 'List of donations received, with donor names', spent: 'Bills and bank proof of money spent on charity', corpus: 'Donor letters for corpus donations',
    books: 'Books of account and bank statements', turnover: 'Sales summary, GST returns and bank statements', vehicles: 'Vehicle registration papers', broker: 'Broker profit and loss statement and contract notes', firmcap: 'Statement from the firm: salary, interest and share of profit',
    working: 'Working and bills for this adjustment', tdsproof: 'TDS challan and return for these payments', msme: 'List of dues to small suppliers, with payment dates', pfchal: 'PF and ESI challans', paid43: 'Payment proof', assets: 'Asset register and purchase bills', rd: 'Research bills and approval of the institution', ho: 'Head office cost statement, certified', receipts: 'Contracts and receipts statement',
    capstat: 'Capital gains statement from the broker or fund', saledeed: 'Sale deed', buydeed: 'Purchase deed and bills for improvement', stampval: 'Stamp duty value on the sale date', newhouse: 'Purchase or construction papers of the new house', ecbond: '54EC bond certificate', assetbill: 'Purchase bill and sale bill', valuation: 'Valuation report', shareagr: 'Share transfer agreement', slump: 'Business transfer agreement', buyback: 'Buyback letter from the company', jda: 'Joint development agreement and completion certificate', award: 'Compensation order and payment proof', vda: 'Crypto exchange statement of every sale',
    intcert: 'Bank interest certificate or statement', refundorder: 'Refund order, section 143(1)', dividend: 'Dividend statement', fampen: 'Family pension certificate', po: 'Post office passbook or certificate', bondint: 'Interest statement from the company or issuer', loanagr: 'Loan agreement and interest working', giftdeed: 'Gift deed, with name and PAN of the giver', lease: 'Lease or hire agreement', winnings: 'Winnings statement and Form 16A', source: 'Written explanation of the source, with proof', royalty: 'Royalty agreement and statement', carbon: 'Carbon credit sale agreement', retire: 'Foreign retirement account statement', advance: 'Agreement and proof of the amount kept', policy: 'Policy and payout statement', fees: 'Fee or payment statement', proof: 'Proof of this income', minor: 'Income papers and PAN of the minor or other person', agreement: 'Agreement and payment statement of the foreign income', land: 'Land records and crop sale bills',
    lastitr: 'Last year\'s return and receipt, showing the loss or credit',
    premium: 'Insurance premium receipt', invest: 'Investment receipt or passbook', principal: 'Home loan statement showing principal repaid', stampduty: 'Stamp duty and registration receipt', agniveer: 'Agniveer Corpus Fund statement', health: 'Health insurance premium receipt', checkup: 'Health check-up bills', medical: 'Medical bills paid by bank', presc: 'Prescription from a specialist doctor', edu: 'Education loan interest certificate', sanction: 'Loan sanction letter', ev: 'Electric vehicle invoice',
    be: 'Donation certificate, Form 10BE', dreceipt: 'Donation receipt and approval of the institution', party: 'Party or trust receipt, with bank proof', startup: 'DPIIT and Inter-Ministerial Board certificates', approval: 'Approval or registration of the unit', emp: 'List of new employees, with PF records', board: 'Dividend resolution and payment proof', ccd: 'Certificate for royalty, Form 10CCD', cce: 'Certificate for patent royalty, Form 10CCE',
    exempt: 'Proof that this income is exempt', award2: 'Scholarship or award letter', relation: 'Gift deed, will or proof of relationship', bookprofit: 'Book profit working from the audited accounts', ftax: 'Proof of tax paid abroad',
    c16a: 'TDS certificate, Form 16A', c16b: 'Form 26QB or 26QC and certificate 16B or 16C', c16e: 'TDS certificate for crypto, Form 16E or 16A', c27d: 'TCS certificate, Form 27D', challan: 'Tax payment challans', dates: 'Dates of the gain or dividend',
  };
  const ROWS = {}, set = (s, o) => { for (const [keys, ids] of Object.entries(o)) for (const k of keys.split(' ')) ROWS[s + '.' + k] = ids.split(' '); };
  set('sal', { 'f16 x14 ptax ent entall': 'f16', 'basic da da2 hra nps allow special ot lta edu duty trans adv oth pils': 'f16 slips', 'pen': 'f16 ppo', 'cpen xcpen': 'ppo', 'grat leave ups vrs retr xgrat xleave xvrs xretr': 'settle', arr: 'f16 arrears', 'house car loan epf gift meal school help club asset ptx perq xptx': 'f16 f12ba', esop: 'f12ba esop', pfw: 'pfstat', foreign: 'foreignpay fa',
    xhra: 'rentrec', xhra16: 'f16', xlta: 'travel', xedu: 'school', xduty: 'duty', xtrans: 'disab', xabroad: 'posting', xoth: 'exempt' });
  set('hp', { self: 'loancert', let: 'rentagr', deemed: 'munic', f16: 'f16 loancert', arrears: 'unpaid', pti: 'pti' });
  set('trust', { rec: 'reg12 donors 10b', anon: 'donors', app: 'spent', acc: '10', corpus: 'corpus' });
  set('bp', { np: 'fs books', 'ad ada': 'turnover', ae: 'vehicles', 'fop fol spp spl': 'broker', 'firm firmint': 'firmcap', partner: 'deed', depb: 'fs', 'tax rel personal capital csr prov fine lossa exexp thin back icds stockin add exinc icdsl gain less cash': 'working', 'a40 tds40': 'tdsproof', 'b43 paid43 vrs': 'paid43', msme: 'msme', pf: 'pfchal', tp: '3ceb', 'depit block adddep': 'assets', rd: 'rd', prelim: 'working', 'sb sbl': 'approval 10ccb', ho: 'ho', 'b44 bb bba bbb bbc bbd': 'receipts' });
  set('cg', { 's111 l112a listed debt fpi': 'capstat', 'land lands': 'saledeed buydeed stampval', 'gold sother': 'assetbill', unl: 'shareagr valuation', depa: 'assetbill assets', 'slumpl slumps': 'slump 3cea', 'buyl buys': 'buyback', jda: 'jda', acq: 'award', conv: 'valuation', stsimple: 'working', 'pts ptl': 'pti', vda: 'vda', gdr: 'capstat' });
  set('os', { 'sb fd coop': 'intcert', refund: 'refundorder', 'div buyback gdr nrdiv nrifsc nrgdr deemed': 'dividend', fam: 'fampen', 'po nsc kvp': 'po', 'bond nbfc sgb': 'bondint', 'loan nrint nridf nrlc5 nrlc4 nrlc9 nrld nrbond': 'loanagr', comp: 'award', oint: 'proof', 'forint fordiv foragri': 'agreement fa', 'pf1 pf2 pf3 pf4 pf5 pf6': 'pfstat',
    'gmoney gland gland2 gprop gprop2': 'giftdeed', 'plant plantb vland sublet': 'lease', 'lottery game race': 'winnings', 's68 s69 s69a s69b s69c s69d': 'source', patent: 'royalty 3cfa', carbon: 'carbon', 'ret1 ret2 ret3': 'retire fa', advance: 'advance', termin: 'settle', 'trust ptint ptdiv ptoth nrlba': 'pti', 'lic keyman': 'policy', 'fees mp nrsport': 'fees', 'roy nrroy': 'royalty', s59: 'proof', oth: 'proof', 'minor club': 'minor', 'nrunit nrinv': 'capstat', nrdtaa: 'agreement trc 10f nope' });
  set('bf', { 'hp bp sp sb dep st lt race': 'lastitr' });
  set('via', { li: 'premium', epf: 'f16', 'ppf elss fd5 nsc ssy scss potd ulip annuity supf nabard tier2 c80o ccc': 'invest', principal: 'principal', stamp: 'stampduty', tuition: 'school', 'ccd1 ccd1b': 'npsstat', ccd2: 'f16', 'cch1 cch2': 'agniveer', 'd1 d2': 'health', 'dc1 dc2': 'checkup', 'dm1 dm2': 'medical', dd: 'disab', u: 'disab', ddb: 'presc medical', e: 'edu', 'ee eea': 'loancert sanction', eeb: 'sanction ev', 'g1 g2 g3 g4': 'be', gg: '10ba rentrec', gga: 'dreceipt', 'ggb ggc': 'party',
    'ia iab ib iba ic ie': 'approval 10ccb', iac: 'startup 10ccb', jja: 'working', jjaa: 'emp 10da', 'la1 la1a': 'approval 10ccf', m: 'board', qqb: 'royalty ccd', rrb: 'royalty cce', 'tta ttb': 'intcert' });
  set('ex', { agri: 'land', share: 'firmcap', hufshare: 'exempt', ppf: 'pfstat', lic: 'policy', nps: 'npsstat', 'taxfree nre': 'intcert', schol: 'award2', relgift: 'relation', ssy: 'invest', oth: 'exempt' });
  set('mat', { 'tax res prov subl div exexp oth lwres lbf lex lreval ldtax lfc lsick loth': 'bookprofit' });
  set('rel', { r89: '10e arrears', r89a: '10ee retire', ftc: '67 ftax', 'mat amt': 'lastitr' });
  set('paid', { sal: 'f16 ais', oth: 'c16a ais', prop: 'c16b ais', vda: 'c16e ais', tcs: 'c27d ais', 'adv sat': 'challan', c234: 'dates' });

  const forRow = k => ROWS[k] || [], n = v => +String(v ?? '').replace(/,/g, '') || 0;
  function need(m, R) {
    const got = new Map(), old = m.regime === 'old', person = 'ih'.includes(m.who), oldRules = person ? old : !['115BAA', '115BAB'].includes(m.opt);
    const counts = i => R.used[i] && (oldRules || !Rows.ITEM[m.rows[i].k].old);
    // maybe = the CA has to check if this client needs it
    const add = (id, i, maybe = '') => { const f = FORMS[id], x = got.get(id) || { id, text: f ? f[0] : PAPERS[id], form: !!f, by: f ? f[1] : '', maybe, rows: [] }; if (!maybe) x.maybe = ''; if (i != null && !x.rows.includes(i)) x.rows.push(i); got.set(id, x); };
    ['pan', ...(m.who === 'i' && m.res !== 'nr' ? ['aadhaar'] : []), 'ais', 'bank', ...{ i: [], h: ['deedhuf'], f: ['deed'], d: ['inc', 'audited', 'dsc'], x: ['inc', 'dsc'] }[m.who]].forEach(id => add(id));
    if (person && m.res === 'nr') add('stay');
    m.rows.forEach((r, i) => {
      if (!counts(i)) return;
      const k = r.k, plus = (id, maybe) => add(id, i, maybe);
      for (const id of forRow(k)) {
        if (k === 'hp.self' && !(old && n(r.interest))) continue;
        plus(id, id === '10ccb' && k.startsWith('bp.') ? 'Only for a business claiming section 35AD.' : '');
      }
      if (k === 'sal.xhra' || k === 'via.gg') { if (n(r.rent || r.v) > 100000 && k === 'sal.xhra') plus('landlord'); if (n(r.rent) > 600000) plus('c26qc'); }
      if (k === 'hp.let') { if (n(r.municipal)) plus('munic'); if (n(r.interest)) plus('loancert'); }
      if (k === 'hp.deemed' && n(r.interest)) plus('loancert');
      if (n(r.x54) || n(r.x54f)) plus('newhouse');
      if (n(r.x54b)) plus('buydeed');
      if (n(r.ec)) plus('ecbond');
      if (k.startsWith('cg.land')) { if (n(r.sale) >= 5000000) plus('c16b'); }
      if (['via.dd', 'via.u'].includes(k)) plus('10ia', 'Only for autism, cerebral palsy or multiple disability.');
      if (k === 'bp.prelim' && !'dx'.includes(m.who)) plus('3ae');
      if (k === 'bp.ho') plus('fs');
    });
    const has = f => m.rows.some((r, i) => counts(i) && f(r.k)), books = has(k => k === 'bp.np');
    if (books) add('3cd', null, m.due === '2026-11-21' && 'ihf'.includes(m.who) ? '' : 'Needed if turnover is above 1 crore (10 crore if cash is up to 5%), or professional receipts are above 50 lakh.');
    if ('dx'.includes(m.who) && books && !got.has('3ceb')) add('3ceb', null, 'Needed if there are dealings with a related company abroad.');
    if (R.minimum) add(R.minimum.kind === 'MAT' ? '29b' : '29c');
    if (person && old && has(k => k.startsWith('bp.'))) add('10iea', null, 'Not needed again if it was filed in an earlier year and still applies.');
    if (m.who === 'd' && m.opt === '115BAA') add('10ic', null, 'Needed only once, in the first year.');
    if (m.who === 'd' && m.opt === '115BAB') add('10id', null, 'Needed only once, in the first year.');
    if (m.who === 'd' && m.opt === 'Section 11') { add('reg12'); add('10b'); }
    if (person && R.ti > 10000000) add('al');
    // forms first, then documents, both in the order they came
    return [...got.values()].sort((a, b) => b.form - a.form);
  }
  // m.docs: { code: 'yes' received or filed, 'no' not needed }
  const pending = (m, list) => list.filter(d => !(m.docs || {})[d.id]);
  return { FORMS, PAPERS, ROWS, forRow, need, pending };
})();
if (typeof module !== 'undefined') module.exports = Docs;
