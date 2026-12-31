// Rates, limits, interest, fees and due dates, each with its source. A firm changes or confirms a row by its own copy; the common row
// stays as it is.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { SidePanel } from "../components/GstForms";
import PageHead from "../components/PageHead";
import TdsNav from "../components/TdsNav";
import { dmy, errorText, inr } from "../format";
import { tds } from "../tdsApi";
import type { Due, LawRow, Param, RateBook, RateKind, Rule } from "../tdsApi";

type Any = Rule | Param | Due;
const TABS: [RateKind | "rights", string][] = [["rules", "Rates and limits"], ["params", "Interest, fee and other figures"], ["dues", "Due dates"], ["rights", "Rights"]];
const pct = (v: string | null) => (v === null ? "" : `${Number(v)}%`);
const limitOf = (r: Rule) => (r.limit_type === "NIL" ? "None" : r.single_limit ? `${inr(r.single_limit)} once, ${inr(r.limit)} in the year` : `${inr(r.limit)}${r.limit_included ? " or more" : ""}`);

const State = ({ r }: { r: LawRow }) => <span className={`badge ${r.ca_confirmed ? "ok" : "warn"}`} title={r.confirmed_at ? dmy(r.confirmed_at.slice(0, 10)) : undefined}>{r.state}</span>;

interface Field { key: string; label: string; kind?: "date" | "yes" | "choice" | "wide"; options?: { value: string; label: string }[] }
function fieldsOf(kind: RateKind, book: RateBook, adding: boolean): Field[] {
  const span: Field[] = [{ key: "valid_from", label: "Valid from", kind: "date" }, { key: "valid_to", label: "Valid until", kind: "date" }, { key: "source", label: "Source", kind: "wide" }];
  if (kind === "params") return [{ key: "value", label: "Figure" }, { key: "description", label: "What it is", kind: "wide" }, ...span];
  if (kind === "dues") return [...(adding ? [{ key: "what", label: "What is due", kind: "choice" as const, options: [{ value: "STATEMENT", label: "Statement" }, { value: "DEPOSIT", label: "Deposit of the tax" }, { value: "CERTIFICATE", label: "Certificate" }] }, { key: "purpose", label: "Form", kind: "choice" as const, options: [{ value: "", label: "Every form" }, ...book.forms] }, { key: "quarter", label: "Quarter (0: every)" }, { key: "month", label: "Month of deduction, 1 to 12 (0: every)" }, { key: "group", label: "For whom", kind: "choice" as const, options: [{ value: "", label: "Every deductor" }, { value: "GOVT", label: "Government deductors only" }] }] : []),
    { key: "months_later", label: "Months after the period" }, { key: "day", label: "Day of that month" }, { key: "days_later", label: "Or: days after the period" }, { key: "only_for", label: "Extension: last day of that one period", kind: "date" }, { key: "date", label: "Extension: new date", kind: "date" }, { key: "description", label: "In words", kind: "wide" }, ...span];
  return [...(adding ? [{ key: "section", label: "Section" }, { key: "table_ref", label: "Table and serial number" }, { key: "old_section", label: "Section of the 1961 Act" }, { key: "payee", label: "Payee", kind: "choice" as const, options: book.payees }, { key: "forms", label: "Reported in", kind: "choice" as const, options: book.forms }] : []),
    { key: "code", label: book.words.code }, { key: "short", label: "Short name" }, { key: "nature", label: "Nature of payment", kind: "wide" }, { key: "rate", label: "Rate %" }, { key: "limit_type", label: "How the limit works", kind: "choice", options: book.limit_types }, { key: "single_limit", label: "Limit for one payment" }, { key: "limit", label: "Limit" },
    { key: "limit_included", label: "Tax from the limit itself on, not only above it", kind: "yes" }, { key: "no_pan_rate", label: "Rate without a PAN, if it is not the general one" }, { key: "declaration_allowed", label: `Declaration ${book.words.declaration} is accepted`, kind: "yes" }, { key: "payer_condition", label: "Who has to deduct", kind: "wide" }, ...span];
}

