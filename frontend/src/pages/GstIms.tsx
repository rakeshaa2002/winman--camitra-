// The Invoice Management System: what suppliers declared is accepted, rejected or kept pending before the portal makes GSTR-2B of
// it, and what the customers did to the client's own documents. Nothing is answered by itself. Pale yellow: the portal has it so.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "../api";
import GstImportDialog from "../components/GstImportDialog";
import { ChangeLog } from "../components/GstImportParts";
import { ReduceDialog, RemarkDialog } from "../components/GstImsDialogs";
import GstToolbar, { FilterBar, Help, NOTHING, matches, partiesOf } from "../components/GstToolbar";
import type { Sought } from "../components/GstToolbar";
import StagingGrid from "../components/StagingGrid";
import type { Stack } from "../components/StagingGrid";
import useLostKeys from "../components/useLostKeys";
import { dmy, errorText, today } from "../format";
import { gst } from "../gstApi";
import type { CellChange, Ims, ImsAnswer, ImsNote, ImsReduce, ImsRow, StagedBlock, StagedLine } from "../gstApi";

const s = (n: number) => (n === 1 ? "" : "s");
const KINDS = [["INV", "Invoices"], ["DN", "Debit notes"], ["CN", "Credit notes"], ["ECO", "E-commerce documents"], ["BOE", "Bills of entry"]];
const STATES: [string, string, (r: ImsRow) => boolean][] = [
  ["NONE", "No action", (r) => !r.action], ["ACCEPT", "Accepted", (r) => r.action === "ACCEPT"], ["REJECT", "Rejected", (r) => r.action === "REJECT"], ["PENDING", "Pending", (r) => r.action === "PENDING"],
  ["REVIEW", "To be looked at", (r) => !r.action && r.suggested?.action === "REVIEW"], ["UNSENT", "Not on the portal yet", (r) => r.unsent]];
const DO: [ImsAnswer, string][] = [["ACCEPT", "Accept"], ["REJECT", "Reject"], ["PENDING", "Keep pending"], ["NONE", "No action"]];
const KEYS: [string, string][] = [["A R P N", "Accept, Reject, Pending or No action in 'Action'"], ["Enter or F2", "type in the cell"], ["Ctrl+Enter", "the same into the whole marked block"], ["Ctrl+Z", "undo your last answer"], ["Ctrl+Y", "do it again"]];
const HOW = ["A document without an answer counts as accepted when the portal makes GSTR-2B.", "A credit note can be left pending for one tax period only. A bill of entry cannot be rejected.", "The buttons below the table answer all rows that are shown: filter them first.",
  "Reverse-charge invoices are not in the Invoice Management System. They are in GSTR-2B."];

const asLine = (r: ImsRow): StagedLine => ({ key: r.key, kind: "line", cells: r.cells, formulas: null, raw: [], used: [], doc: "", problem: "", todo: "", reason: "", final: false, asked: [], dropped: false, late: false, can_late: false, typed: [], place: "", state: "", changes: [], notes: r.notes, goes_to: "",
  side: r.side, tone: r.unsent || typeof r.id === "string" ? "books" : "portal", open: r.open });

type Open = { kind: "import" } | { kind: "log" } | { kind: "many"; action: ImsAnswer; rows: ImsRow[]; books?: boolean }
  | { kind: "reduce"; notes: ImsNote[]; heads: { name: string; label: string }[]; send: (reduce: ImsReduce) => Promise<Ims>; done: (ok: boolean) => void };

