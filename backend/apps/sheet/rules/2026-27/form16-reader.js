/* CA Mitra, Form 16 reader. Reads every item of Part A, Part B (Annexure-I), Form 12BA and a salary break-up page, and gives rows for the computation sheet.
   parse(pages): pages = [{ width, height, items: [{ s, x, y, w }] }], y measured from the bottom, as pdf.js gives it. No dependencies. */
const Form16Reader = (() => {
  const num = s => { const t = String(s ?? '').replace(/[,\s₹]/g, ''), neg = /^\(.*\)$|^-|-$/.test(t), n = parseFloat(t.replace(/[()-]/g, '')); return Number.isFinite(n) ? Math.round(neg ? -n : n) : 0; };
  const inr = n => (n < 0 ? '-' : '') + Math.abs(Math.round(n)).toLocaleString('en-IN');
  const AMT = /^(?:₹|rs\.?)?\s*[-(]?\d[\d,]*(?:\.\d{1,2})?\)?-?$/i, PAN = /[A-Z]{5}\d{4}[A-Z]/g, TAN = /\b[A-Z]{4}\d{5}[A-Z]\b/;
  const squash = s => s.toLowerCase().replace(/[^a-z0-9]/g, '');

  /* Items of Annexure-I: [key, item number in the form, label, how the printed label starts]. Found by their words, not by their letters,
     because the letters differ between older and newer forms */
  const B = [
    ['h1', '', '', /grosssalary/], ['a', '1(a)', 'Salary, 17(1)', /salaryasper/], ['b', '1(b)', 'Perquisites, 17(2)', /valueofperquisites/], ['c', '1(c)', 'Profits in lieu of salary, 17(3)', /profitsinlieu/],
    ['e', '1(e)', 'Salary from other employers', /reportedtotalamountofsalary/],
    ['h2', '', '', /lessallowances?to/], ['lta', '2', 'Leave travel, 10(5)', /travelconcession/], ['grat', '2', 'Gratuity, 10(10)', /deathcumretirement/], ['cpen', '2', 'Commuted pension, 10(10A)', /commutedvalue/], ['leave', '2', 'Leave encashment, 10(10AA)', /cashequivalentofleave/], ['hra', '2', 'House rent allowance, 10(13A)', /houserentallowanceunder/],
    ['x14', '2', 'Other special allowances, 10(14)', /otherspecialallowances/], ['xoth', '2', 'Other exemptions, section 10', /(?<!total)amountofanyotherexemption/], ['xothT', '2', 'Total of other exemptions', /totalamountofanyotherexemption/], ['exempt', '2', 'Total exempt, section 10', /totalamountofexemption/],
    ['net', '3', 'Salary from current employer', /totalamountofsalaryreceivedfromcurrent/], ['h4', '', '', /lessdeductionsundersection16/], ['std', '4(a)', 'Standard deduction, 16(ia)', /standarddeduction/], ['ent', '4(b)', 'Entertainment allowance, 16(ii)', /entertainmentallowance/], ['ptax', '4(c)', 'Professional tax, 16(iii)', /taxonemployment/], ['ded16', '5', 'Total deductions, section 16', /totalamountofdeductionsundersection16/],
    ['income', '6', 'Income from salaries', /incomechargeableunder/], ['h7', '', '', /addanyotherincome/], ['hp', '7(a)', 'House property income or loss', /incomeoradmissibleloss/], ['os', '7(b)', 'Other sources income', /incomeunderthehead(?=othersource)/], ['other', '8', 'Total other income', /totalamountofotherincome/], ['gti', '9', 'Gross total income', /grosstotalincome/],
    ['h10', '', '', /deductionsunderchapter/], ['c80', '10', '80C', /deductions?inrespectoflifeinsurance/], ['ccc', '10', '80CCC', /deductions?inrespectofcontributiontocertain/], ['ccd1', '10', '80CCD(1)', /deductions?inrespectofcontributionbytaxpayer/], ['tot80', '10', 'Total 80C, 80CCC, 80CCD(1)', /totaldeductionsundersection80c|totaldeductionundersection80c/],
    ['ccd1b', '10', '80CCD(1B)', /deductions?inrespectofamountpaid/], ['ccd2', '10', '80CCD(2), employer NPS', /deductions?inrespectofcontributionbyemployer/], ['d80', '10', '80D', /deductions?inrespectofhealthinsurance/], ['e80', '10', '80E', /deductions?inrespectofinterestonloan/], ['cch1', '10', '80CCH, employee', /deductions?inrespectofcontributionbytheemployee/], ['cch2', '10', '80CCH, Government', /deductions?inrespectofcontributionbythecentral/],
    ['g80', '10', '80G', /totaldeductions?inrespectofdonations/], ['tta', '10', '80TTA', /deductions?inrespectofinterestondeposits/], ['via', '10', 'Other Chapter VI-A deductions', /(?<!totalof)amountdeductibleunderanyother/], ['viaT', '10', 'Total of other Chapter VI-A deductions', /totalofamountdeductible/],
    ['ded', '11', 'Total Chapter VI-A deductions', /aggregateofdeductible/], ['ti', '12', 'Total taxable income', /totaltaxableincome/], ['tax', '13', 'Tax on total income', /taxontotalincome/], ['rebate', '14', 'Rebate, 87A', /rebateundersection87a/], ['sur', '15', 'Surcharge', /surcharge/], ['cess', '16', 'Health and education cess', /healthandeducationcess/], ['payable', '17', 'Tax payable', /(?<!net)taxpayable/], ['r89', '18', 'Relief, 89', /reliefundersection89/], ['nettax', '19', 'Net tax payable', /nettaxpayable/], ['end', '', '', /verification/]];
  // Boxes that may be on a salary break-up page added by the employer: [key, label, printed label]
  const BREAK = [['basic', 'Basic salary', /^basic( pay| salary)?\b(?! *(and|\+|&) *d)/i], ['basicda', 'Basic and DA', /^basic( pay| salary)? *(and|\+|&) *d/i], ['da', 'Dearness allowance', /^(dearness allowance|da\b)/i], ['hraIn', 'HRA received', /^(house rent allowance|hra)( received)?$/i], ['lta', 'Leave travel allowance', /^(leave travel (allowance|assistance|concession)|lta\b)/i], ['bonus', 'Bonus', /^(bonus|performance|incentive|commission)/i], ['special', 'Special allowance', /^special allowance/i], ['npsIn', "Employer's NPS contribution", /^(employer.*\bnps\b|nps.*employer)/i], ['pf', "Employee's PF", /^(employee.*\b(pf|provident fund)\b|provident fund|epf|pf)/i]];
  const P12BA = [['Accommodation', /^accommodation/i], ['Car', /^cars?\b/i], ['Domestic help', /^sweeper/i], ['Gas, electricity, water', /^gas/i], ['Interest-free or cheap loan', /^interest free/i], ['Holiday expenses', /^holiday/i], ['Free travel', /^free or concessional travel/i], ['Free meals', /^free meals/i], ['Free education', /^free education/i], ['Gifts', /^gifts/i], ['Credit card', /^credit card/i], ['Club', /^club/i], ['Use of assets', /^use of movable/i], ['Transfer of assets', /^transfer of assets/i], ['Stock options', /^stock options/i], ['Employer PF, NPS above 7.5 lakh', /^contribution by employer/i], ['Other perquisites', /^(value of any other|other benefit)/i]];

  // ---------- Lines: top to bottom, left to right. at = place in the whole file
  const toLines = pages => pages.flatMap((p, pi) => {
    const items = p.items.filter(i => i.s.trim() && i.y > p.height * .035 && i.y < p.height * .985).map(i => ({ ...i, s: i.s.trim(), page: pi })).sort((a, b) => b.y - a.y || a.x - b.x), rows = [];
    for (const i of items) { const r = rows.find(r => Math.abs(r.y - i.y) <= 2.5); if (r) r.items.push(i); else rows.push({ y: i.y, items: [i] }); }
    return rows.map(r => { r.items.sort((a, b) => a.x - b.x); return { page: pi, width: p.width, at: pi * 1e5 + p.height - r.y, items: r.items, text: r.items.map(i => i.s).join(' ').replace(/\s+/g, ' ') }; });
  });
  const isAmt = (i, w) => AMT.test(i.s) && i.x + i.w > w * .55 && i.x > w * .4;

  function partB(lines) {
    // Label text of the annexure, letters and digits only, with the line of each letter
    let text = ''; const where = []; const amounts = [], yes = [];
    lines.forEach((l, li) => { for (const i of l.items) {
      if (isAmt(i, l.width)) { amounts.push({ at: l.at, x: i.x + i.w, v: num(i.s), li }); continue; }
      if (/^\(?[a-z0-9]{1,2}[).]+$|^A$|^(rs\.?|₹)$/i.test(i.s) || i.x > l.width * .55 && /^(gross|qualifying|deductible|amount|rs)/i.test(i.s)) continue;
      const t = squash(i.s); text += t; for (let k = 0; k < t.length; k++) where.push(li); } });
    const first = text.search(/grosssalary/); if (first < 0) return null;
    const found = []; let pos = first;
    for (const [k, , , re] of B) { const m = new RegExp(re.source, 'g'); m.lastIndex = pos; const r = m.exec(text); if (r) { found.push({ k, from: r.index, li: where[r.index] }); pos = r.index + 1; } }
    if (!found.some(f => f.k === 'a') || !found.some(f => f.k === 'income' || f.k === 'ti')) return null;
    // 1(d) Total stands between 1(c) and the next item
    const ci = found.findIndex(f => f.k === 'c'); if (ci >= 0 && found[ci + 1]) { const t = text.lastIndexOf('total', found[ci + 1].from - 1); if (t > found[ci].from) found.splice(ci + 1, 0, { k: 'd', from: t, li: where[t] }); }
    found.forEach((f, j) => { f.start = lines[f.li].at; f.next = found[j + 1] ? lines[found[j + 1].li].at : f.start + 1e4; const lastLine = lines.filter(l => l.at >= f.start && l.at < f.next).pop(); f.stop = lastLine ? lastLine.at : f.start; f.amts = []; });
    const last = found.find(f => f.k === 'end') || found[found.length - 1];
    for (const a of amounts) { if (a.at < found[0].start - 3 || a.at > last.stop + 12 && last.k !== 'end' || last.k === 'end' && a.at >= last.start) continue;
      let best = null, gap = Infinity; for (const f of found) { if (f.k === 'end') continue; const g = a.at < f.start ? f.start - a.at : a.at > f.stop ? a.at - f.stop : 0; if (g < gap) { gap = g; best = f; } } if (best && gap < 16) best.amts.push(a); }
    const items = {}, names = { xoth: [], via: [] };
    for (const f of found) { if (/^h\d|^end$/.test(f.k)) continue; const a = f.amts.sort((x, y) => x.at - y.at || x.x - y.x);
      if (f.k === 'xoth' || f.k === 'via') { // named lines inside "any other"
        const rows = []; for (const x of a) { const r = rows.find(r => Math.abs(r.at - x.at) < 3); if (r) r.v.push(x.v); else rows.push({ at: x.at, li: x.li, v: [x.v] }); }
        for (const r of rows) names[f.k].push({ name: lines[r.li].items.filter(i => !isAmt(i, lines[r.li].width) && !/^\(?[a-z0-9]{1,3}[).]+$/i.test(i.s)).map(i => i.s).join(' ').replace(/^\(?[a-z0-9]{1,3}[).]\s*/i, '').replace(/^amount (of|deductible under) any other.*/i, '').trim(), gross: r.v[0], v: r.v[r.v.length - 1] });
        items[f.k] = { found: rows.length > 0, gross: rows.reduce((t, r) => t + r.v[0], 0), v: rows.reduce((t, r) => t + r.v[r.v.length - 1], 0) };
      } else items[f.k] = { found: a.length > 0, gross: a.length ? a[0].v : 0, v: a.length ? a[a.length - 1].v : 0 }; }
    const oi = lines.findIndex(l => /whether opt/i.test(l.text)), opt = oi < 0 ? null : lines.slice(oi, oi + 3).flatMap(l => l.items).map(i => i.s.match(/(?:^|[?)\s])(yes|no)\.?$/i)).find(Boolean);
    return { items, names, optedOut: opt ? /yes/i.test(opt[1]) : null, endAt: last.k === 'end' ? last.start : last.stop };
  }

  function partA(lines) {
    const all = lines.map(l => l.text).join('\n'), o = { quarters: [], challans: [], book: [] }, pick = (re, g = 1) => (all.match(re) || [])[g]?.trim() || '';
    o.certificate = pick(/Certificate N(?:o|umber)\.?\s*:?\s*([A-Z0-9]+)/i); o.updated = pick(/Last updated on\s*:?\s*(\d{1,2}[-\/][A-Za-z0-9]{2,3}[-\/]\d{4})/i);
    o.ay = pick(/Assessment Year[\s\S]{0,160}?\b(20\d\d-\d\d)\b/i) || pick(/\b(20\d\d-\d\d)\b/);
    o.tan = pick(TAN, 0); const pans = [...new Set(all.match(PAN) || [])].filter(p => !/^SPECI/.test(p)); o.pan = pans.find(p => p[3] === 'P') && pans.length > 1 ? pans.filter(p => p[3] === 'P').pop() : pans.find(p => p[3] === 'P') || ''; o.employerPan = pans.find(p => p !== o.pan) || '';
    // An employer who is an individual also has a P. The form prints the deductor first
    const head = lines.findIndex(l => /PAN of the Deductor/i.test(l.text)); if (head >= 0) { const near = [...new Set(lines.slice(head, head + 8).map(l => l.text).join(' ').match(PAN) || [])]; if (near.length > 1) [o.employerPan, o.pan] = near; }
    const dates = all.match(/\b\d{2}-[A-Z][a-z]{2}-\d{4}\b/g) || [], from = all.slice(Math.max(0, all.search(/Period with the Employer/i))).match(/\b\d{2}-[A-Za-z]{3}-\d{4}\b/g) || dates; [o.from = '', o.to = ''] = from;
    // Names and addresses stand side by side
    const h = lines.findIndex(l => /Name and address of the Employe/i.test(l.text)), stop = lines.findIndex((l, i) => i > h && /PAN of the|TAN of the/i.test(l.text));
    if (h >= 0) { const side = right => lines.slice(h + 1, stop < 0 ? h + 9 : stop).map(l => l.items.filter(i => (i.x >= l.width * .49) === right).map(i => i.s).join(' ').trim().replace(/,$/, '')).filter(t => t && !/Employee Reference|provided by the Employer/i.test(t) && !/^(\/|and )?(Specified (Bank|senior)|Name and address|citizen$)/i.test(t));
      const e = side(false), m = side(true), contact = t => /@|^\+?\(?\d[\d()\s-]{7,}$/.test(t); [o.employer = ''] = e; o.employerAddress = e.slice(1).filter(t => !contact(t)).join(', '); o.employerContact = e.slice(1).filter(contact).join(', '); [o.name = ''] = m; o.address = m.slice(1).join(', '); o.pin = (o.address.match(/\b[1-9]\d{5}\b/) || [''])[0]; }
    const cit = lines.findIndex(l => /CIT \(?TDS\)?/i.test(l.text) && /Assessment/i.test(l.text)); if (cit >= 0) { const edge = lines[cit].items.find(i => /Assessment/i.test(i.s))?.x || 200; o.cit = lines.slice(cit + 1, cit + 7).filter(l => !/Summary|Quarter/i.test(l.text)).map(l => l.items.filter(i => i.x + i.w <= edge + 5 && !/^\(/.test(i.s)).map(i => i.s).join(' ')).filter(Boolean).join(', '); }
    let q = '', done = false;
    for (const l of lines) { const t = l.items, a = t.filter(i => AMT.test(i.s) && i.x > l.width * .35), d = l.text.match(/\b\d{2}[-\/]\d{2}[-\/]\d{4}\b/);
      const hit = l.text.match(/^(?:Q(?:uarter)?\s?)([1-4])\b/i); if (hit) q = 'Q' + hit[1];
      if (!done && q && !d && a.length >= 3 && !/total/i.test(l.text)) o.quarters.push({ q, receipt: t.filter(i => !a.slice(-3).includes(i)).map(i => i.s).join(' ').replace(/^Q(?:uarter)?\s?[1-4]\b\s*/i, ''), paid: num(a.at(-3).s), deducted: num(a.at(-2).s), deposited: num(a.at(-1).s) });
      else if (!done && q && /^total/i.test(l.text) && a.length >= 3) { o.total = { paid: num(a.at(-3).s), deducted: num(a.at(-2).s), deposited: num(a.at(-1).s) }; done = true; }
      const c = l.text.match(/^(\d{1,3})\s+([\d,]+(?:\.\d+)?)\s+(\d{7})\s+(\d{2}[-\/]\d{2}[-\/]\d{4})\s+(\d{1,5})\s*([A-Z]?)/); if (c) { o.challans.push({ amount: num(c[2]), bsr: c[3], date: c[4].replace(/\//g, '-'), serial: c[5], status: c[6] }); continue; }
      const k = l.text.match(/^(\d{1,3})\s+([\d,]+(?:\.\d+)?)\s+(\d{8,15})\s+(\d+)\s+(\d{2}[-\/]\d{2}[-\/]\d{4})\s*([A-Z]?)/); if (k) o.book.push({ amount: num(k[2]), receipt: k[3], ddo: k[4], date: k[5].replace(/\//g, '-'), status: k[6] }); }
    if (!o.total && o.quarters.length) o.total = ['paid', 'deducted', 'deposited'].reduce((t, k) => ({ ...t, [k]: o.quarters.reduce((s, r) => s + r[k], 0) }), {});
    o.signer = pick(/Full Name\s*:?\s*([A-Za-z .]+)$/im); o.designation = pick(/Designation\s*:?\s*([A-Za-z .&-]+?)(?=\s+Full Name|$)/im); o.place = pick(/^Place\s*:?\s*([A-Za-z .]+?)(?=\s+Date|$)/im);
    return o;
  }

  function extras(lines, b) {
    const breakup = {}, perks = [];
    let in12 = false; for (const l of lines) { if (/12BA/i.test(l.text) && !/wherever applicable/i.test(l.text) && !/\(as per/i.test(l.text)) in12 = true; if (/Annexure\s*-?\s*I\b|PART [AB]\b/.test(l.text)) in12 = false;
      const a = l.items.filter(i => AMT.test(i.s) && i.x > l.width * .35), label = l.items.filter(i => !a.includes(i)).map(i => i.s).join(' ').replace(/^\(?[a-z0-9]{1,2}[).]?\s+(?=[A-Za-z])/i, '').replace(/[:\s]+$/, ''); if (!a.length || !label) continue;
      if (in12) { const p = P12BA.find(p => p[1].test(label)); if (p) perks.push({ name: p[0], v: num(a.at(-1).s) }); continue; }
      if (b && l.at < b.endAt && l.at > (b.startAt || 0)) continue;
      const k = BREAK.find(k => k[2].test(label)); if (k && breakup[k[0]] === undefined) breakup[k[0]] = num(a.at(-1).s); }
    return { breakup, perks };
  }

  function parse(pages) {
    const lines = toLines(pages), letters = lines.reduce((t, l) => t + squash(l.text).length, 0);
    if (letters < 80) return { ok: false, error: 'scan', message: 'This PDF is a scan or photo, so it has no text to read. Upload the PDF downloaded from TRACES or given by the employer.' };
    const all = lines.map(l => l.text).join(' ');
    if (!/form\s*no\.?\s*16\b|certificate under section 203|details of salary paid/i.test(all) || /form\s*no\.?\s*16\s*a\b/i.test(all)) return { ok: false, error: 'other', message: /16\s*a\b/i.test(all) ? 'This is Form 16A, for income other than salary. Upload Form 16.' : 'This does not look like a Form 16.' };
    const startB = lines.findIndex(l => /details of salary paid|annexure\s*-?\s*i\b/i.test(l.text) || /^(1\.?\s*)?gross salary/i.test(l.text)), bLines = startB < 0 ? [] : lines.slice(startB), b = bLines.length ? partB(bLines) : null;
    if (b) b.startAt = bLines[0].at;
    const aLines = startB < 0 ? lines : lines.slice(0, startB), a = partA(aLines), hasA = !!a.total;
    const head = lines.map(l => l.text).join('\n'); if (!a.employer) a.employer = (head.match(/Employer\s*:\s*(.+?)(?=\s+TAN|$)/im) || [])[1] || ''; if (!a.name) a.name = (head.match(/Employee\s*:\s*(.+?)(?=\s+PAN|$)/im) || [])[1] || '';
    if (!a.tan) a.tan = (all.match(TAN) || [''])[0]; if (!a.pan) a.pan = (all.match(PAN) || []).find(p => p[3] === 'P') || ''; if (!a.name && b) { const h = lines.findIndex(l => /name and address of the employe/i.test(l.text)), side = x => lines[h + 1].items.filter(i => i.x >= lines[h].width * .49 === x).map(i => i.s).join(' '); if (h >= 0 && lines[h + 1]) { a.employer = a.employer || side(false); a.name = side(true); } }
    return check({ ok: hasA || !!b, error: hasA || b ? '' : 'unread', message: hasA || b ? '' : 'The items of Form 16 could not be found in this PDF.', a, hasA, b, ...extras(lines, b) });
  }
  // Part A and Part B often come as two files
  const merge = list => { const by = {}; for (const f of list.filter(f => f.ok)) { const k = f.a.tan || f.a.employer || 'one', o = by[k]; if (!o) { by[k] = f; continue; }
      const keep = o.hasA ? o : f, other = o.hasA ? f : o, a = { ...other.a }; for (const x in keep.a) if (keep.a[x] && !(Array.isArray(keep.a[x]) && !keep.a[x].length)) a[x] = keep.a[x];
      by[k] = check({ ...o, a, hasA: o.hasA || f.hasA, b: o.b || f.b, breakup: { ...f.breakup, ...o.breakup }, perks: o.perks.length ? o.perks : f.perks }); } return Object.values(by); };

  // Adds up the form again. A wrong total means a figure was misread or the form itself has a mistake
  function check(f) {
    const w = f.warnings = [], missing = f.missing = [], v = k => f.b?.items[k]?.v || 0;
    if (!f.ok) return f;
    if (f.a.ay && f.a.ay !== '2026-27') w.push(`This Form 16 is for AY ${f.a.ay}, not 2026-27.`);
    if (f.b) { const same = (l, x, y) => { if (Math.abs(x - y) > 2) w.push(`${l}: the form shows ${inr(x)}, but its items add up to ${inr(y)}.`); }, has = k => f.b.items[k]?.found;
      for (const [k, no, l] of B) if (l && !['x14', 'cch1', 'cch2', 'xoth', 'xothT', 'via', 'viaT', 'e'].includes(k) && !has(k)) missing.push(`${no} ${l}`);
      if (has('d')) same('1(d) Total salary', v('d'), v('a') + v('b') + v('c'));
      const ex = ['lta', 'grat', 'cpen', 'leave', 'hra', 'x14'].reduce((t, k) => t + v(k), 0) + (v('xothT') || v('xoth')); if (has('exempt')) same('2 Total exempt', v('exempt'), ex);
      if (has('net')) same('3 Salary from current employer', v('net'), v('a') + v('b') + v('c') - v('exempt')); if (has('ded16')) same('5 Deductions u/s 16', v('ded16'), v('std') + v('ent') + v('ptax'));
      if (has('income')) same('6 Income from salaries', v('income'), v('net') + v('e') - v('ded16')); if (has('gti')) same('9 Gross total income', v('gti'), v('income') + v('hp') + v('os')); if (has('ti')) { if (Math.abs(v('ti') - (v('gti') - v('ded'))) > 10) same('12 Total taxable income', v('ti'), v('gti') - v('ded')); }
      const net = v('tax') - v('rebate') + v('sur') + v('cess') - v('r89'); if (has('nettax') && Math.abs(net - v('nettax')) > 10) same('19 Net tax payable', v('nettax'), net);
    } else w.push('Part B (salary details) is not in this file. Upload it too.');
    if (f.hasA) { const q = f.a.quarters.reduce((t, r) => t + r.deposited, 0), c = [...f.a.challans, ...f.a.book].reduce((t, r) => t + r.amount, 0); if (Math.abs(q - f.a.total.deposited) > 2) w.push(`Part A: the quarters add up to ${inr(q)}, but the total is ${inr(f.a.total.deposited)}.`); if (c && Math.abs(c - f.a.total.deposited) > 2) w.push(`Part A: the challans add up to ${inr(c)}, but the tax deposited is ${inr(f.a.total.deposited)}.`); if (f.a.total.deducted !== f.a.total.deposited) w.push('Part A: tax deducted and tax deposited are different. The lower one is used.'); }
    else w.push('Part A (tax deducted) is not in this file. Upload it too.');
    return f;
  }

  // ---------- Rows for the computation sheet. src marks where they came from, so a second upload replaces them
  const OTHER = [[/80\s*DD\s*B/i, 'ddb'], [/80\s*DD/i, 'dd'], [/80\s*U\b/i, 'u'], [/80\s*TTB/i, 'ttb'], [/80\s*EEA/i, 'eea'], [/80\s*EEB/i, 'eeb'], [/80\s*EE\b/i, 'ee'], [/80\s*GGA/i, 'gga'], [/80\s*GGC/i, 'ggc'], [/80\s*GG\b/i, 'gg'], [/80\s*QQB/i, 'qqb'], [/80\s*RRB/i, 'rrb']];
  function toRows(f, senior = false) {
    const src = 'f16:' + (f.a.tan || f.a.employer || 'form'), rows = [], ask = [], put = (k, o) => rows.push({ k, ...o, src }), v = (k, x = 'v') => f.b?.items[k]?.[x] || 0, b = f.breakup || {};
    if (f.b) {
      const basic = b.basicda ?? ((b.basic || 0) + (b.da || 0)), fits = basic <= v('a');
      put('sal.f16', { v: v('a'), b: v('b') || '', c: v('c') || '', basic: fits && basic || '', hra: fits && b.hraIn || '', nps: v('ccd2', 'gross') || '', npsOk: v('ccd2') || '', emp: f.a.employer || '', tan: f.a.tan || '' });
      if (v('e')) { put('sal.f16', { v: v('e'), emp: 'Other employer, item 1(e)' }); ask.push('Item 1(e) has salary from another employer. If you also upload that Form 16, remove the row "Other employer".'); }
      for (const [k, row] of [['lta', 'sal.xlta'], ['grat', 'sal.xgrat'], ['cpen', 'sal.xcpen'], ['leave', 'sal.xleave'], ['hra', 'sal.xhra16'], ['x14', 'sal.x14'], ['ent', 'sal.ent'], ['ptax', 'sal.ptax']]) if (v(k)) put(row, { v: v(k) });
      if (v('xothT') || v('xoth')) put('sal.xoth', { v: v('xothT') || v('xoth') });
      if (v('hp')) { put('hp.f16', { v: v('hp') }); ask.push('Item 7(a): replace the house property row with the house details. The return asks for them.'); }
      if (v('os')) { put('os.oth', { v: v('os'), from: 'Form 16, item 7(b)' }); ask.push('Item 7(b): replace the other income row with its real type, such as bank interest.'); }
      for (const [k, row] of [['c80', 'via.c80o'], ['ccc', 'via.ccc'], ['ccd1', 'via.ccd1'], ['ccd1b', 'via.ccd1b'], ['e80', 'via.e'], ['cch1', 'via.cch1'], ['cch2', 'via.cch2']]) if (v(k, 'gross') || v(k)) put(row, { v: v(k, 'gross') || v(k) });
      const d = v('d80', 'gross') || v('d80'); if (d) { if (senior || d <= 25000) put('via.d1', { v: d }); else { put('via.d1', { v: 25000 }); put('via.d2', { v: d - 25000, senior: d > 50000 }); ask.push(`80D is one amount in Form 16 (${inr(d)}). It is split as 25,000 for the family and the rest for parents. Check it.`); } }
      const g = v('g80', 'gross'), gd = v('g80'); if (g || gd) { const half = g && Math.abs(gd - g / 2) < 2; put(half ? 'via.g2' : 'via.g1', { v: half ? g : gd || g }); ask.push('80G: Form 16 does not say the type of donation. Check the 80G row and add the donee.'); }
      if (v('tta')) { put('via.tta', {}); ask.push('80TTA is worked out from savings interest. Add the savings interest under other sources.'); }
      for (const n of f.b.names.via) if (n.gross || n.v) { const hit = OTHER.find(o => o[0].test(n.name)); if (hit) put('via.' + hit[1], { v: n.gross || n.v, ...(['dd', 'u'].includes(hit[1]) ? { severe: n.v >= 125000 } : {}) }); else ask.push(`Other Chapter VI-A deduction ${inr(n.v)}${n.name ? ' (' + n.name + ')' : ''}: choose the right section by hand.`); }
      if (!f.b.names.via.some(n => n.gross || n.v) && v('viaT')) ask.push(`Other Chapter VI-A deduction ${inr(v('viaT'))}: choose the right section by hand.`);
      if (v('r89')) put('rel.r89', { v: v('r89') });
    }
    if (f.hasA) put('paid.sal', { v: Math.min(f.a.total.deducted, f.a.total.deposited), party: f.a.employer || '', tan: f.a.tan || '' });
    return { src, rows, ask };
  }
  // Everything that was read, for the CA to see: [part, item, value]
  function report(f) {
    const r = [], add = (p, l, v) => { if (v !== '' && v !== undefined && v !== null) r.push([p, l, v]); }, a = f.a;
    for (const [l, k] of [['Certificate number', 'certificate'], ['Last updated on', 'updated'], ['Employer', 'employer'], ['Employer address', 'employerAddress'], ['Employer contact', 'employerContact'], ['Employer PAN', 'employerPan'], ['Employer TAN', 'tan'], ['Employee', 'name'], ['Employee address', 'address'], ['PIN code', 'pin'], ['Employee PAN', 'pan'], ['CIT (TDS)', 'cit'], ['Assessment year', 'ay'], ['Employed from', 'from'], ['Employed to', 'to']]) if (a[k]) add('Part A', l, a[k]);
    for (const q of a.quarters) { add('Part A', `${q.q} receipt number`, q.receipt || '-'); add('Part A', `${q.q} paid`, q.paid); add('Part A', `${q.q} tax deducted`, q.deducted); add('Part A', `${q.q} tax deposited`, q.deposited); }
    if (a.total) { add('Part A', 'Total paid', a.total.paid); add('Part A', 'Total tax deducted', a.total.deducted); add('Part A', 'Total tax deposited', a.total.deposited); }
    a.challans.forEach((c, i) => add('Part A', `Challan ${i + 1}: BSR ${c.bsr}, ${c.date}, serial ${c.serial}${c.status ? ', status ' + c.status : ''}`, c.amount)); a.book.forEach((c, i) => add('Part A', `Book adjustment ${i + 1}: Form 24G receipt ${c.receipt}, DDO ${c.ddo}, ${c.date}`, c.amount));
    for (const [l, k] of [['Signed by', 'signer'], ['Designation', 'designation'], ['Place', 'place']]) if (a[k]) add('Part A', l, a[k]);
    if (f.b) { if (f.b.optedOut !== null) add('Part B', 'Regime used by the employer', f.b.optedOut ? 'Old regime' : 'New regime');
      for (const [k, no, l] of [...B.slice(0, 4), ['d', '1(d)', 'Total salary'], ...B.slice(4)]) { const x = f.b.items[k]; if (!l || !x?.found) continue; add('Part B', `${no} ${l}`, x.v); if (x.gross !== x.v) add('Part B', `${no} ${l}, gross amount`, x.gross); if (['xoth', 'via'].includes(k)) f.b.names[k].filter(n => n.name).forEach(n => add('Part B', `${no} ${n.name}`, n.v)); } }
    f.perks.forEach(p => add('Form 12BA', p.name, p.v)); for (const [k, l] of BREAK) if (f.breakup[k] !== undefined) add('Salary break-up', l, f.breakup[k]);
    return r;
  }
  // Puts the rows into a client. mode: 'replace' takes out salary typed by hand, 'add' keeps it as another employer
  function apply(M, f, mode = 'add') {
    const t = toRows(f, M.age >= 60 && M.res !== 'nr'), kept = [], notes = [...t.ask], single = k => /^(via|hp|os)\./.test(k);
    let rows = M.rows.filter(r => r.src !== t.src); if (mode === 'replace') rows = rows.filter(r => r.src || !(r.k.startsWith('sal.') || r.k === 'paid.sal'));
    const add = t.rows.filter(r => { const same = r.k === 'os.oth' ? rows.some(x => x.k.startsWith('os.')) : r.k === 'hp.f16' ? rows.some(x => x.k.startsWith('hp.')) : r.k === 'via.c80o' ? rows.some(x => /^via\.(li|epf|ppf|elss|principal|stamp|tuition|fd5|nsc|ssy|scss|potd|ulip|annuity|supf|nabard|tier2|c80o)$/.test(x.k)) : single(r.k) && rows.some(x => x.k === r.k); if (same) kept.push(r.k); return !same; });
    if (M.pan && f.a.pan && M.pan !== f.a.pan) return { error: `This Form 16 is for PAN ${f.a.pan}, but the client's PAN is ${M.pan}.` };
    const out = { ...M, rows: [...add, ...rows], form16: { ...M.form16, [t.src]: f } }; if (!out.name && f.a.name) out.name = f.a.name; if (!out.pan && f.a.pan) out.pan = f.a.pan; if (!out.address && f.a.address) out.address = f.a.address;
    if (f.b?.items.ent?.v) { out.employer = 'govt'; notes.push('Entertainment allowance is allowed only to a government employee, so Employer is set to Government.'); }
    if (f.b?.optedOut !== null && f.b) { out.payroll = f.b.optedOut ? 'old' : 'new'; if (!M.rows.length) out.regime = out.payroll; else if (out.regime !== out.payroll) notes.push(`The employer used the ${out.payroll} regime, but the sheet uses the ${out.regime} regime.`); }
    return { client: out, added: add, kept, notes };
  }
  const typedSalary = M => M.rows.some(r => !r.src && (r.k.startsWith('sal.') || r.k === 'paid.sal'));
  // pdf: the pdf.js library. Returns pages for parse()
  async function pages(pdf, data, password) {
    const doc = await pdf.getDocument({ data, password, isEvalSupported: false, verbosity: 0 }).promise, out = [];
    for (let n = 1; n <= doc.numPages; n++) { const p = await doc.getPage(n), v = p.getViewport({ scale: 1 }), t = await p.getTextContent(); out.push({ width: v.width, height: v.height, items: t.items.filter(i => i.str && Math.abs(i.transform[1]) < .01).map(i => ({ s: i.str, x: i.transform[4] - (p.view[0] || 0), y: i.transform[5] - (p.view[1] || 0), w: i.width })) }); }
    return out;
  }
  return { parse, merge, toRows, report, apply, typedSalary, pages, inr, num };
})();
if (typeof module !== 'undefined') module.exports = Form16Reader;
