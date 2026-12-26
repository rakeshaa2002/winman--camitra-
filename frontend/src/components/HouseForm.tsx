// "House property": one form, one house, as in the user's sample (ca-mitra-house-property-form.zip, index.html).
// Nothing is worked out here. After each change the server is asked for the working of the form as typed (nothing stored):
// apps/computation/house.py. Save stores it; the server refuses while an error stands. Errors show once Save has been pressed,
// notes at once.
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText } from "../format";
import type { SchedulePayload, SheetPayload } from "../types";
import { Amount, num, rupees } from "./formBoxes";

type Loan = { type: string; name: string; account: string; date: string; amount: string; balance: string; interest: string };
type Owner = { name: string; pan: string; share: string };
interface House {
  type: string; address: string; city: string; state: string; pin: string; rent: string; expected: string; vacant: boolean; unrealised: string;
  municipal: string; arrears: string; tenant: string; tenantPan: string; interest: string; preInterest: string; limit30: boolean; loans: Loan[];
  share: string; owners: Owner[]; owner: string; completed: string;
}
type Said = { at: string; text: string };
type Options = [string, string][];
interface Working {
  regime: string; cut: boolean; low_cap: string; deduction_pct: string; taxed_pct: string; types: Options; lenders: Options; states: Options; owner_kinds: Options;
  annual: number; owned: number; repairs: number; interest: number; unrealised: number; arrears: number; arrearsTaxed: number; income: number;
  errors: Said[]; notes: Said[];
}
const REGIME: Record<string, string> = { old: "Old regime", new: "New regime" };

/** The box to start in: the one the row of the sheet stands for. */
const BOX: Record<string, string> = { gav: "#hp-rent, #hp-expected", municipal: "#hp-municipal", interest: "#hp-interest", arrears: "#hp-arrears" };

