// GSTR-2B against the books. Four kinds of rows with four different remedies, gone through one after the other, and then what
// comes out of it: the input credit of GSTR-3B. Rows of the portal are pale yellow, those of the books white.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import GstImportDialog from "../components/GstImportDialog";
import { ChangeLog } from "../components/GstImportParts";
import GstPurchase from "../components/GstPurchase";
import GstToolbar, { FilterBar, Help, NOTHING, matches, partiesOf } from "../components/GstToolbar";
import type { Sought } from "../components/GstToolbar";
import StagingGrid from "../components/StagingGrid";
import type { Stack } from "../components/StagingGrid";
import useLostKeys from "../components/useLostKeys";
import { dmy, dmyTime, errorText, inr } from "../format";
import { gst } from "../gstApi";
import type { CellChange, Offer, Recon, ReconRow, StagedBlock, StagedLine } from "../gstApi";

const s = (n: number) => (n === 1 ? "" : "s");
const FOR = [["return", "for this return"], ["client", "for this client"], ["firm", "for the firm"], ["installation", "for the installation"]];

/** The three tables of purchases, as the screen of the return has them. */
const TABLES = [["P_B2B", "B2B"], ["P_RC", "B2B RC - Reverse Chargeable"], ["P_NOTES", "Credit / Debit notes"]];
/** An import of goods and the credit of an input service distributor are in none of the three. */
const tableOf = (r: ReconRow) => (r.kind === "CN" || r.kind === "DN" ? "P_NOTES" : r.kind !== "INV" ? "" : r.cells.reverse_charge === "Yes" ? "P_RC" : "P_B2B");
const KEYS: [string, string][] = [["Y N P", "Yes, No or Pending in 'ITC Availability'"], ["Enter or F2", "type in the cell"], ["Ctrl+Enter", "the same into the whole marked block"], ["Ctrl+Z", "undo your last answer on this step"], ["Ctrl+Y", "do it again"], ["Ctrl+C and Ctrl+V", "copy and paste, also from Excel"], ["Esc", "leave the table"]];
const HOW = ["The purchases themselves come from the books: import them, type them in, or correct one with the button below the table.", "Delete takes a purchase out of the books here. A row of GSTR-2B cannot be deleted: answer it with No.", "Pending rows come over once, when a month is opened for the first time. After a change in the month before, 'Import pending rows from previous month' brings them again."];

/** A row of the reconciliation as a line of the grid. */
function asLine(r: ReconRow, i: number, all: ReconRow[]): StagedLine {
  const next = all[i + 1];
  return { key: r.key, kind: "line", cells: r.cells, formulas: null, raw: [], used: [], doc: "", problem: "", todo: "", reason: r.reason, final: false, asked: r.open && !r.cells.availability ? ["availability"] : [], dropped: false, late: false, can_late: false, typed: r.typed, place: "", state: "", changes: [], notes: r.notes, goes_to: "",
    side: r.origin === "TWOB" ? "GSTR-2B" : "Books", tone: r.origin === "TWOB" ? "portal" : "books", open: r.open, broke: r.differs, pair_end: r.partner !== null && all[i - 1]?.id === r.partner && next !== undefined };
}