function Edit({ kind, book, row, onClose, onDone }: { kind: RateKind; book: RateBook; row: Any | null; onClose: () => void; onDone: (text: string) => void }) {
  const [error, setError] = useState("");
  const list = fieldsOf(kind, book, !row), of = (k: string) => (row as unknown as Record<string, unknown> | null)?.[k];
  const start = (k: string) => { const v = of(k); return v === null || v === undefined ? "" : /^\d+\.\d+$/.test(String(v)) ? String(Number(v)) : String(v); };
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget), data: Record<string, unknown> = {};
    list.forEach((f) => { const v = f.kind === "yes" ? form.has(f.key) : String(form.get(f.key) ?? ""); if (!row || String(v) !== (f.kind === "yes" ? String(!!of(f.key)) : start(f.key))) data[f.key] = f.key === "forms" ? [v] : v; });
    if (form.get("from_day")) data.from_day = form.get("from_day");
    if (form.has("confirm")) data.confirm = true;
    try { await (row ? tds.changeRate(kind, row.id, data) : tds.addRate(kind, data)); onDone(row ? "Saved. Returns that are not filed take it when their tax is worked out again." : "Added."); } catch (x) { setError(errorText(x)); }
  };
  const title = !row ? (kind === "dues" ? "Add a due date or an extension" : "Add a rate") : kind === "rules" ? `${(row as Rule).code || (row as Rule).section}: ${(row as Rule).short}` : kind === "params" ? (row as Param).description : `${(row as Due).what_label}: ${(row as Due).description}`;
  return (
    <SidePanel title={title} onClose={onClose}>
      {row && <div className="row"><State r={row} /><span className="muted small">{row.own ? "Your firm's own row." : "The common row. Your change makes a copy for your firm."}</span><span className="grow" />{row.own && <button className="btn sm" onClick={async () => { if (!window.confirm("Delete your firm's own row? The common one counts again.")) return; try { await tds.giveBack(kind, row.id); onDone("The common row counts again."); } catch (x) { setError(errorText(x)); } }}>Back to the common row</button>}</div>}
      <form className="stack" onSubmit={save} style={{ gap: 14 }}>
        <div className="grid-3">{list.map((f) => f.kind === "yes" ? <label key={f.key} className="row tick-line"><input type="checkbox" name={f.key} defaultChecked={!!of(f.key)} />{f.label}</label>
          : <label key={f.key} className="field" style={f.kind === "wide" ? { gridColumn: "1 / -1" } : undefined}><span>{f.label}</span>{f.options ? <select className="select" name={f.key} defaultValue={start(f.key)}>{f.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select> : <input className="input" name={f.key} type={f.kind === "date" ? "date" : "text"} defaultValue={start(f.key)} />}</label>)}</div>
        {row && kind !== "dues" && <label className="field" style={{ maxWidth: 320 }}><span>If the change holds only from a later day: from</span><input className="input" type="date" name="from_day" /></label>}
        <label className="row tick-line"><input type="checkbox" name="confirm" />A Chartered Accountant has checked this row</label>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><button className="btn primary">Save</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </SidePanel>
  );
}

function Rights() {
  const q = useQuery({ queryKey: ["tds-rights"], queryFn: tds.rights });
  const qc = useQueryClient();
  const [error, setError] = useState("");
  const d = q.data;
  if (!d) return <div className="muted">{q.error ? errorText(q.error) : "Loading…"}</div>;
  return <div className="stack">
    <p className="muted" style={{ margin: 0 }}>What each role may do in TDS and TCS. {d.partner ? "" : "Only a partner can change it."}</p>
    {error && <div className="alert err" role="alert">{error}</div>}
    <div className="table-wrap"><table className="list"><thead><tr><th>Right</th>{d.roles.map((r) => <th key={r.value}>{r.label}</th>)}</tr></thead><tbody>
      {d.rights.map((r) => <tr key={r.value}><td>{r.label}</td>{d.roles.map((role) => <td key={role.value}><input type="checkbox" aria-label={`${role.label}: ${r.label}`} disabled={!d.partner} checked={d.given.some((g) => g.role === role.value && g.right === r.value)} onChange={async (e) => { setError(""); try { qc.setQueryData(["tds-rights"], await tds.setRight(role.value, r.value, e.target.checked)); } catch (x) { setError(errorText(x)); } }} /></td>)}</tr>)}</tbody></table></div>
  </div>;
}