export default function HouseForm({ compId, start, from, onClose, onSheet }: {
  compId: number; start: SchedulePayload; from?: string; onClose: () => void; onSheet: (p: SheetPayload) => void;
}) {
  const [data, setData] = useState<House>(() => start.data.house as unknown as House);
  const [work, setWork] = useState<Working>(() => start.outputs.form as unknown as Working);
  const [open, setOpen] = useState<Record<string, boolean>>({ more: from === "arrears" });
  const [tried, setTried] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [state, setState] = useState<{ text: string; cls: string }>({ text: "", cls: "" });
  const [busy, setBusy] = useState(false);
  const previewNo = useRef(0);
  const root = useRef<HTMLDivElement>(null);
  const wantFocus = useRef<string | null>((from && BOX[from]) || "#hp-type");
  const locked = start.locked;
  const ask = () => api.previewSchedule(compId, start.row_id, { house: data }).then((r) => r.outputs.form as unknown as Working);

  useEffect(() => {
    if (!wantFocus.current || !root.current) return;
    root.current.querySelector<HTMLElement>(wantFocus.current)?.focus();
    wantFocus.current = null;
  });

  const keysAt = useRef<(e: KeyboardEvent) => void>(() => undefined);
  useEffect(() => {
    const on = (e: KeyboardEvent) => keysAt.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  // the working of the form as typed, a moment after the last key
  useEffect(() => {
    if (!dirty || locked) return;
    const no = ++previewNo.current;
    const t = window.setTimeout(() => ask().then((w) => {
      if (no !== previewNo.current) return;
      setWork(w);
      if (tried) setState(w.errors.length ? { text: fix(w.errors.length), cls: "bad" } : { text: "", cls: "" });
    }).catch((e) => no === previewNo.current && setState({ text: errorText(e), cls: "bad" })), 200);
    return () => window.clearTimeout(t);
  }, [data, dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (values: Partial<House>) => { setData((d) => ({ ...d, ...values })); setDirty(true); if (!tried) setState({ text: "", cls: "" }); };
  const self = data.type === "self", joint = num(data.share) < 100;
  const newLoan = (loans: Loan[]): Loan => ({ type: "bank", name: "", account: "", date: "", amount: "", balance: "", interest: loans.length ? "" : data.interest });
  const setLoan = (i: number, v: Partial<Loan>) => set({ loans: data.loans.map((x, j) => (j === i ? { ...x, ...v } : x)) });
  const setOwner = (i: number, v: Partial<Owner>) => set({ owners: data.owners.map((x, j) => (j === i ? { ...x, ...v } : x)) });
  /** One loan: its interest is the interest of the house. */
  const setInterest = (v: string) => set({ interest: v, ...(data.loans.length === 1 ? { loans: [{ ...data.loans[0], interest: v }] } : {}) });
  const toggle = (k: string) => {
    if (k === "loan" && !open.loan && !data.loans.length && !locked) setData((d) => ({ ...d, loans: [newLoan([])] }));
    setOpen((o) => ({ ...o, [k]: !o[k] }));
  };

  const save = async (): Promise<boolean> => {
    if (locked || busy) return false;
    setTried(true); setBusy(true);
    previewNo.current++;
    try {
      const r = await api.saveSchedule(compId, start.row_id, { house: data }, true);
      setData(r.schedule.data.house as unknown as House); setWork(r.schedule.outputs.form as unknown as Working);
      setDirty(false); onSheet(r.sheet);
      setState({ text: "Saved.", cls: "ok" });
      return true;
    } catch (e) {
      setState({ text: errorText(e), cls: "bad" });
      await ask().then(setWork).catch(() => undefined);
      window.setTimeout(() => root.current?.querySelector(".m .e")?.scrollIntoView({ block: "center" }));
      return false;
    } finally {
      setBusy(false);
    }
  };
  const close = () => { if (dirty && !confirm("Close without saving the changes in this form?")) return; onClose(); };
  keysAt.current = (e: KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); if (!e.repeat) save().then((ok) => ok && onClose()); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
  };
  const onKey = (e: React.KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && t.matches("input")) {
      e.preventDefault();
      const all = [...root.current!.querySelectorAll<HTMLElement>("input:not(:disabled), select, .go")].filter((x) => x.offsetParent);
      all[all.indexOf(t) + 1]?.focus();
    }
  };

  // ---------------------------------------------------------------- boxes
  const says = (at: string, style?: React.CSSProperties) => {
    const s = [...(tried ? work.errors : []).filter((e) => e.at === at).map((e, i) => <div key={`e${i}`} className="e">{e.text}</div>),
      ...work.notes.filter((e) => e.at === at).map((e, i) => <div key={`w${i}`} className="w">{e.text}</div>)];
    return s.length ? <div className="m" style={style}>{s}</div> : null;
  };
  const box = (id: string, label: string, value: unknown, onChange: (v: string) => void, cls = "n", more: React.InputHTMLAttributes<HTMLInputElement> = {}, zero = false) =>
    <Amount id={`hp-${id}`} label={label} value={value} onChange={onChange} cls={cls} disabled={locked} more={more} zero={zero} />;
  const lab = (label: string, id: string, value: unknown, onChange: (v: string) => void, cls = "n", more = {}, zero = false) => <label>{label}{box(id, label, value, onChange, cls, more, zero)}</label>;
  const day = (label: string, id: string, value: string, onChange: (v: string) => void) =>
    <label>{label}<input id={`hp-${id}`} type="date" value={value} disabled={locked} onChange={(e) => onChange(e.target.value)} /></label>;
  const choice = (label: string, id: string, value: string, options: Options, onChange: (v: string) => void, blank = "") =>
    <label>{label}<select id={`hp-${id}`} value={value} disabled={locked} onChange={(e) => onChange(e.target.value)}>
      {blank && <option value="">{blank}</option>}{options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>;
  const tick = (label: string, id: string, value: boolean, onChange: (v: boolean) => void) =>
    <label className="c"><input id={`hp-${id}`} type="checkbox" checked={value} disabled={locked} onChange={(e) => onChange(e.target.checked)} />{label}</label>;
  const out = (v: number) => <output>{rupees(v)}</output>;
  const link = (k: string, words: string) => <button type="button" className="l" aria-expanded={!!open[k]} onClick={() => toggle(k)}>{open[k] ? "Close" : words}</button>;
  const row = (label: string, val: React.ReactNode, at = "", cls = "", btn: React.ReactNode = null) =>
    <div className={`r ${cls}`}><span>{label}</span>{btn ?? <span />}{val}{at && says(at)}</div>;

  return (
    <div className="overlay f16-overlay" onMouseDown={close}>
      <div className="f16 hp" ref={root} onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey} role="dialog" aria-label="House property"
           onFocus={(e) => { if ((e.target as HTMLElement).matches("input.n")) (e.target as HTMLInputElement).select(); }}>
        <main>
          <header><h1>House property</h1>{REGIME[work.regime] && <span className="regime">{REGIME[work.regime]}</span>}
            <button type="button" className="shut" aria-label="Close" onClick={close}>×</button></header>
          <div className="emp">
            {choice("Type of house", "type", data.type, work.types, (v) => set({ type: v }))}
            <label className="w">Address{box("address", "Address", data.address, (v) => set({ address: v }), "")}</label>
            {lab("City", "city", data.city, (v) => set({ city: v }), "")}
            {choice("State", "state", data.state, work.states, (v) => set({ state: v }), "Choose")}
            {lab("PIN code", "pin", data.pin, (v) => set({ pin: v }), "", { inputMode: "numeric", maxLength: 6 })}
            {says("address", { gridColumn: "1/-1", padding: 0 })}
          </div>
          <div>
            {self ? row("Annual value", out(0)) : <>
              {data.type === "deemed" ? row("Expected rent for the year", box("expected", "Expected rent for the year", data.expected, (v) => set({ expected: v })), "rent")
                : row("Rent for the year", box("rent", "Rent for the year", data.rent, (v) => set({ rent: v })), "rent", "", link("rent", "More"))}
              {data.type === "let" && open.rent && <div className="sub"><div className="g">
                {lab("Expected rent for the year", "expected", data.expected, (v) => set({ expected: v }))}
                {lab("Unpaid rent", "unrealised", data.unrealised, (v) => set({ unrealised: v }))}
                {lab("Tenant name", "tenant", data.tenant, (v) => set({ tenant: v }), "")}
                {lab("Tenant PAN", "tenantPan", data.tenantPan, (v) => set({ tenantPan: v.toUpperCase() }), "up", { maxLength: 10 })}</div>
                {tick("House was vacant for some time", "vacant", data.vacant, (v) => set({ vacant: v }))}</div>}
              {data.type === "let" && work.unrealised > 0 && row("Less: Unpaid rent", out(work.unrealised), "unrealised")}
              {row("Less: Municipal tax paid", box("municipal", "Municipal tax paid", data.municipal, (v) => set({ municipal: v })), "municipal")}
              {row("Net annual value", out(work.annual), "", "t")}
              {joint && row("Client's share", out(work.owned))}
              {row(`Less: ${work.deduction_pct}% deduction`, out(work.repairs))}
            </>}
            {row(joint ? "Interest on home loan, client's share" : "Interest on home loan", box("interest", "Interest on home loan", data.interest, setInterest), "interest", "", link("loan", "Loan details"))}
            {open.loan && <div className="sub">
              {data.loans.map((x, i) => <div className="g" key={i}>
                {choice("Loan from", `loan-${i}-type`, x.type, work.lenders, (v) => setLoan(i, { type: v }))}
                {lab("Lender name", `loan-${i}-name`, x.name, (v) => setLoan(i, { name: v }), "")}
                {lab("Loan account no.", `loan-${i}-account`, x.account, (v) => setLoan(i, { account: v }), "")}
                {day("Loan date", `loan-${i}-date`, x.date, (v) => setLoan(i, { date: v }))}
                {lab("Loan amount", `loan-${i}-amount`, x.amount, (v) => setLoan(i, { amount: v }))}
                {lab("Balance on 31 March", `loan-${i}-balance`, x.balance, (v) => setLoan(i, { balance: v }), "n", {}, true)}
                {lab("Interest", `loan-${i}-interest`, x.interest, (v) => setLoan(i, { interest: v }))}
                {data.loans.length > 1 && <button type="button" disabled={locked} onClick={() => set({ loans: data.loans.filter((_, j) => j !== i) })}>Remove</button>}</div>)}
              <button type="button" className="l" style={{ padding: 0 }} disabled={locked}
                      onClick={() => { set({ loans: [...data.loans, newLoan(data.loans)] }); wantFocus.current = `#hp-loan-${data.loans.length}-name`; }}>+ Add another loan</button>
              <div className="g">{lab("Interest before completion, one-fifth", "preInterest", data.preInterest, (v) => set({ preInterest: v }))}</div>
              {self && work.cut && tick(`Loan before 1 April 1999, for repairs, or house not completed in 5 years (limit ${work.low_cap})`, "limit30", data.limit30, (v) => set({ limit30: v }))}
            </div>}
            {row("Less: Interest allowed", out(work.interest))}
            {work.arrears > 0 && row(`Add: Old rent received, ${work.taxed_pct}%`, out(work.arrearsTaxed))}
            {row("Income from this house", out(work.income), "income", "big")}
            <div className="r" style={{ gridTemplateColumns: "1fr" }}>
              <button type="button" className="l" aria-expanded={!!open.more} style={{ justifySelf: "start", padding: 0 }} onClick={() => toggle("more")}>
                {open.more ? "Close more details" : "More details: joint owners, old rent"}</button>{says("share")}</div>
            {open.more && <div className="sub"><div className="g">
              {lab("Client's share (%)", "share", data.share, (v) => set({ share: v }), "", { inputMode: "decimal" })}
              {choice("Owner", "owner", data.owner, work.owner_kinds, (v) => set({ owner: v }))}
              {day("Purchase or completion date", "completed", data.completed, (v) => set({ completed: v }))}
              {lab("Old rent received this year", "arrears", data.arrears, (v) => set({ arrears: v }))}</div>
              {data.owners.map((o, i) => <div className="g" key={i}>
                {lab("Other owner", `owner-${i}-name`, o.name, (v) => setOwner(i, { name: v }), "")}
                {lab("PAN", `owner-${i}-pan`, o.pan, (v) => setOwner(i, { pan: v.toUpperCase() }), "up", { maxLength: 10 })}
                {lab("Share (%)", `owner-${i}-share`, o.share, (v) => setOwner(i, { share: v }), "", { inputMode: "decimal" })}
                <button type="button" disabled={locked} onClick={() => set({ owners: data.owners.filter((_, j) => j !== i) })}>Remove</button></div>)}
              <button type="button" className="l" style={{ padding: 0 }} disabled={locked}
                      onClick={() => { set({ owners: [...data.owners, { name: "", pan: "", share: "" }] }); wantFocus.current = `#hp-owner-${data.owners.length}-name`; }}>+ Add other owner</button>
            </div>}
          </div>
          <footer><p className={state.cls} aria-live="polite">{locked ? "This return is locked; the form can be read, not changed." : state.text}</p>
            <button type="button" className="go" disabled={locked || busy} onClick={() => save()}>Save</button></footer>
        </main>
      </div>
    </div>
  );
}

const fix = (n: number) => `Fix ${n} ${n > 1 ? "items" : "item"} marked in red.`;