export default function GstReconcile() {
  const id = Number(useParams().id);
  const [search, setSearch] = useSearchParams();
  const on = search.get("on") ?? "", notes = search.get("only") === "P_NOTES" || search.get("view") === "notes"; // the notes are a table without steps
  const view = notes ? "notes" : search.get("view") ?? "", only = notes ? "P_NOTES" : search.get("only") ?? "";
  const qc = useQueryClient();
  const nav = useNavigate();
  const key = ["gst-recon", id, on, view];
  const q = useQuery({ queryKey: key, queryFn: () => gst.recon(id, on, view), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false, placeholderData: (old) => (old?.registration.id === id && old.on === on ? old : undefined) });
  const d = q.data;
  const [error, setError] = useState("");
  const [told, setTold] = useState<string[]>([]);
  const [busy, setBusy] = useState(0);
  const [open, setOpen] = useState<{ kind: "import"; title: string; offers: Offer[]; notConnected: string; first?: "PORTAL" } | { kind: "log" } | { kind: "purchase"; row: number } | null>(null);
  const [at, setAt] = useState<string | null>(null); // the row the grid is on
  const [sought, setSought] = useState<Sought>(NOTHING);
  const [stack, setStack] = useState<Stack | null>(null);
  const [help, setHelp] = useState(false);
  const line = useRef<Promise<boolean>>(Promise.resolve(true)); // one after the other: an older answer never overwrites a newer
  const keep = useRef<Set<number>>(new Set()); // rows answered in this view stay in sight until another one is opened
  const begun = useRef("");
  const next = useRef<HTMLButtonElement>(null);
  useLostKeys("Escape", "F12");
  useEffect(() => { keep.current = new Set(); setError(""); }, [id, on, view]);
  useEffect(() => { setTold([]); }, [id, on]);

  const run = useCallback((call: () => Promise<Recon>) => {
    const then = line.current.then(async () => {
      setBusy((n) => n + 1);
      try {
        const now = await call();
        qc.setQueryData(["gst-recon", id, on, view], now);
        qc.removeQueries({ queryKey: ["gst-screen"] }); // not the return as it was before, not even for a moment
        if (now.told.length) setTold(now.told);
        setError("");
        return true;
      } catch (e) { setError(errorText(e)); return false; } finally { setBusy((n) => n - 1); }
    });
    line.current = then;
    return then;
  }, [id, on, view]); // eslint-disable-line react-hooks/exhaustive-deps
  // both lists are there: matching them is what this page is opened for
  useEffect(() => {
    if (!d || q.isPlaceholderData || d.action !== "RECONCILE" || d.lock || d.begun && !d.stale || begun.current === `${id}${on}`) return;
    begun.current = `${id}${on}`;
    run(() => gst.match(id, on, view));
  }, [d, q.isPlaceholderData]); // eslint-disable-line react-hooks/exhaustive-deps

  // a pair stays a pair: when one of the two is looked for, the other one is shown beside it
  const some = only !== "" && !notes || sought.text.trim() !== "" || sought.party !== "";
  const seen = useMemo(() => {
    const all = d?.rows ?? [];
    if (!some) return all;
    const hit = new Set(all.filter((x) => (!only || notes || tableOf(x) === only) && (!sought.party || [x.cells.supplier_gstin, x.cells.supplier_name].includes(sought.party)) && matches([...Object.values(x.cells), dmy(x.cells.doc_date)], sought.text)).map((x) => x.id));
    return all.filter((x) => hit.has(x.id) || (x.partner !== null && hit.has(x.partner)));
  }, [d, some, only, notes, sought]);
  const block = useMemo<StagedBlock | null>(() => (d?.begun ? { key: d.view, title: "Rows of the reconciliation", editable: !d.lock, formulas: false, sides: true, fixed: d.fixed, columns: d.columns, rows: seen.map(asLine), total: some ? {} : d.total } : null), [d, seen, some]);
  const onActive = useCallback((r: StagedLine | null) => setAt(r?.key ?? null), []);
  if (!d) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;

  const r = d.registration, back = `/gst/${id}?${new URLSearchParams({ on: d.on })}`;
  const show = (of: string) => setSearch({ on, ...(view && !notes && of !== "P_NOTES" ? { view } : {}), ...(of ? { only: of } : {}) }, { replace: true });
  const go = (v: string) => { setSearch({ on, view: v, ...(only && !notes ? { only } : {}) }, { replace: true }); setTimeout(() => document.querySelector<HTMLElement>(".staging")?.focus({ preventScroll: true }), 60); };
  const change = (changes: CellChange[]) => {
    const cells = changes.filter((x) => "column" in x).map((x) => ({ row: Number(x.key), column: x.column.replace(/^itc_/, ""), value: x.value }));
    cells.forEach((c) => keep.current.add(c.row));
    return run(() => gst.answer(id, on, d.view, cells, [...keep.current]));
  };
  const step = d.steps.findIndex((x) => x.key === d.view), here = [...d.steps, ...d.views, ...d.others, ...(d.notes ? [d.notes] : [])].find((x) => x.key === d.view), inOthers = d.others.some((x) => x.key === d.view);
  const row = d.rows.find((x) => x.key === at), mate = row && d.rows.find((x) => x.id === row.partner), ofBooks = row?.origin === "BOOKS" ? row : mate?.origin === "BOOKS" ? mate : undefined, decides = row?.open ? row : mate ?? row;
  const place = TABLES.findIndex(([k]) => k === only), tableAt = (i: number) => (TABLES[i] ? { key: TABLES[i][0], label: TABLES[i][1] } : undefined);
  const drop = ofBooks?.document && !d.lock ? { what: `${ofBooks.cells.doc_no}, ${ofBooks.cells.supplier_name} from the books`, go: () => { if (confirm(`Delete ${ofBooks.cells.doc_no} of ${ofBooks.cells.supplier_name} from the books here? Its answer goes with it. This cannot be undone.`)) run(() => gst.dropPurchase(id, on, d.view, ofBooks.id)); } } : null;
  const files = d.books.flatMap((b) => b.imports.filter((o) => !o.typed));
  const bring = () => run(() => gst.bringPending(id, on, d.view)), before = `Import pending rows from previous ${d.type === "MONTH" ? "month" : "quarter"}`;
  const fetchIt = () => setOpen({ kind: "import", title: `GSTR-2B, ${d.period}`, offers: d.fetch.offers, notConnected: d.fetch.not_connected, first: "PORTAL" });
  return (
    <div className="gst-import recon">
      <header className="gst-head">
        <Link to="/gst" className="muted">GST</Link><span className="muted">/</span><Link to={back} className="who">{r.client_name}</Link><b>{r.gstin}</b>
        <span className="muted">/</span><h1>GSTR-2B vs Books</h1><span className="badge indigo">{d.period}</span>{d.completed_at && <span className="badge ok">Completed</span>}
        <span className="grow" /><span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Working…" : ""}</span>
        {d.begun && <button className="btn sm" onClick={() => setOpen({ kind: "log" })}>What was changed</button>}
        <Link className="btn sm" to={`/gst/${id}/comparison?on=${d.on}`}>GSTR-1, 2B &amp; 3B comparison</Link>
        <Link className="btn sm" to={back}>Back to the return</Link>
      </header>
      <section className="recon-sources">
        <div><span className="muted small">GSTR-2B</span>{d.fetched ? <><span>{d.fetched_said}</span><button className="btn sm" disabled={!!d.lock} title="GSTR-2B changes when the portal makes it anew. What is answered here stays" onClick={fetchIt}>Fetch again</button></> : <span>not fetched yet</span>}</div>
        {d.books.map((b) => {
          const typed = b.imports.find((o) => o.typed), files = b.imports.filter((o) => !o.typed);
          return <div key={b.on}><span className="muted small">Purchases in the books, {b.period}</span><span className={b.count ? "" : "late"}>{b.count ? `${b.count} document${s(b.count)}` : "none yet"}</span>
            {!d.lock && files.length > 0 && <button className="btn sm" onClick={() => setOpen({ kind: "import", title: `Purchases in the books, ${b.period}`, offers: files, notConnected: "" })}>Import</button>}
            {!d.lock && typed && <button className="btn sm" onClick={() => { setError(""); gst.takeIn(id, typed, []).then((i) => nav(`/gst/imports/${i.id}`), (e) => setError(errorText(e))); }}>Type them in</button>}</div>;
        })}
        {d.begun && !d.lock && d.before && <div><button className="btn sm" name="pending" disabled={!!busy} title={`They came over from ${d.before} when this was opened for the first time. This brings those that were left pending there since`} onClick={bring}>{before}</button></div>}
        <Ignored d={d} busy={!!busy} onPut={(scope, value) => run(() => gst.tolerance(id, on, view, scope, value))} />
      </section>
      {error && <div className="alert err" role="alert">{error}</div>}
      {d.lock && <div className="alert info">{d.lock.reason}</div>}
      {d.ims?.out_of_date && <div className="alert warn row" role="status" data-outdated><span className="grow">{d.ims.out_of_date}</span><Link className="btn sm" to={`/gst/${id}/ims?on=${d.on}`}>Invoice Management System</Link></div>}
      {told.map((x) => <div key={x} className="alert info row" role="status"><span className="grow">{x}</span><button className="btn ghost sm" aria-label="Close this message" onClick={() => setTold((t) => t.filter((y) => y !== x))}>✕</button></div>)}
      {d.begun && d.waiting > 0 && <div className="alert warn row" role="status" data-waiting><span className="grow">{d.waiting} row{s(d.waiting)} left pending in {d.before} after this was opened: not here yet.</span><button className="btn sm primary" disabled={!!busy} onClick={bring}>{before}</button></div>}
      {!told.length && d.brought?.text && <div className="alert info" role="status">{d.brought.text}</div>}
      {d.action === "FETCH" ? (
        <div className="import-body recon-empty"><h2>GSTR-2B of {d.period} is not here yet</h2><div className="muted">The portal makes it in the middle of the next month, out of what the suppliers filed until then. Without it there is nothing to hold the books against.</div>
          {d.waiting > 0 && <div className="alert info">{d.waiting} pending row{s(d.waiting)} of earlier months {d.waiting === 1 ? "waits" : "wait"} for this reconciliation.</div>}
          <button className="btn primary" autoFocus onClick={fetchIt}>{d.action_label}</button></div>
      ) : !block ? <div className="import-body muted">{busy || !d.lock ? "Matching…" : "It was not reconciled here before the return was filed."}</div> : <>
        {notes ? <div className="recon-notes"><h2>{d.notes?.label}</h2><span className="count">{d.notes?.count}</span><button className="btn sm" onClick={() => show("")}>‹ B2B and B2B RC, with the four steps</button></div> : <nav className="recon-steps" aria-label="Steps of the reconciliation">
          <ol>{d.steps.map((x) => <li key={x.key} className={x.key === d.view ? "on" : ""}><button aria-current={x.key === d.view ? "step" : undefined} onClick={() => go(x.key)}><span className="no">{x.number}</span>{x.label} <span className="count">{x.count}</span>{x.open > 0 && <span className="open-count" title="Without an answer">{x.open} open</span>}</button></li>)}</ol>
          <div className="tabs" role="tablist" aria-label="Views of the result">{d.views.map((x) => <button key={x.key} role="tab" aria-selected={x.key === d.view || x.key === "others" && inOthers} className={`tab${x.key === d.view || x.key === "others" && inOthers ? " on" : ""}`} onClick={() => go(x.key)}>{x.label} <span className="count">{x.count}</span></button>)}</div>
        </nav>}
        <div className={`import-body rows-step${q.isPlaceholderData ? " stale" : ""}`}>
          <div className="recon-says">{inOthers && <select className="select" name="others" aria-label="What is shown" value={d.view} onChange={(e) => go(e.target.value)}>{d.others.map((x) => <option key={x.key} value={x.key}>{x.label} ({x.count})</option>)}</select>}<p data-says>{d.says}</p>{!d.lock && here && here.open > 0 && <button className="btn sm" disabled={!!busy} onClick={() => { if (confirm(`Set 'ITC Availability' to Yes in the ${here.open} row${s(here.open)} without an answer?`)) run(() => gst.answerBlank(id, on, d.view, "YES")); }}>Set the {here.open} blank to Yes</button>}</div>
          {d.view === "available" && d.summary && <Result d={d} busy={!!busy} onComplete={(done) => run(() => gst.complete(id, on, d.view, done))} />}
          <GstToolbar steps={{ undo: stack?.undo ? "your last answer on this step" : "", redo: stack?.redo ? "the answer that was undone" : "" }} busy={!!busy} onBack={(redo) => stack?.back(redo)} remove={drop} open={help} onHelp={() => setHelp(!help)} help={<Help keys={KEYS} columns={d.columns} notes={HOW} />}
                      around={{ prev: tableAt(place < 0 ? -1 : place - 1), next: tableAt(place + 1), go: show }}
                      excel={<><button type="button" className="btn sm" data-tool="excel" disabled={!d.rows.length} title="The rows of this step as an Excel file" onClick={() => { setError(""); gst.reconExcel(id, on, d.view).catch((e) => setError(errorText(e))); }}>Excel export</button>
                        {!d.lock && files.length > 0 && <button type="button" className="btn sm" title="Purchases in the books, from a file" onClick={() => setOpen({ kind: "import", title: `Purchases in the books, ${d.period}`, offers: files, notConnected: "" })}>Import</button>}</>} />
          {d.rows.length > 0 && <FilterBar sought={sought} onSeek={setSought} parties={partiesOf(d.rows, (x) => ({ gstin: x.cells.supplier_gstin, name: x.cells.supplier_name, doc: x.id }))} who="Suppliers" shown={seen.length} all={d.rows.length}>
            <select className="select" name="only" aria-label="Which purchases" value={only} onChange={(e) => show(e.target.value)}><option value="">{notes ? "Purchases and notes" : "All purchases"}</option>{TABLES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
            {only && !notes && !sought.text && !sought.party && <span className="muted small" role="status" data-shown>{seen.length} of {d.rows.length} rows shown</span>}</FilterBar>}
          {block.rows.length ? <StagingGrid key={d.view} block={block} tab={d.view} onChange={change} onActive={onActive} onInsert={() => {}} onDone={() => next.current?.focus()} onStack={setStack} /> : <div className="recon-none muted">{d.rows.length ? "None of the rows of this step is of this kind." : notes ? "No notes this month, neither in GSTR-2B nor in the books." : "No rows here."}</div>}
          {block.rows.length > 0 && <>
            <div className="line-details" role="status">
              {row && row.reason && <div className="alert warn row"><span className="grow"><b>{row.reason === "TAX" ? "Tax mismatch" : "Invoice details mismatch"}:</b> {row.differs.map((c) => d.columns.find((x) => x.name === c)?.label ?? c).join(", ")}. {row.remedy}</span></div>}
              {decides?.notes.map((n) => <div key={n} className="alert info">{n}</div>)}
              {row && !d.lock && <div className="row">
                {ofBooks?.document && <button className="btn sm" onClick={() => setOpen({ kind: "purchase", row: ofBooks.id })}>Correct the purchase</button>}
                {row.can_part && ofBooks && <button className="btn sm" disabled={!!busy} onClick={() => run(() => gst.tellApart(id, on, d.view, ofBooks.id, true))}>Not the same invoice</button>}
                {row.apart && <button className="btn sm" disabled={!!busy} onClick={() => run(() => gst.tellApart(id, on, d.view, row.id, false))}>May be matched again</button>}</div>}
            </div>
            <div className="help-keys"><span><i className="swatch sent" /> GSTR-2B</span><span><i className="swatch" /> Books</span><span><span className="kbd">Y</span> <span className="kbd">N</span> <span className="kbd">P</span> Yes, No, Pending</span><span>only a part of the credit: type the amount in the ITC columns</span><span><span className="kbd">Ctrl+Enter</span> into the whole block</span><span><span className="kbd">Ctrl+Z</span> undo</span><span><span className="kbd">Esc</span> leave the table</span></div>
          </>}
          <About d={d} id={id} />
        </div>
        <div className="commit-bar">
          <div className="grow">{step >= 0 ? <><b>Step {step + 1} of {d.steps.length}.</b> <span className="muted">{here!.open ? `${here!.open} row${s(here!.open)} without an answer.` : here!.count ? "Every row is answered." : "No rows of this kind."}</span></> : notes ? <span className="muted">{d.notes!.open ? `${d.notes!.open} note${s(d.notes!.open)} without an answer.` : "Every note is answered."}</span> : <span className="muted">{d.open ? `${d.open} row${s(d.open)} without an answer in the four steps.` : "Every row is answered."}</span>}</div>
          {notes ? <button className="btn" onClick={() => show("")}>To the invoices</button> : step !== 0 && <button className="btn" onClick={() => go(step > 0 ? d.steps[step - 1].key : d.steps.at(-1)!.key)}>Back</button>}
          {step >= 0 ? <button className="btn primary" ref={next} onClick={() => go(d.steps[step + 1]?.key ?? "available")}>Next: {d.steps[step + 1]?.label ?? "ITC Available"}</button>
            : d.view !== "available" ? <button className="btn primary" ref={next} onClick={() => go("available")}>ITC Available</button> : <Link className="btn primary" to={back}>Back to the return</Link>}
        </div>
      </>}
      {open?.kind === "import" && <GstImportDialog reg={id} title={open.title} offers={open.offers} notConnected={open.notConnected} first={open.first} onClose={() => setOpen(null)} onDone={(i) => nav(`/gst/imports/${i.id}`)} />}
      {open?.kind === "log" && <ChangeLog about="every answer, and every purchase corrected from here" name={["gst-recon-log", id, on]} load={() => gst.reconLog(id, on)} onClose={() => setOpen(null)} />}
      {open?.kind === "purchase" && <GstPurchase reg={id} on={on} row={open.row} onClose={() => setOpen(null)} onSend={async (call) => { const ok = await run(() => call(d.view)); if (ok) setOpen(null); return ok; }} error={error} />}
    </div>
  );
}

/** The difference in tax that is nothing. Typed here, it holds for the scope that is chosen beside it. */
function Ignored({ d, busy, onPut }: { d: Recon; busy: boolean; onPut: (scope: string, value: string | null) => Promise<boolean> }) {
  const t = d.tolerance;
  const [scope, setScope] = useState("client");
  const [text, setText] = useState(t.value);
  useEffect(() => setText(t.value), [t.value, t.scope]);
  const own = t.chain.find((c) => c.scope === t.scope), broader = [...t.chain].reverse().find((c) => c !== own);
  const send = () => { if (text.trim() !== t.value) onPut(scope, text.trim()).then((ok) => ok || setText(t.value)); };
  return (
    <form className="ignored" onSubmit={(e) => { e.preventDefault(); send(); }}>
      <label>Ignore Tax difference up to Rs. <input className="input num" name="tolerance" inputMode="decimal" disabled={!!d.lock} value={text} onChange={(e) => setText(e.target.value)} /></label>
      <span className={`badge${t.differs ? " warn" : ""}`} data-scope={t.scope}>{t.scope_label}</span>
      {text.trim() !== t.value && <><select className="select" aria-label="For whom this holds" value={scope} onChange={(e) => setScope(e.target.value)}>{FOR.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select><button className="btn sm primary" disabled={busy}>Set</button></>}
      {text.trim() === t.value && broader && !d.lock && (t.scope === "client" || t.scope === "return") && <button type="button" className="btn sm" disabled={busy} onClick={() => onPut(t.scope, null)}>Back to the {broader.label} ({broader.value})</button>}
    </form>
  );
}

/** What the rows come to for each kind of tax, and the step into GSTR-3B. */
function Result({ d, busy, onComplete }: { d: Recon; busy: boolean; onComplete: (done: boolean) => void }) {
  const n = d.summary!;
  const cells = (of: Record<string, string>) => n.columns.map((c) => <td key={c.name} className="num">{inr(of[c.name]) || "0"}</td>);
  const line = (x: (typeof n.rows)[number], sign = "") => <tr key={x.key} data-line={x.key} className={x.kind}><th scope="row">{sign}{x.label}</th>{cells(x.values)}</tr>;
  return (
    <div className="recon-result">
      <table className="fixed-form">
        <thead><tr><th>ITC Available</th>{n.columns.map((c) => <th key={c.name} className="num amt">{c.label}</th>)}</tr></thead>
        <tbody>{n.rows.map((x) => line(x, x.kind === "less" ? "− " : x.kind === "total" ? "= " : ""))}
          {n.parts.length > 0 && <tr className="part-of"><th colSpan={n.columns.length + 1}>What the difference is made of</th></tr>}{n.parts.map((x) => line({ ...x, key: `part-${x.key}`, kind: "part" }))}
          {line({ ...n.total, kind: "total net" })}</tbody>
      </table>
      <div className="stack">
        <div className="muted small" data-footnote>{n.footnote}{n.unanswered > 0 && ` (${n.unanswered} now)`}</div>
        <ul className="defaults">{n.defaults.map((x) => <li key={x}>{x}</li>)}</ul>
        <div className="muted small">{n.note}</div>
        {d.completed_at ? <div className="alert info stack"><span>Completed on {dmyTime(d.completed_at)}{d.completed_by && ` by ${d.completed_by}`}. The total is in GSTR-3B, "{n.total.label}", and follows every change made here.</span>{!d.lock && <button className="btn sm" disabled={busy} onClick={() => { if (confirm("Take the result out of GSTR-3B again?")) onComplete(false); }}>Take it out of GSTR-3B</button>}</div>
          : !d.lock && <button className="btn primary" name="complete" disabled={busy} onClick={() => { if (!d.open || confirm(`${d.open} row${s(d.open!)} without an answer. Rows of the books count, those of GSTR-2B do not. Complete it all the same?`)) onComplete(true); }}>Complete: put it into GSTR-3B</button>}
      </div>
    </div>
  );
}

/** What was compared with what, and what a monthly statement cannot show. */
function About({ d, id }: { d: Recon; id: number }) {
  return (
    <div className="recon-about">
      <details><summary>What is compared with what</summary><table className="list"><thead><tr><th>In the books</th><th>In GSTR-2B</th><th>How</th></tr></thead><tbody>{d.compared.map((c) => <tr key={c.books}><td>{c.books}</td><td>{c.twob}</td><td>{c.rule}</td></tr>)}</tbody></table></details>
      <details><summary>What this cannot show</summary><div>{d.blind_spot} <Link to={`/gst/${id}/only-in-2a?on=${d.year_on}`}>Invoices only in GSTR-2A (not in 2B)</Link></div></details>
    </div>
  );
}
