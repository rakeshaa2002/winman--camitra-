// "Salary as per Form 16": one line for each item of Part B, as in the user's sample (ca-mitra-form16-form.zip, index.html).
// Nothing is worked out here. After each change the server is asked for the working of the form as typed (nothing stored):
// the totals, the limits, the errors and the notes all come from it (apps/salary/schedules.py, Form16). Save stores the form;
// the server refuses it while an error stands. Errors show once Save has been pressed, notes at once.
import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText } from "../format";
import type { FormPlace, SchedulePayload, SheetPayload } from "../types";
import { Amount, num, rupees } from "./formBoxes";

type Row = Record<string, unknown>;
type Line = { kind: string; amount: string };
type Rent = { months: string; rent_pm: string; city: string; landlord: string; pan: string };
type Quarter = { quarter: string; receipt: string; paid: string; deducted: string; deposited: string };
type Said = { at: string; text: string };
interface Working {
  regime: string; from: string; to: string; category: string; govt: boolean;
  a: string; b: string; c: string; gross: string; exempts: string[]; exempt: string; hra_exempt: string; net: string; standard: string;
  income: string; nps: string; tds: string; quarters: { deducted: string };
  from_split: { basic_da: string; hra_received: string; nps: string };
  errors: Said[]; notes: Said[]; offer: [string, string, boolean][]; words: Record<string, string>;
  perq_exempts: string[]; perq_words: Record<string, string>; block: Record<string, string>;
}

const PARTS = { a: ["s17_1", "allowances"], b: ["s17_2"], c: ["s17_3"] } as const;
type Part = keyof typeof PARTS;
const QUARTERS = ["Q1", "Q2", "Q3", "Q4"], QUARTER_WORDS = ["Apr-Jun", "Jul-Sep", "Oct-Dec", "Jan-Mar"];
const EMP = ["name", "tan", "category", "from"];
const BLANK_RENT: Rent = { months: "", rent_pm: "", city: "other", landlord: "", pan: "" };

/** The box an error of the return led to. */
function boxFor(at: FormPlace | undefined, data: Row): string {
  const first = "#f16-employer_name";
  if (!at) return first;
  if (at.table === "salary") {
    const kind = (data.salary as Line[] | undefined)?.[at.index ?? 0]?.kind;
    return `#f16-${(Object.keys(PARTS) as Part[]).find((p) => (PARTS[p] as readonly string[]).includes(kind ?? "")) ?? "a"}`;
  }
  if (at.table === "exemptions" && at.index !== null) return `#f16-ex-${at.index}, #f16-hra_received`;
  if (at.table) return first;
  return ({ basic: "#f16-basic_da", da: "#f16-basic_da", rent_paid: "#f16-rent-0-rent_pm", landlord_pan: "#f16-rent-0-pan", city: "#f16-rent-0-city" } as Record<string, string>)[at.field] ?? `#f16-${at.field || "employer_name"}`;
}

/** The form as it opens: what the employer block already knows stands in the boxes still empty. */
const withBlock = (data: Row, work: Working | null): Row =>
  (work ? { ...data, ...Object.fromEntries(Object.entries(work.block).filter(([k, v]) => v && !data[k])) } : data);