export default function TdsRates() {
  const [at, setAt] = useSearchParams();
  const fy = at.get("fy") ?? undefined, tab = (at.get("tab") ?? "rules") as RateKind | "rights";
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["tds-rates", fy], queryFn: () => tds.rates(fy), staleTime: 0, placeholderData: (old) => old });
  const [text, setText] = useState("");
  const [open, setOpen] = useState<Any | "new" | null>(null);
  const [ticked, setTicked] = useState<number[]>([]);
  const [note, setNote] = useState("");
  const d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Loading…</div>;
  const put = (more: Record<string, string>) => { setTicked([]); setNote(""); setAt({ fy: d.fy, tab, ...more }); };
  const t = text.trim().toLowerCase();
  const rows = tab === "rights" ? [] : (d[tab] as Any[]).filter((r) => !t || Object.values(r).join(" ").toLowerCase().includes(t));
  const done = async (said: string) => { await qc.invalidateQueries({ queryKey: ["tds-rates"] }); setOpen(null); setTicked([]); setNote(said); };
  const waiting = rows.filter((r) => !r.ca_confirmed).map((r) => r.id);
  const tick = (r: Any) => d.can.RATES && <td><input type="checkbox" aria-label="Checked" disabled={r.ca_confirmed} checked={ticked.includes(r.id)} onClick={(e) => e.stopPropagation()} onChange={(e) => setTicked((x) => (e.target.checked ? [...x, r.id] : x.filter((n) => n !== r.id)))} /></td>;
  const line = (r: Any, cells: React.ReactNode) => <tr key={r.id} className={d.can.RATES ? "clickable" : ""} onClick={() => d.can.RATES && setOpen(r)}>{tick(r)}{cells}<td className="small muted">{r.source}</td><td className="nowrap small">{dmy(r.valid_from)}{r.valid_to ? ` to ${dmy(r.valid_to)}` : " on"}</td><td><State r={r} />{r.own && <span className="badge" title="Your firm's own row">Own</span>}</td></tr>;
  const head = (cells: string[]) => <thead><tr>{d.can.RATES && <th><input type="checkbox" aria-label="All that are not confirmed" checked={waiting.length > 0 && ticked.length === waiting.length} disabled={!waiting.length} onChange={(e) => setTicked(e.target.checked ? waiting : [])} /></th>}{[...cells, "Source", "Valid", "State"].map((c) => <th key={c}>{c}</th>)}</tr></thead>;
  return (
    <div className="stack">
      <PageHead title="Rates and dates of TDS and TCS" way={<Link to="/tds/firm">TDS and TCS</Link>} said={`${d.act}. The software takes every rate, limit and date from here.`}>
        <select className="select" aria-label="Year" value={d.fy} onChange={(e) => put({ fy: e.target.value })}>{d.years.map((y) => <option key={y.fy} value={y.fy}>{y.label}</option>)}</select>
      </PageHead>
      <TdsNav />
      {d.to_confirm > 0 && <div className="alert warn">CA to confirm: {d.to_confirm} of {d.count} rows of this year were not checked by a Chartered Accountant yet.</div>}
      {!d.rules.some((r) => r.rate !== null) && <div className="alert err">Rates for this year are not loaded. In its returns the rate is typed by hand.</div>}
      {note && <div className="alert info" role="status">{note}</div>}
      <div className="tabs" role="tablist">{TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={k === tab} className={`tab${k === tab ? " on" : ""}`} onClick={() => put({ tab: k })}>{label}</button>)}</div>
      {tab === "rights" ? <Rights /> : <>
        <div className="row filters-line"><input className="input search" aria-label="Search" placeholder="Search code, section or words" value={text} onChange={(e) => setText(e.target.value)} /><span className="grow" />
          {d.can.RATES && <button className="btn" disabled={!ticked.length} onClick={async () => { if (window.confirm(`Confirm ${ticked.length} rows as checked by a Chartered Accountant? Your name and the time are kept with them.`)) { const x = await tds.confirm(tab, ticked); done(`${x.confirmed} rows confirmed.`); } }}>Confirm {ticked.length || ""} as checked by a CA</button>}
          {d.can.RATES && tab !== "params" && <button className="btn" onClick={() => setOpen("new")}>{tab === "dues" ? "Add a date or an extension" : "Add a rate"}</button>}</div>
        <div className="table-wrap"><table className="list rate-table">
          {tab === "rules" ? <>{head([d.words.code, "Section", "Nature of payment", "Payee", "Rate", "Limit"])}<tbody>{(rows as Rule[]).map((r) => line(r, <><td className="lead nowrap">{r.code || <span className="badge warn">To be loaded</span>}</td><td className="small">{r.section}{r.table_ref && `, ${r.table_ref}`}{r.old_section && r.old_section !== r.section && <div className="muted">{r.old_section}</div>}</td><td>{r.short}{r.payer_condition && <div className="muted small">{r.payer_condition}</div>}</td><td className="small">{r.payee_label}</td><td className="num">{r.rate !== null ? pct(r.rate) : r.forms.join() === "SALARY" ? <span className="muted small">By the tax of the year</span> : <span className="badge warn">To be entered</span>}</td><td className="small">{limitOf(r)}{r.limit_type !== "NIL" && <div className="muted">{r.limit_type_label}</div>}</td></>))}</tbody></>
            : tab === "params" ? <>{head(["What", "Figure"])}<tbody>{(rows as Param[]).map((r) => line(r, <><td>{r.description}{r.option && <span className="badge">{r.option}</span>}</td><td className="nowrap"><b>{inr(r.value)}</b> {r.unit}</td></>))}</tbody></>
            : <>{head(["What", "Form", "When"])}<tbody>{(rows as Due[]).map((r) => line(r, <><td>{r.what_label}</td><td>{d.forms.find((f) => f.value === r.purpose)?.label.split(",")[0] ?? r.purpose_label}</td><td>{r.date ? `${dmy(r.date)}, for the period to ${dmy(r.only_for)}` : r.description}</td></>))}</tbody></>}
        </table></div>
        {!rows.length && <div className="muted">Nothing found.</div>}
      </>}
      {open && tab !== "rights" && <Edit key={open === "new" ? "new" : open.id} kind={tab} book={d} row={open === "new" ? null : open} onClose={() => setOpen(null)} onDone={done} />}
    </div>
  );
}