export default function GstIms() {
  const id = Number(useParams().id);
  const [search, setSearch] = useSearchParams();
  const on = search.get("on") ?? "", side = search.get("side") === "OUT" ? "OUT" : "IN";
  const qc = useQueryClient();
  const nav = useNavigate();
  const key = ["gst-ims", id, on, side];
  const q = useQuery({ queryKey: key, queryFn: () => gst.ims(id, on, side), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false });
  const d = q.data;
  const [error, setError] = useState("");
  const [told, setTold] = useState<string[]>([]);
  const [busy, setBusy] = useState(0);
  const [open, setOpen] = useState<Open | null>(null);
  const [at, setAt] = useState<string | null>(null);
  const [sought, setSought] = useState<Sought>(NOTHING);
  const [kind, setKind] = useState("");
  const [state, setState] = useState("");
  const [stack, setStack] = useState<Stack | null>(null);
  const [help, setHelp] = useState(false);
  const [day, setDay] = useState(today());
  const line = useRef<Promise<boolean>>(Promise.resolve(true)); // one after the other: an older answer never overwrites a newer
  const keep = useRef<Set<string>>(new Set()); // what was answered under a filter stays in sight until the filter changes
  useLostKeys("Escape", "F12");
  useEffect(() => { keep.current = new Set(); setError(""); setTold([]); setAt(null); setSought(NOTHING); setKind(""); setState(""); setStack(null); }, [id, on, side]);
  /** Another filter: what was answered under the one before is measured by it like any other row. */
  const seek = (set: () => void) => { keep.current = new Set(); set(); };

  /** Credit notes that are accepted ask how much credit is given back: the window asks, and the answer is sent once more with it. */
  const run = useCallback((call: (reduce?: ImsReduce) => Promise<Ims>) => {
    const take = (now: Ims) => {
      qc.setQueryData(["gst-ims", id, on, side], now);
      qc.removeQueries({ queryKey: ["gst-screen"] });
      qc.removeQueries({ queryKey: ["gst-recon"] });
      setTold(now.told);
      setError("");
    };
    const then = line.current.then(async () => {
      setBusy((n) => n + 1);
      try { take(await call()); return true; } catch (e) {
        if (!(e instanceof ApiError) || e.code !== "ask_reduction") { setError(errorText(e)); return false; }
        const notes = e.body.rows as ImsNote[], heads = (qc.getQueryData<Ims>(["gst-ims", id, on, side])?.columns ?? []).filter((c) => ["igst", "cgst", "sgst", "cess"].includes(c.name));
        setError("");
        return await new Promise<boolean>((done) => setOpen({ kind: "reduce", notes, heads, done, send: async (reduce) => { const now = await call(reduce); take(now); return now; } }));
      } finally { setBusy((n) => n - 1); }
    });
    line.current = then;
    return then;
  }, [id, on, side]); // eslint-disable-line react-hooks/exhaustive-deps

  const test = STATES.find(([k]) => k === state)?.[2];
  const some = sought.text.trim() !== "" || sought.party !== "" || kind !== "" || state !== "";
  const seen = useMemo(() => {
    const all = d?.rows ?? [];
    return !some ? all : all.filter((r) => keep.current.has(r.key) || (!kind || r.kind === kind) && (!test || test(r)) && (!sought.party || [r.cells.supplier_gstin, r.cells.supplier_name].includes(sought.party)) && matches([...Object.values(r.cells), dmy(r.cells.doc_date)], sought.text));
  }, [d, some, sought, kind, test]);
  const block = useMemo<StagedBlock | null>(() => (d?.rows.length ? { key: `ims-${d.side}`, title: d.side === "IN" ? "Documents received" : "Documents issued", editable: !d.lock || d.side === "OUT", formulas: false, sides: true, side_label: d.side === "IN" ? "Portal" : "", fixed: d.fixed, columns: d.columns, rows: seen.map(asLine), total: {} } : null), [d, seen]);
  const onActive = useCallback((r: StagedLine | null) => setAt(r?.key ?? null), []);
  if (!d) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;

  const r = d.registration, n = d.counts, here = `on=${d.on}`, back = `/gst/${id}?${here}`, received = side === "IN", can = received && !d.lock;
  const change = (changes: CellChange[]) => {
    const cells = changes.filter((x) => "column" in x).map((x) => ({ row: x.key, column: x.column, value: x.value }));
    cells.forEach((c) => keep.current.add(c.row));
    return run((reduce) => (received ? gst.imsAnswer(id, on, cells.map((c) => ({ ...c, row: Number(c.row) })), reduce) : gst.imsIssued(id, on, cells)));
  };
  const row = seen.find((x) => x.key === at), agree = d.rows.filter((x) => !x.action && x.suggested?.action === "ACCEPT");
  const bring = () => run(() => gst.imsPending(id, on));
  const file = (what: "SAVE" | "RESET") => { setError(""); gst.imsFile(id, on, what).catch((e) => setError(errorText(e))); };
  const many = (action: ImsAnswer, rows: ImsRow[], books = false) => setOpen({ kind: "many", action, rows, books });
  return (
    <div className="gst-import recon ims">
      <header className="gst-head">
        <Link to="/gst" className="muted">GST</Link><span className="muted">/</span><Link to={back} className="who">{r.client_name}</Link><b>{r.gstin}</b>
        <span className="muted">/</span><h1>Invoice Management System</h1><span className="badge indigo">{d.period}</span>
        <span className="grow" /><span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Working…" : ""}</span>
        {d.used && <button className="btn sm" onClick={() => setOpen({ kind: "log" })}>What was changed</button>}
        {d.used && <Link className="btn sm" to={`/gst/${id}/reconcile?${here}`}>GSTR-2B vs Books</Link>}
        <Link className="btn sm" to={back}>Back to the return</Link>
      </header>
      {!d.used ? <div className="import-body"><div className="alert info">{d.why}</div></div> : <>
        <section className="recon-sources">
          <div><span className="muted small">Documents received</span><span className={n?.count ? "" : "late"}>{n?.count ? `${n.count}, ${n.open} without an answer` : "none yet"}</span>
            {!d.lock && <button className="btn sm" onClick={() => setOpen({ kind: "import" })}>{n?.count ? "Import again" : "Import"}</button>}</div>
          {d.draft_on && <div><span className="muted small">The portal makes GSTR-2B on</span><span>{dmy(d.draft_on)}</span></div>}
          {d.answer_until && <div><span className="muted small">GSTR-3B is due on</span><span>{dmy(d.answer_until)}</span></div>}
          <div><span className="badge warn" title="From the portal's help pages and advisories">CA to confirm</span></div>
        </section>
        {error && open?.kind !== "many" && <div className="alert err" role="alert">{error}</div>}
        {d.lock && received && <div className="alert info">{d.lock.reason}</div>}
        {d.out_of_date && <div className="alert warn" role="status" data-outdated>{d.out_of_date}</div>}
        {told.map((x) => <div key={x} className="alert info row" role="status"><span className="grow">{x}</span><button className="btn ghost sm" aria-label="Close this message" onClick={() => setTold((t) => t.filter((y) => y !== x))}>✕</button></div>)}
        {received && d.waiting > 0 && <div className="alert warn row" role="status" data-waiting><span className="grow">{d.waiting} document{s(d.waiting)} left pending in the period before: not here yet.</span><button className="btn sm primary" disabled={!!busy} onClick={bring}>Import pending rows from the period before</button></div>}
        <div className="tabs" role="tablist" aria-label="Which documents">{([["IN", "Received from suppliers"], ["OUT", "Issued to customers"]] as const).map(([k, l]) => <button key={k} role="tab" aria-selected={k === side} className={`tab${k === side ? " on" : ""}`} onClick={() => setSearch({ on: d.on, ...(k === "OUT" ? { side: k } : {}) }, { replace: true })}>{l}</button>)}</div>
        <div className="import-body rows-step">
          <div className="recon-says"><p>{d.says[0]}</p></div>
          {d.says.slice(1).map((x) => <div key={x} className="muted small">{x}</div>)}
          {!block ? <div className="recon-none muted">{received ? "Nothing here yet. Import the file of the portal: Services > Returns > IMS Dashboard > Offline > Download Json." : "No invoices or notes in GSTR-1, IFF or GSTR-1A of this period."}</div> : <>
            <GstToolbar steps={{ undo: stack?.undo ? "your last answer" : "", redo: stack?.redo ? "the answer that was undone" : "" }} busy={!!busy} onBack={(redo) => stack?.back(redo)} open={help} onHelp={() => setHelp(!help)} help={<Help keys={KEYS} notes={HOW} />}
                        excel={<button type="button" className="btn sm" data-tool="excel" title="These documents as an Excel file" onClick={() => { setError(""); gst.imsExcel(id, on, side).catch((e) => setError(errorText(e))); }}>Excel</button>} />
            <FilterBar sought={sought} onSeek={(x) => seek(() => setSought(x))} parties={partiesOf(d.rows, (x) => ({ gstin: x.cells.supplier_gstin, name: x.cells.supplier_name, doc: x.key }))} who={received ? "Suppliers" : "Customers"} shown={seen.length} all={d.rows.length}>
              <select className="select" name="kind" aria-label="Which documents" value={kind} onChange={(e) => seek(() => setKind(e.target.value))}><option value="">All documents</option>{KINDS.filter(([k]) => d.rows.some((x) => x.kind === k)).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
              <select className="select" name="state" aria-label="Which answers" value={state} onChange={(e) => seek(() => setState(e.target.value))}><option value="">Every answer</option>{STATES.filter(([k]) => received || k !== "REVIEW" && k !== "UNSENT").map(([k, l, f]) => <option key={k} value={k}>{l} ({d.rows.filter(f).length})</option>)}</select>
              {(kind || state) && !sought.text && !sought.party && <span className="muted small" role="status" data-shown>{seen.length} of {d.rows.length} rows shown</span>}
            </FilterBar>
            {seen.length ? <StagingGrid key={side} block={block} tab={side} onChange={change} onActive={onActive} onInsert={() => {}} onDone={() => {}} onStack={setStack} /> : <div className="recon-none muted">None of the {d.rows.length} rows is like that.</div>}
            <div className="line-details" role="status">
              {row?.suggested && !row.action && <div className="alert info"><b>{row.suggested.action === "ACCEPT" ? "Can be accepted:" : "Look at it:"}</b> {row.suggested.why}</div>}
              {row?.notes.map((x) => <div key={x} className="alert info">{x}</div>)}
              {row && !row.action && row.blocked.PENDING && !row.notes.includes(row.blocked.PENDING) && <div className="alert info">{row.blocked.PENDING}</div>}
            </div>
            <div className="help-keys">{received && <><span><i className="swatch sent" /> As on the portal</span><span><i className="swatch" /> To be put on the portal</span></>}<span><span className="kbd">A</span> <span className="kbd">R</span> <span className="kbd">P</span> <span className="kbd">N</span> Accept, Reject, Pending, No action</span></div>
          </>}
        </div>
        {can && block && <>
          <div className="commit-bar ims-many"><div className="grow"><b>{some ? `The ${seen.length} row${s(seen.length)} shown:` : `All ${seen.length} row${s(seen.length)}:`}</b></div>
            {DO.map(([k, l]) => <button key={k} className="btn" data-many={k} disabled={!!busy || !seen.length} onClick={() => many(k, seen)}>{l}</button>)}
            <button className="btn primary" name="agree" disabled={!!busy || !agree.length} title="Documents without an answer that the books have with the same figures" onClick={() => many("ACCEPT", agree, true)}>Accept what matches the books ({agree.length})</button></div>
          <div className="commit-bar ims-send"><div className="grow"><b>{n?.unsent ? `${n.unsent} answer${s(n.unsent)} not on the portal yet.` : "The portal has every answer."}</b>{" "}
              <span className="muted">{n?.unsent ? "Upload the file there: IMS Dashboard > Offline > Upload Json. This layout has not been tried on the portal yet." : ""}{d.by_hand > 0 && ` ${d.by_hand} of them cannot be in the file: answer ${d.by_hand === 1 ? "it" : "them"} on the portal.`}</span></div>
            <button className="btn" name="file" disabled={!!busy || !n?.unsent} onClick={() => file("SAVE")}>File for the portal</button>
            {d.reset > 0 && <button className="btn" name="reset" disabled={!!busy} title="Answers that are taken back go in a file of their own" onClick={() => file("RESET")}>File that takes {d.reset} answer{s(d.reset)} back</button>}
            <label className="row small" style={{ gap: 6 }}>On <input className="input" type="date" name="sent_on" aria-label="On the portal since" max={today()} value={day} onChange={(e) => setDay(e.target.value)} /></label>
            <button className="btn" name="sent" disabled={!!busy || !n?.unsent || !day} onClick={() => run(() => gst.imsSent(id, on, day))}>They are on the portal now</button></div>
        </>}
      </>}
      {open?.kind === "import" && d.fetch && <GstImportDialog reg={id} title={`Invoice Management System, ${d.period}`} offers={d.fetch.offers} notConnected={d.fetch.not_connected} first={{ origin: "PORTAL" }} onClose={() => setOpen(null)} onDone={(i) => nav(`/gst/imports/${i.id}`)} />}
      {open?.kind === "log" && <ChangeLog about="every answer, and what came with a file of the portal" name={["gst-ims-log", id, on, side]} load={() => gst.imsLog(id, on, side)} onClose={() => setOpen(null)} />}
      {open?.kind === "many" && <RemarkDialog title={open.books ? `Accept ${open.rows.length} document${s(open.rows.length)} that match${open.rows.length === 1 ? "es" : ""} the books` : `${DO.find(([k]) => k === open.action)![1]}: ${open.rows.length} document${s(open.rows.length)}`} names={open.rows.map((x) => `${x.cells.doc_no}, ${x.cells.supplier_name || x.cells.supplier_gstin || x.cells.doc_kind}`)}
        remark={open.action !== "NONE"} onClose={() => setOpen(null)} onSend={(remark) => { const { action, rows } = open; setOpen(null); rows.forEach((x) => keep.current.add(x.key)); run((reduce) => gst.imsMany(id, on, rows.map((x) => x.id as number), action, remark, reduce)); }} />}
      {open?.kind === "reduce" && <ReduceDialog notes={open.notes} heads={open.heads} onClose={() => { open.done(false); setOpen(null); }} onSend={async (reduce) => { await open.send(reduce); open.done(true); setOpen(null); }} />}
    </div>
  );
}
