/* CA Mitra, house property form. AY 2026-27 (FY 2025-26), Income-tax Act, 1961, sections 22 to 27.
   Dropdown lists, field list and calc(form): plain data in, plain data out. One form = one house. No dependencies. */
const House = (() => {
  const TYPES = [['self', 'Self-occupied'], ['let', 'Let out (rented)'], ['deemed', 'Deemed let out']];
  const LENDERS = [['bank', 'Bank or finance company'], ['other', 'Other person']];
  const STATES = ['Andaman and Nicobar Islands', 'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chandigarh', 'Chhattisgarh', 'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Goa', 'Gujarat', 'Haryana', 'Himachal Pradesh', 'Jammu and Kashmir', 'Jharkhand', 'Karnataka', 'Kerala', 'Ladakh', 'Lakshadweep', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram', 'Nagaland', 'Odisha', 'Puducherry', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura', 'Uttar Pradesh', 'Uttarakhand', 'West Bengal', 'Outside India'];
  const num = v => { const n = Math.round(Number(String(v ?? '').replace(/[,\s₹]/g, ''))); return Number.isFinite(n) && n > 0 ? n : 0; };
  const pct = v => { const n = parseFloat(v); return Number.isFinite(n) && n > 0 ? n : 0; };
  const inr = n => (n < 0 ? '-' : '') + Math.abs(Math.round(n)).toLocaleString('en-IN');
  const PAN = /^[A-Z]{5}\d{4}[A-Z]$/;

  const empty = () => ({ regime: 'new', type: 'self', address: '', city: '', state: '', pin: '',
    rent: '', expected: '', vacant: false, unrealised: '', municipal: '', arrears: '', tenant: '', tenantPan: '',
    interest: '', preInterest: '', limit30: false, loans: [], share: '100', owners: [], owner: 'self', completed: '',
    otherSelfInterest: 0 }); // interest already allowed on another self-occupied house, given by the main sheet

  function calc(f) {
    const old = f.regime === 'old', self = f.type === 'self', errors = [], notes = [];
    const bad = (at, text) => errors.push({ at, text }), note = (at, text) => notes.push({ at, text });
    const share = Math.min(100, pct(f.share)), rentIn = num(f.rent), expected = num(f.expected), unrealised = self ? 0 : num(f.unrealised);

    // s.23: higher of actual and expected rent. If vacancy made the actual rent lower, the actual rent.
    const gross = self ? 0 : f.type === 'deemed' ? expected || rentIn : f.vacant ? rentIn : Math.max(rentIn, expected);
    const municipal = self ? 0 : num(f.municipal);
    const annual = gross - unrealised - municipal;            // full house
    const owned = Math.round(annual * share / 100);          // this owner's share
    const repairs = owned > 0 ? Math.round(owned * 0.3) : 0; // s.24(a)

    // s.24(b): this owner's own interest
    const paid = num(f.interest) + num(f.preInterest);
    const cap = !self ? Infinity : !old ? 0 : Math.max(0, Math.min(f.limit30 ? 30000 : 200000, 200000 - num(f.otherSelfInterest)));
    const interest = share ? Math.min(paid, cap) : 0;
    const arrears = num(f.arrears), arrearsTaxed = arrears - Math.round(arrears * 0.3); // s.25A
    const income = owned - repairs - interest + arrearsTaxed;

    if (!f.address.trim()) bad('address', 'Enter the address.');
    if (!f.city.trim() || !f.state) bad('address', 'Enter the city and state.');
    if (f.state !== 'Outside India' && !/^[1-9]\d{5}$/.test(String(f.pin).trim())) bad('address', 'Enter the 6-digit PIN code.');
    if (!self && !gross) bad('rent', f.type === 'deemed' ? 'Enter the rent the house could earn in a year.' : 'Enter the rent for the year.');
    if (unrealised > gross) bad('unrealised', 'Unpaid rent cannot be more than the rent.');
    if (f.tenantPan && !PAN.test(f.tenantPan.trim().toUpperCase())) bad('rent', 'Tenant PAN should look like ABCDE1234F.');
    if (interest) {
      const loans = f.loans.filter(l => l.name?.trim() || num(l.interest));
      if (!loans.length) bad('interest', 'Open Loan details and add the lender. The return asks for it.');
      else {
        if (loans.some(l => !l.name?.trim() || !l.account?.trim() || !l.date || !num(l.amount) || String(l.balance ?? '').trim() === '')) bad('interest', 'Loan details: fill the lender, account number, date, loan amount and balance.');
        const t = loans.reduce((s, l) => s + num(l.interest), 0);
        if (t !== num(f.interest)) bad('interest', `Loan details add up to ${inr(t)}, but the interest is ${inr(num(f.interest))}.`);
      }
    }
    if (!share) bad('share', 'Share must be more than 0.');
    if (share < 100) {
      const t = share + f.owners.reduce((s, o) => s + pct(o.share), 0);
      if (!f.owners.length || Math.abs(t - 100) > 0.01) bad('share', `Shares add up to ${+t.toFixed(2)}%. Add the other owners to make 100%.`);
      if (f.owners.some(o => !o.name?.trim() || !PAN.test((o.pan || '').trim().toUpperCase()))) bad('share', 'Enter the name and PAN of each other owner.');
    } else if (f.owners.length) bad('share', 'Other owners are added, so your client\'s share must be below 100%.');

    if (self && !old && paid) note('interest', 'Saved, but not deducted. The new regime does not allow it for a self-occupied house.');
    else if (self && paid > cap) note('interest', `Limited to ${inr(cap)}${num(f.otherSelfInterest) ? ', after your other self-occupied house' : ''}.`);
    if (f.type === 'let' && !f.vacant && expected > rentIn) note('rent', 'Expected rent is higher, so it is used.');
    if (municipal && f.type === 'let') note('municipal', 'Only tax paid by the owner in this year.');
    if (share < 100 && paid) note('interest', 'Enter only your client\'s share of the interest.');
    if (income < 0) note('income', old ? 'Loss: up to 2,00,000 a year can be set off against other income.' : 'Loss: cannot be set off against salary or other income in the new regime.');
    return { gross, unrealised, municipal, annual, share, owned, repairs, paid, cap, interest, arrears, arrearsTaxed, income, errors, notes };
  }

  // [Section, label, name in the data, type, who fills it, rule]
  const FIELDS = [
    ['Main sheet', 'Filing regime', 'regime', 'new or old', 'Automatic', 'Comes from the main sheet'],
    ['House', 'Type of house', 'type', 'Choice from TYPES', 'Required', 'Not more than two self-occupied houses for one person'],
    ['House', 'Address, city, state, PIN', 'address, city, state, pin', 'Text, choice, 6 digits', 'Required', 'The return asks for it. No PIN if outside India'],
    ['Rent', 'Rent for the year', 'rent', 'Whole rupees', 'Required if let out', 'Full rent of the house, before share'],
    ['Rent', 'Expected rent', 'expected', 'Whole rupees', 'Optional. Required if deemed let out', 'Higher of rent and expected rent is taxed'],
    ['Rent', 'House was vacant for some time', 'vacant', 'Tick', 'Optional', 'If ticked, the actual rent is used'],
    ['Rent', 'Less: Unpaid rent', 'unrealised', 'Whole rupees', 'Optional', 'Only if the Rule 4 conditions are met. Not more than the rent'],
    ['Rent', 'Less: Municipal tax paid', 'municipal', 'Whole rupees', 'If any', 'Paid by the owner in the year'],
    ['Result', 'Net annual value', 'annual', 'Whole rupees', 'Automatic', 'Rent less unpaid rent and municipal tax'],
    ['Result', 'Client\'s share', 'owned', 'Whole rupees', 'Automatic, shown when share is below 100%', 'Annual value x share'],
    ['Result', 'Less: 30% deduction', 'repairs', 'Whole rupees', 'Automatic', 's.24(a)'],
    ['Loan', 'Interest on home loan', 'interest', 'Whole rupees', 'If any', 's.24(b). Client\'s own share. Never hide it, even in the new regime'],
    ['Loan', 'Interest allowed', 'interest in the result', 'Whole rupees', 'Automatic', 'Self-occupied: new regime 0, old regime up to 2,00,000 for all self-occupied houses together. Rented: full'],
    ['Loan', 'Interest before completion, one-fifth', 'preInterest', 'Whole rupees', 'Optional', 'One-fifth each year for 5 years. Inside the same limit'],
    ['Loan', 'Old loan, repair loan, or not completed in 5 years', 'limit30', 'Tick', 'Self-occupied, old regime', 'Limit becomes 30,000'],
    ['Loan', 'Loan details', 'loans[]', 'Lender type, name, account, date, amount, balance on 31 March, interest', 'Required when interest is allowed', 'Total of interest must match'],
    ['More', 'Client\'s share', 'share', 'Percent', '100 is already filled', 'All shares must add up to 100'],
    ['More', 'Other owners', 'owners[]', 'Name, PAN, share', 'Required if share is below 100', ''],
    ['More', 'Owner', 'owner', 'Self, spouse, minor child, other', 'Self is already filled', 'For clubbed income'],
    ['More', 'Date of purchase or completion', 'completed', 'Date', 'Optional', ''],
    ['More', 'Tenant name and PAN', 'tenant, tenantPan', 'Text', 'Optional', 'PAN is needed if the tenant deducted tax'],
    ['More', 'Old rent received this year', 'arrears', 'Whole rupees', 'Optional', 's.25A. 70% is taxed. Enter the client\'s share'],
    ['Result', 'Income from this house', 'income', 'Whole rupees', 'Automatic', 'To the main sheet. The sheet applies the loss rules on the total of all houses']];
  return { TYPES, LENDERS, STATES, FIELDS, empty, calc, num, inr };
})();
if (typeof module !== 'undefined') module.exports = House;
