/* Turns a client into what the page shows. All figures and messages come from the year's rules (rules/<A.Y.>); nothing is worked out
   here but which line shows what. The page draws the lines and never computes. */
const SheetView = (() => {
  const I = Items, C = Compute, K = Docs, num = C.num, inr = C.inr;
  const person = m => 'ih'.includes(m.who);
  const pc = x => +(x * 100).toFixed(2) + '%';
  const when = d => /^\d/.test(d.by) ? 'by ' + d.by : d.by.charAt(0).toLowerCase() + d.by.slice(1);
  const oldRules = m => person(m) ? m.regime === 'old' : !['115BAA', '115BAB'].includes(m.opt);
  const kind = f => typeof f[2] === 'object' ? 'o' : f[2];
  const options = f => typeof f[2] !== 'object' ? undefined : Object.entries(f[2]).map(([n, x]) => f[0] === 'rate' ? [String(x), n] : [n, n]);

  const catalogue = () => Object.fromEntries(I.LIST.map(d => [d.k, Object.fromEntries(d.fields.map(f => [f[0], typeof f[2] === 'object' ? options(f).map(o => o[0]) : f[2]]))]));
  const names = () => Object.fromEntries(I.LIST.map(d => [d.k, { label: d.label, section: I.SECTIONS.find(s => s[0] === d.s)[1], boxes: Object.fromEntries(d.fields.map(f => [f[0], f[1]])) }]));
  const documents = () => Object.fromEntries([...Object.entries(K.FORMS), ...Object.entries(K.PAPERS)].map(([k, v]) => [k, Array.isArray(v) ? v[0] : v]));

  const oldOnly = () => I.LIST.filter(d => d.old).map(d => d.k);

  /* The computation on paper, for the client: the lines of the sheet that count, in two columns, with less in brackets as accounts
     show it. A row that counts 0 (not allowed in this regime, or without effect) and a section without rows are left out. */
  const SECTION = { sal: ['Salary', 'Income from salary'], hp: ['House property', 'Income from house property'], trust: ['Charitable trust', 'Income of the trust'], bp: ['Business or profession', 'Income from business or profession'],
    cg: ['Capital gains', 'Income from capital gains'], os: ['Other sources', 'Income from other sources'], bf: ['Losses brought forward', 'Losses set off'], mat: ['Book profit for MAT', 'Book profit'],
    rel: ['Reliefs and tax credits', 'Total reliefs and credits'], paid: ['Taxes paid', 'Total taxes paid'], ex: ['Exempt and agricultural income', ''] };
  const WORDS = { 'os.sb': 'Savings account interest', 'os.fd': 'Fixed deposit and other interest' };
  const signed = (v, less) => { v = String(v ?? ''); const n = v.replace(/^-/, ''); return !n || n === '0' ? '' : (v[0] === '-') !== !!less ? `(${n})` : n; };
  const plain = l => l.replace(/^Less: Standard deduction, /, 'Less: Standard deduction u/s ').replace(/^Tax at slab rates on /, 'Slab rates on \u20b9').replace(/^((?:Tax|Short-term|Long-term) .*? on |Income at special rates: )(?=\d)/, '$1\u20b9')
    .replace("80CCD(2): Employer's contribution to NPS, from salary", '80CCD(2): employer NPS');
  function salary(b) {
    const x = k => num(b[k]), rest = x('v') - x('basic') - x('hra') - x('nps');
    const top = rest < 0 || !x('basic') ? [['Salary u/s 17(1)', x('v')]] : [['Basic and DA', x('basic')], ['House rent allowance received', x('hra')], ['Other taxable allowances', rest], ['Employer NPS contribution', x('nps')]];
    return [...top, ['Perquisites u/s 17(2)', x('b')], ['Profits in lieu of salary u/s 17(3)', x('c')]].filter(l => l[1]);
  }
  function paper(lines) {
    const out = []; let s = '', from = 0, total;
    const put = (t, label, v = '', o = '', more) => out.push({ t, label, v, o, more });
    const close = () => {
      if (s === 'via') { if (out.length - from > 1) put('total', 'Total deductions', '', signed(total)); }
      else if (out.length === from + 1) out.pop();
      else if (SECTION[s][1]) put('total', SECTION[s][1], '', signed(total) || '0');
      s = '';
    };
    for (const l of lines) {
      if (l.stray) break;
      const less = ['bf', 'via', 'rel', 'paid'].includes(s);
      if (l.t === 'head') { s = l.s; total = l.o; from = out.length; if (s !== 'via') put('head', SECTION[s][0]); }
      else if (l.t === 'pick') close();
      else if (l.t === 'row' && l.code === 'sal.f16') {
        const b = Object.fromEntries(l.boxes.map(f => [f.k, f.v]));
        salary(b).forEach(([label, v], i) => put('row', label, signed(inr(v)), '', i || !b.emp ? undefined : String(b.emp)));
      } else if (l.t === 'row' || (l.t === 'auto' && l.v && !l.o)) {
        const v = signed(l.v, less); if (!v) continue;
        const parts = l.t === 'row' ? l.boxes.filter(f => f.t === 'n' && num(f.v)) : [];
        const label = WORDS[l.code] || plain(l.label);
        put('row', (less && !/^Less/.test(label) ? 'Less: ' : '') + label, v, '', parts.length > 1 ? parts.map(f => `${f.l} ${inr(num(f.v))}`).join('; ') : undefined);
      } else if (l.t === 'auto') { if (signed(l.v || l.o)) put('row', l.label, signed(l.v || l.o)); }
      else if (l.t === 'note') { if (s === 'via' || s === 'trust' || /MAT|AMT/.test(l.label)) put('note', l.label); }
      else if (l.t === 'sub') put('head', l.label);
      else if (l.t === 'total') {
        if (l.label === 'Gross Total Income') put('head', 'Total income');
        if (l.label === 'Total tax' && out[out.length - 1].label === 'Tax on total income') out.pop(); // nothing came between them
        const label = { 'Gross Total Income': 'Gross total income', 'Total Income, rounded u/s 288A': 'Total income' }[l.label] || l.label;
        put(label === 'Total income' ? 'green' : 'total', label, '', signed(l.o) || '0');
      } else if (l.t === 'big') put('big', l.label, '', l.o);
    }
    return out;
  }

  // m.today: the filing date is blank, so the client is worked out as if filed today (or on the due date, while that is ahead)
  function show(m) {
    m = { ...I.empty(m.who), ...m };
    const R = C.calc(m), need = K.need(m, R), T = R.tax, G = R.gains, lines = [], put = l => { lines.push(l); return l; };
    const auto = (label, v, o) => put({ t: 'auto', label, v: inr(v), ...o }), note = text => put({ t: 'note', label: text });
    const shut = x => !x.length, id = i => m.rows[i]._id, asIf = m.today ? ', if filed today' : '';

    const boxes = (r, d) => I.fields(m, d).map(f => ({ k: f[0], l: f[1], t: kind(f), o: options(f), x: f[3] ? 1 : undefined, v: r ? (r[f[0]] ?? '') : undefined }));
    const row = (r, i) => {
      const d = I.ITEM[r.k], F = boxes(r, d), typed = F.some(f => r[f.k]), mine = need.filter(n => n.rows.includes(i)), open = K.pending(m, mine), v = R.out[i];
      put({ t: 'row', s: d.s, id: r._id, code: r.k, label: d.label, v: (d.sign === '-' && v ? '-' : '') + inr(v), src: r._src || '', boxes: F, filled: typed || !F.length ? 1 : undefined,
        errors: typed ? R.errors.filter(e => e.i === i).map(e => e.text) : [], notes: R.notes.filter(e => e.i === i).map(e => e.text),
        need: mine.length ? { open: open.length, form: open.some(n => n.form), text: open.map(n => n.text + (n.form ? ` (${when(n)})` : '')).join('; ') } : undefined });
    };
    const blank = d => { const F = I.fields(m, d), f = F[0] && F[0][2] === 'n' ? F[0] : null; put({ t: 'blank', s: d.s, code: d.k, label: d.label, box: f ? f[0] : undefined, more: F.filter(x => !x[3]).length > 1 ? 1 : undefined, hint: f && !/^(Amount|Gain|Receipts)$/.test(f[1]) ? f[1] + (F.length > 1 ? ', then more boxes' : '') : undefined }); };
    const menus = {};
    const section = (s, total, before, after) => {
      const S = I.sections(m).find(x => x[0] === s); if (!S) return;
      const mine = m.rows.map((r, i) => [r, i]).filter(([r]) => I.ITEM[r.k].s === s), list = I.menu(m, s), there = new Set(list.map(d => d.k)), usual = new Set(I.usual(m, s).map(d => d.k)), at = lines.length;
      const head = put({ t: 'head', s, label: S[1], o: total === null ? undefined : inr(total) });
      if (before) before();
      mine.filter(([r]) => !there.has(r.k)).forEach(([r, i]) => row(r, i));
      for (const d of list) { const x = mine.filter(([r]) => r.k === d.k); if (x.length) x.forEach(([r, i]) => row(r, i)); else if (usual.has(d.k)) blank(d); }
      if (after) after();
      head.empty = !mine.length && !lines.slice(at + 1).some(l => l.t === 'auto') ? 1 : undefined;
      put({ t: 'pick', s });
      const pool = s === 'os' ? [...list].sort((a, b) => a.label.localeCompare ? (a.label.toLowerCase() < b.label.toLowerCase() ? -1 : 1) : 0) : list;
      menus[s] = pool.map(d => ({ k: d.k, l: d.label, open: !mine.some(([r]) => r.k === d.k) && usual.has(d.k) ? 1 : undefined, gone: d.one && mine.some(([r]) => r.k === d.k) ? 1 : undefined,
        tag: d.old && !oldRules(m) ? (person(m) ? 'old regime only' : 'not in ' + m.opt) : K.forRow(d.k).some(x => K.FORMS[x]) ? 'form needed' : undefined }));
    };

    section('sal', R.before.sal, null, () => { if (R.sal.gross) auto('Less: Standard deduction, 16(ia)', -R.sal.standard); });
    section('hp', R.before.hp);
    section('trust', R.before.trust, null, () => { if (R.heads.trust || m.rows.some(r => r.k === 'trust.rec')) note('15% of the receipts is left out by itself.'); });
    section('bp', R.before.bp);
    section('cg', R.before.cg);
    section('os', R.before.os, null, () => R.os.deductions.forEach(([l, v]) => auto('Less: ' + l, -v)));
    if (Math.round(R.unusedLoss)) put({ t: 'auto', label: 'Add back: loss that cannot be used this year', o: inr(R.unusedLoss) });
    section('bf', -R.bfUsed);
    put({ t: 'total', label: 'Gross Total Income', o: inr(R.gti) });
    section('via', -R.via.total, () => { if (R.via.auto) auto("80CCD(2): Employer's contribution to NPS, from salary", R.via.ccd2); }, () => { if (R.via.limited) note('Deductions are limited to the income that allows them.'); });
    put({ t: 'total', label: 'Total Income, rounded u/s 288A', o: inr(R.ti) });
    section('ex', null);

    put({ t: 'sub', label: 'Tax' });
    auto(`Tax at ${person(m) ? 'slab rates' : pc({ f: .3, x: .35 }[m.who] || (R.normal ? T.slabTax / R.normal : .22))} on ${inr(R.normal)}${T.agri ? ', with rate effect of farm income' : ''}`, T.slabTax);
    if (G.g111A) auto(`Short-term gain, 111A: 20% on ${inr(G.g111A)}`, T.t111A);
    if (G.g112) auto(`Long-term gain, 112: 12.5%${person(m) ? ', or 20% with indexation if lower,' : ''} on ${inr(G.g112)}`, T.t112);
    if (G.g112A) auto(`Long-term gain, 112A: 12.5% on ${inr(G.g112A)}, less 1,25,000`, T.t112A);
    if (T.tFlat) auto(`Income at special rates: ${inr(R.flat.reduce((t, f) => t + f.amt, 0))}`, T.tFlat);
    if (T.unused && (G.g111A || G.g112 || G.g112A)) note(`Unused basic exemption ${inr(T.unused)} is used against the gains.`);
    if (m.who === 'i') auto('Less: Rebate u/s 87A', -T.rebate);
    auto(`Add: Surcharge ${pc(T.surchargeRate)}`, T.surchargeFull);
    if (T.marginalRelief) auto('Less: Marginal relief', -T.marginalRelief);
    auto('Add: Health and education cess, 4%', T.cess);
    R.apart.forEach(a => auto(`${a.label}: ${inr(a.amt)}`, a.tax));
    put({ t: 'total', label: 'Tax on total income', o: inr(R.regular) });

    const mm = R.minimum;
    section('mat', mm?.kind === 'MAT' ? mm.amount : 0, null, () => { if (mm?.kind === 'MAT') { auto('Net profit as per books', mm.profit); if (mm.others) auto('Add: income of other heads, not in that profit', mm.others); } });
    if (mm) {
      if (mm.kind === 'AMT') auto('Adjusted total income for AMT, 115JC', mm.amount);
      put({ t: 'auto', label: `${mm.kind} at ${pc(mm.rate)}, with surcharge and cess`, o: inr(mm.total) });
      note(mm.total > R.regular ? `${mm.kind} is higher, so it is payable. Credit carried forward: ${inr(R.credit)}.` : `Normal tax is higher, so ${mm.kind} is not payable.`);
    }
    section('rel', -(R.relief + R.creditUsed));
    put({ t: 'total', label: 'Total tax', o: inr(R.totalTax) });
    const paid = R.tds + R.advance + R.sat;
    section('paid', -paid);
    put({ t: 'total', label: R.totalTax < paid ? 'Balance tax, paid in excess' : 'Balance tax', o: inr(R.totalTax - paid) });
    auto('Interest u/s 234A, late filing' + (R.i234A ? asIf : ''), R.i234A); auto('Interest u/s 234B, advance tax short' + (R.i234B ? asIf : ''), R.i234B); auto('Interest u/s 234C, instalments late', R.i234C);
    put({ t: 'auto', label: 'Late fee u/s 234F' + (R.fee ? asIf : ''), v: inr(R.fee), o: inr(R.interest + R.fee) });
    put({ t: 'big', label: R.refund ? 'Refund' : 'Tax to pay, rounded u/s 288B', o: inr(R.refund || R.pay) });
    if (R.carry.length) {
      put({ t: 'sub', label: 'Losses carried forward' });
      R.carry.forEach(c => put({ t: 'auto', label: `${c.label}, ${typeof c.years === 'number' ? c.years + ' years' : c.years}`, v: inr(c.now + c.before),
        errors: c.lost ? [`${inr(c.lost)} of this year is lost, because the return is late.`] : [], notes: c.before ? [`Includes ${inr(c.before)} from earlier years. Count the years from the first loss.`] : [] }));
    }
    const strays = m.rows.map((r, i) => [r, i]).filter(([r]) => !I.sections(m).some(s => s[0] === I.ITEM[r.k].s));
    if (strays.length) { put({ t: 'sub', stray: 1, label: 'Rows not for this type of client: kept, not counted' }); strays.forEach(([r, i]) => row(r, i)); }

    const open = K.pending(m, need), of = i => i == null ? '' : I.ITEM[m.rows[i].k].label;
    return {
      lines, menus, paper: paper(lines),
      result: { itr: R.itr, ti: inr(R.ti), tax: inr(R.totalTax), interest: inr(R.interest + R.fee), out: R.refund ? 'Refund' : 'To pay', amount: inr(R.refund || R.pay), late: !!R.late },
      compare: { title: person(m) ? 'Regime comparison' : 'Tax option comparison', list: C.compare(m).map(c => ({ label: c.label, now: !!c.now, closed: !!c.closed, tax: inr(c.tax) })) },
      errors: R.errors.map(e => ({ id: e.i == null ? null : id(e.i), row: of(e.i), text: e.text })),
      notes: R.notes.filter(n => n.i == null && !/needs Form/.test(n.text)).map(n => n.text),
      documents: need.map(d => ({ id: d.id, text: d.text, form: !!d.form, by: d.by ? when(d) : '', maybe: d.maybe || '', answer: (m.docs || {})[d.id] || '', rows: [...new Set(d.rows.map(i => of(i).replace(/^(Less|Add): /, '')))] })),
      ask: open.some(d => !d.form) ? `${m.name || 'Client'}, AY ${m.ay}\nPlease send these documents for your income tax return:\n${open.filter(d => !d.form).map((d, i) => `${i + 1}. ${d.text}`).join('\n')}` : '',
      figures: { ti: R.ti, tax: R.totalTax, fee: R.fee, interest: R.interest, refund: R.refund, pay: R.pay, itr: R.itr },
    };
  }
  // Form 16: files = the pages of each file, stored = the forms read earlier for this return, mode = what to do with salary typed by hand
  function form16(m, files, stored, mode) {
    const F = Form16Reader, read = files.map(p => F.parse(p)), problems = [], good = [];
    read.forEach((f, i) => { if (f.ok) good.push(f); else problems.push({ file: i, text: f.message }); });
    const src = f => 'f16:' + (f.a.tan || f.a.employer || 'form'), used = read.map((f, i) => f.ok ? [src(f), i] : null).filter(Boolean);
    let M = { ...I.empty(m.who), ...m, rows: m.rows.map(r => ({ ...r, src: String(r._src || '').startsWith('f16:') ? r._src : undefined })) };
    // Part A and Part B may also come one after the other: the part that is missing now is taken from the form read before
    const forms = F.merge(good).map(f => { const old = stored[src(f)]; return old && !(f.hasA && f.b) && !(M.pan && f.a.pan && M.pan !== f.a.pan) ? F.merge([f, old])[0] : f; });
    if (!mode && forms.length && F.typedSalary(M)) return { typed: true, problems };
    const out = [], ok = new Set(), kept = {};
    for (const f of forms) {
      const before = M, a = F.apply(M, f, mode || 'add'), name = f.a.employer || 'Form 16';
      if (a.error) { out.push({ employer: name, error: a.error }); continue; }
      M = a.client; ok.add(src(f));
      if (f.b?.items.ent?.v) M.employer = 'govt';
      const R = C.calc(M), one = M.rows.filter(r => r.src && r.k === 'paid.sal').length < 2 && new Set(M.rows.map(r => r.src).filter(Boolean)).size === 1 && !M.rows.some(r => !r.src && r.k.startsWith('sal.')), b = f.b?.items;
      const report = F.report(f).map(([p, l, v]) => [p, l, typeof v === 'number' ? F.inr(v) : String(v)]);
      out.push({ employer: name, added: a.added.map(r => I.ITEM[r.k].label), notes: [...a.notes, ...a.kept.map(k => `${I.ITEM[k].label}: already in the sheet, so the Form 16 amount was not added.`)], warnings: f.warnings, missing: f.b ? f.missing : [],
        compare: b && one ? [['Income from salaries', b.income?.v, R.sal.income], ['Tax deducted', f.a.total && Math.min(f.a.total.deducted, f.a.total.deposited), R.tds]].filter(x => x[1] !== undefined && x[1] !== null).map(([l, x, y]) => ({ label: l, form: inr(x), sheet: inr(y), same: Math.abs(x - y) <= 1 })) : [], report });
      kept[src(f)] = { employer: name, report, form: { ...f, warnings: [], missing: [] } };
    }
    return { problems, forms: out, rows: M.rows, kept, used: used.filter(([s]) => ok.has(s)).map(([, i]) => i), employer: M.employer !== m.employer ? M.employer : '', payroll: M.payroll || '', regime: M.regime, address: M.address !== m.address ? M.address : '' };
  }
  const due = who => I.empty(who).due;
  return { catalogue, names, documents, oldOnly, due, show, form16 };
})();