export default function Form16Form({ compId, start, focus, onClose, onSheet }: {
  compId: number; start: SchedulePayload; focus?: FormPlace; onClose: () => void; onSheet: (p: SheetPayload) => void;
}) {
  const [sched, setSched] = useState(start);
  const [data, setData] = useState<Row>(() => withBlock(start.data, (start.outputs.form as Working | undefined) ?? null));
  const [work, setWork] = useState<Working | null>((start.outputs.form as unknown as Working) ?? null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [tried, setTried] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [state, setState] = useState<{ text: string; cls: string }>({ text: "", cls: "" });
  const [busy, setBusy] = useState(false);
  const previewNo = useRef(0);
  const root = useRef<HTMLDivElement>(null);
  const wantFocus = useRef<string | null>(boxFor(focus, start.data));
  const locked = sched.locked;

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

  // a form with nothing saved in it comes without a working: the server works out the empty one
  useEffect(() => {
    if (work) return;
    api.previewSchedule(compId, start.row_id, start.data).then((r) => {
      const w = r.outputs.form as unknown as Working;
      setData((d) => withBlock(d, w)); setWork(w);
    }).catch((e) => setState({ text: errorText(e), cls: "bad" }));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // the working of the form as typed, a moment after the last key
  useEffect(() => {
    if (!dirty || locked) return;
    const no = ++previewNo.current;
    const t = window.setTimeout(async () => {
      try {
        const r = await api.previewSchedule(compId, sched.row_id, data);
        if (no === previewNo.current) { setWork(r.outputs.form as unknown as Working); if (state.cls === "bad" && !tried) setState({ text: "", cls: "" }); }
      } catch (e) {
        if (no === previewNo.current) setState({ text: errorText(e), cls: "bad" });
      }
    }, 200);
    return () => window.clearTimeout(t);
  }, [data, dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!work) return <div className="overlay f16-overlay" onMouseDown={onClose}><div className="f16"><main><header><h1>Salary as per Form 16</h1></header>
    <footer><p className={state.cls}>{state.text || "Opening…"}</p></footer></main></div></div>;

  const set = (values: Row) => { setData((d) => ({ ...d, ...values })); setDirty(true); if (!tried) setState({ text: "", cls: "" }); };
  const list = <T,>(name: string) => ((data[name] as T[] | undefined) ?? []);
  const options = (table: string): [string, string][] =>
    (sched.schema.sections.find((s) => s.table?.name === table)?.table?.columns[0].options ?? []) as [string, string][];

  // items 1(a) to 1(c): typed as a total, or as a break-up
  const typed = (p: Part) => list<Line>("salary").filter((i) => (PARTS[p] as readonly string[]).includes(i.kind)).reduce((t, i) => t + num(i.amount), 0);
  const setTyped = (p: Part, v: string) =>
    set({ salary: [...list<Line>("salary").filter((i) => !(PARTS[p] as readonly string[]).includes(i.kind)), ...(v.trim() ? [{ kind: PARTS[p][0], amount: v }] : [])] });
  const split = (p: Part) => list<Line>(`split_${p}`);
  const setSplit = (p: Part, rows: Line[]) => set({ [`split_${p}`]: rows });
  const exemptions = list<Line & { description?: string }>("exemptions");
  const hraOn = !!work.offer.find(([k, , ok]) => k === "hra" && ok) && exemptions.some((e) => e.kind === "hra");
  const rents = list<Rent>("rents").length ? list<Rent>("rents") : [BLANK_RENT];
  const quarters: Quarter[] = QUARTERS.map((q, i) => {
    const kept: Partial<Quarter> = list<Quarter>("quarters").find((x) => x.quarter === q) ?? list<Quarter>("quarters")[i] ?? {};
    return { receipt: "", paid: "", deducted: "", deposited: "", ...kept, quarter: q };
  });
  const old = work.regime === "old";
  const npsTyped = num(data.nps_employer) || num(work.from_split.nps);

  const toggle = (k: string, focus: string) => { setOpen((o) => ({ ...o, [k]: !o[k] })); wantFocus.current = focus; };
  const shown = (ats: string[]) => [
    ...(tried ? work.errors : []).filter((e) => ats.includes(e.at)).map((e, i) => <div key={`e${i}`} className="e">{e.text}</div>),
    ...work.notes.filter((e) => ats.includes(e.at)).map((e, i) => <div key={`w${i}`} className="w">{e.text}</div>)];
  const says = (at: string, extra?: React.CSSProperties) => { const s = shown([at]); return s.length ? <div className="m" style={extra}>{s}</div> : null; };

  const save = async (): Promise<boolean> => {
    if (locked || busy) return false;
    setTried(true);
    setBusy(true);
    try {
      const r = await api.saveSchedule(compId, sched.row_id, data, true);
      previewNo.current++;
      setSched(r.schedule); setData(r.schedule.data); setWork(r.schedule.outputs.form as unknown as Working);
      setDirty(false); onSheet(r.sheet);
      setState({ text: "Saved.", cls: "ok" });
      return true;
    } catch (e) {
      setState({ text: errorText(e), cls: "bad" });  // "Fix 3 items marked in red.", or why the server refused
      setBusy(false);
      await api.previewSchedule(compId, sched.row_id, data).then((r) => setWork(r.outputs.form as unknown as Working)).catch(() => undefined);
      window.setTimeout(() => root.current?.querySelector(".m .e")?.scrollIntoView({ block: "center" }));
      return false;
    } finally {
      setBusy(false);
    }
  };
  const close = () => { if (dirty && !confirm("Close without saving the changes in this form?")) return; onClose(); };

  // Ctrl+S, Ctrl+Enter and Esc wherever the cursor is, also after Save took it off a box
  keysAt.current = (e: KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); if (!e.repeat) save().then((ok) => ok && onClose()); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
  };
  const onKey = (e: React.KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && t.matches("input")) {
      e.preventDefault();
      const all = [...root.current!.querySelectorAll<HTMLElement>("input:not(:disabled), select:not(.pick), .go")].filter((x) => x.offsetParent);
      all[all.indexOf(t) + 1]?.focus();
    }
  };

  // ---------------------------------------------------------------- boxes
  const box = (id: string, label: string, value: unknown, onChange: (v: string) => void, cls = "n", more: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Amount id={id} label={label} value={value} onChange={onChange} cls={cls} disabled={locked} more={more} />);
  const out = (v: unknown) => <output>{rupees(v)}</output>;
  const link = (k: string, words: string, focus: string) => (
    <button type="button" className="l" aria-expanded={!!open[k]} onClick={() => toggle(k, focus)}>{open[k] ? "Close" : words}</button>);
  const row = (no: string, label: string, val: React.ReactNode, at = "", cls = "", btn: React.ReactNode = null) => (
    <div className={`r ${cls}`}><i>{no}</i><span>{label}</span>{btn ?? <span />}{val}{at && says(at)}</div>);
  const pick = (id: string, choices: [string, string][], words: string, onPick: (k: string) => void) => (
    <select className="pick" id={id} aria-label={words} value="" disabled={locked} onChange={(e) => e.target.value && onPick(e.target.value)}>
      <option value="">{words}</option>{choices.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>);
  const del = (label: string, run: () => void) => <button type="button" className="x" aria-label={`Remove ${label}`} disabled={locked} onClick={run}>×</button>;

  const item = (p: Part, no: string, label: string) => {
    const rows = split(p), choices = options(`split_${p}`), has = rows.length > 0, words = (k: string) => choices.find(([c]) => c === k)?.[1] ?? k;
    return (
      <Fragment>
        {row(no, label, has ? out(work[p]) : box(`f16-${p}`, label, typed(p) || "", (v) => setTyped(p, v)), p, "",
          <button type="button" className="l" aria-expanded={!!open[p]} onClick={() => toggle(p, `#f16-pick-${p}`)}>{open[p] ? "Close" : has ? "View break-up" : "Break-up"}</button>)}
        {open[p] && <div className="sub">
          {rows.map((x, i) => (
            <div className="s" key={i}><span>{words(x.kind)}</span>
              {box(`f16-split-${p}-${i}`, words(x.kind), x.amount, (v) => setSplit(p, rows.map((y, j) => (j === i ? { ...y, amount: v } : y))))}
              {del(words(x.kind), () => setSplit(p, rows.filter((_, j) => j !== i)))}</div>))}
          <div className="s">{pick(`f16-pick-${p}`, choices.filter(([k]) => !rows.some((x) => x.kind === k)), "+ Add item", (k) => {
            setSplit(p, [...rows, { kind: k, amount: rows.length ? "" : String(typed(p) || "") }]);
            wantFocus.current = `#f16-split-${p}-${rows.length}`;
          })}<span /><span /></div>
        </div>}
      </Fragment>);
  };

  const perqs = list<Line & { description?: string }>("exempt_perqs");
  const exOpen = open.ex || exemptions.length > 0 || perqs.length > 0;
  const exList = work.offer.filter(([k, , ok]) => ok && !exemptions.some((x) => x.kind === k)).map(([k, l]) => [k, l] as [string, string]);
  // from the first change of a box behind it, HRA is worked out here: the figure printed on the certificate gives way
  const forHra = (values: Row) => set({ ...values, exemptions: exemptions.map((x) => (x.kind === "hra" ? { ...x, amount: "" } : x)) });
  const setRents = (rs: Rent[]) => forHra({ rents: rs, rent_paid: "" });
  const setPay = (v: string) => (hraOn ? forHra : set)({ basic_da: v, basic: "", da: "" });
  const auto = (key: "hra_received" | "basic_da", label: string) => num(work.from_split[key])
    ? <label>{label}<input className="n" value={rupees(work.from_split[key])} disabled /></label>
    : <label>{label}{box(`f16-${key}`, label, data[key], (v) => (key === "basic_da" ? setPay(v) : forHra({ [key]: v })))}</label>;
  const rentBlock = (
    <Fragment>
      <div className="g">{auto("hra_received", "HRA received")}{auto("basic_da", "Basic and DA")}</div>
      {rents.map((x, i) => {
        const put = (v: Partial<Rent>) => setRents(rents.map((y, j) => (j === i ? { ...y, ...v } : y)));
        return (
          <div className="g" key={i}>
            <label>Months{box(`f16-rent-${i}-months`, "Months", x.months, (v) => put({ months: v }), "n")}</label>
            <label>Rent per month{box(`f16-rent-${i}-rent_pm`, "Rent per month", x.rent_pm, (v) => put({ rent_pm: v }))}</label>
            <label>City<select id={`f16-rent-${i}-city`} value={x.city} disabled={locked} onChange={(e) => put({ city: e.target.value })}>
              <option value="metro">Delhi, Mumbai, Kolkata, Chennai</option><option value="other">Other city</option></select></label>
            <label>Landlord name{box(`f16-rent-${i}-landlord`, "Landlord name", x.landlord, (v) => put({ landlord: v }), "")}</label>
            <label>Landlord PAN{box(`f16-rent-${i}-pan`, "Landlord PAN", x.pan, (v) => put({ pan: v.toUpperCase() }), "up", { maxLength: 10 })}</label>
            {rents.length > 1 && <button type="button" disabled={locked} onClick={() => setRents(rents.filter((_, j) => j !== i))}>Remove</button>}
          </div>);
      })}
      <button type="button" className="l" disabled={locked} onClick={() => { setRents([...rents, BLANK_RENT]); wantFocus.current = `#f16-rent-${rents.length}-months`; }}>+ Add another rent</button>
    </Fragment>);

  /** Cells copied from Excel into the quarterly table: they fill it from the box the cursor is in. */
  const pasteQuarters = (e: React.ClipboardEvent) => {
    const at = (e.target as HTMLElement).id.match(/^f16-q(\d)-(\w+)$/), words = e.clipboardData.getData("text/plain").replace(/\r?\n$/, "");
    if (!at || !/[\t\n]/.test(words)) return;
    e.preventDefault();
    (e.target as HTMLElement).blur();
    const cols = ["receipt", "paid", "deducted", "deposited"], from = cols.indexOf(at[2]), next = quarters.map((q) => ({ ...q }) as Record<string, string>);
    words.split(/\r?\n/).forEach((l, r) => l.split("\t").forEach((v, c) => { const q = next[Number(at[1]) + r], k = cols[from + c]; if (q && k) q[k] = v.trim(); }));
    set({ quarters: next });
  };
  const setQuarter = (i: number, v: Partial<Quarter>) => set({ quarters: quarters.map((q, j) => (j === i ? { ...q, ...v } : q)) });
  const tdsFromQuarters = num(work.quarters.deducted);
  const showPay = npsTyped > 0 && !hraOn && !num(work.from_split.basic_da);

  return (
    <div className="overlay f16-overlay" onMouseDown={close}>
      <div className="f16" ref={root} onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey} role="dialog" aria-label="Salary as per Form 16"
           onFocus={(e) => { if ((e.target as HTMLElement).matches("input.n")) (e.target as HTMLInputElement).select(); }}>
        <main>
          <header><h1>Salary as per Form 16</h1><span className="regime">{old ? "Old regime" : "New regime"}</span>
            <button type="button" className="shut" aria-label="Close" onClick={close}>×</button></header>
          <div className="emp">
            <label className="w">Employer name{box("f16-employer_name", "Employer name", data.employer_name, (v) => set({ employer_name: v }), "", { autoComplete: "off" })}</label>
            <label>TAN{box("f16-tan", "TAN", data.tan, (v) => set({ tan: v.toUpperCase() }), "up", { maxLength: 10, autoComplete: "off" })}</label>
            <label>Type of employer<select id="f16-category" value={String(data.employer_category || work.category || "")} disabled={locked}
              onChange={(e) => set({ employer_category: e.target.value })}>
              {(sched.schema.sections.flatMap((s) => s.fields ?? []).find((f) => f.name === "employer_category")?.options ?? []).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select></label>
            <label>Worked from<input id="f16-from" type="date" value={String(data.period_from || work.from || "")} disabled={locked} onChange={(e) => set({ period_from: e.target.value })} /></label>
            <label>Worked to<input id="f16-to" type="date" value={String(data.period_to || work.to || "")} disabled={locked} onChange={(e) => set({ period_to: e.target.value })} /></label>
            {shown(EMP).length > 0 && <div className="m" style={{ gridColumn: "1/-1", padding: 0 }}>{shown(EMP)}</div>}
          </div>
          <div>
            {item("a", "1(a)", "Salary u/s 17(1)")}
            {item("b", "1(b)", "Perquisites u/s 17(2)")}
            {item("c", "1(c)", "Profits in lieu of salary u/s 17(3)")}
            {row("1(d)", "Gross salary", out(work.gross), "", "t")}
            {row("2", "Less: Exempt allowances u/s 10", out(work.exempt), "exempt", "", exOpen ? null : link("ex", "Add", "#f16-pick-ex"))}
            {exOpen && <div className="sub">
              {exemptions.map((e, i) => {
                const words = work.words[e.kind] ?? e.kind, allowed = work.offer.find(([k]) => k === e.kind)?.[2] ?? old;
                return (
                  <Fragment key={i}>
                    <div className="s"><span>{words}{e.description ? `: ${e.description}` : ""}</span>
                      {e.kind === "hra" || !allowed ? <output>{rupees(work.exempts[i])}</output>
                        : box(`f16-ex-${i}`, words, e.amount, (v) => set({ exemptions: exemptions.map((x, j) => (j === i ? { ...x, amount: v } : x)) }))}
                      {del(words, () => set({ exemptions: exemptions.filter((_, j) => j !== i) }))}</div>
                    {e.kind === "hra" && hraOn && rentBlock}
                  </Fragment>);
              })}
              {perqs.map((e, i) => {
                const words = work.perq_words[e.kind] ?? e.kind;
                return (
                  <div className="s" key={`p${i}`}><span>{words}{e.description ? `: ${e.description}` : ""}</span>
                    {box(`f16-perq-${i}`, words, e.amount, (v) => set({ exempt_perqs: perqs.map((x, j) => (j === i ? { ...x, amount: v } : x)) }))}
                    {del(words, () => set({ exempt_perqs: perqs.filter((_, j) => j !== i) }))}</div>);
              })}
              <div className="s">{pick("f16-pick-ex", exList, "+ Add exemption", (k) => {
                set({ exemptions: [...exemptions, { kind: k, amount: "" }], ...(k === "hra" && !list<Rent>("rents").length ? { rents: [BLANK_RENT] } : {}) });
                wantFocus.current = k === "hra" ? (num(work.from_split.hra_received) ? "#f16-rent-0-months" : "#f16-hra_received") : `#f16-ex-${exemptions.length}`;
              })}<span /><span /></div>
            </div>}
            {row("3", "Taxable salary", out(work.net), "", "big")}
            {row("4(a)", "Less: Standard deduction", out(work.standard))}
            {old && work.govt && row("4(b)", "Less: Entertainment allowance", box("f16-ded_16ii", "Entertainment allowance", data.ded_16ii, (v) => set({ ded_16ii: v })))}
            {row("4(c)", "Less: Professional tax", box("f16-ded_16iii", "Professional tax", data.ded_16iii, (v) => set({ ded_16iii: v })), "ptax")}
            {row("6", "Income from salaries", out(work.income), "income", "t")}
            {row("10(f)", "Employer NPS, included in 1(a)", num(work.from_split.nps) ? out(work.nps)
              : box("f16-nps_employer", "Employer NPS", data.nps_employer, (v) => set({ nps_employer: v })), "nps")}
            {showPay && row("", "Basic and DA for the year", box("f16-basic_da", "Basic and DA for the year", data.basic_da, setPay))}
            {row("", "Tax deducted (TDS)", tdsFromQuarters ? <input className="n" id="f16-tds" aria-label="Tax deducted" value={rupees(tdsFromQuarters)} disabled />
              : box("f16-tds", "Tax deducted", data.tds, (v) => set({ tds: v })), "tds")}
            <div className="r" style={{ gridTemplateColumns: "1fr" }}>
              <button type="button" className="l" aria-expanded={!!open.more} style={{ justifySelf: "start", padding: 0 }} onClick={() => toggle("more", "#f16-employer_address")}>
                {open.more ? "Close more details" : "More details: address, quarterly TDS"}</button></div>
            {open.more && <div className="sub" onPaste={pasteQuarters}>
              <div className="g" style={{ gridTemplateColumns: "2fr 1fr" }}>
                <label>Employer address{box("f16-employer_address", "Employer address", data.employer_address, (v) => set({ employer_address: v }), "")}</label>
                <label>Regime in Form 16<select id="f16-employer_regime" value={String(data.employer_regime ?? "")} disabled={locked} onChange={(e) => set({ employer_regime: e.target.value })}>
                  <option value="">Not known</option><option value="new">New regime</option><option value="old">Old regime</option></select></label>
              </div>
              <div className="q h"><b /><span>Receipt no.</span><span>Salary paid</span><span>TDS</span><span>Deposited</span></div>
              {quarters.map((q, i) => (
                <div className="q" key={q.quarter}><b style={{ fontWeight: 500 }}>{QUARTER_WORDS[i]}</b>
                  {([["receipt", "Receipt no.", ""], ["paid", "Salary paid", "n"], ["deducted", "TDS", "n"], ["deposited", "Deposited", "n"]] as const).map(([k, l, c]) =>
                    <Fragment key={k}>{box(`f16-q${i}-${k}`, `${l}, quarter ${i + 1}`, q[k], (v) => setQuarter(i, { [k]: v }), c, { placeholder: l })}</Fragment>)}
                </div>))}
            </div>}
          </div>
          <footer><p className={state.cls} aria-live="polite">{locked ? "This return is locked; the form can be read, not changed." : state.text}</p>
            <button type="button" className="go" disabled={locked || busy} onClick={() => save()}>Save</button></footer>
        </main>
      </div>
    </div>
  );
}
