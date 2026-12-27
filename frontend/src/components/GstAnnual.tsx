// The parts of the annual returns that are no grid and no form with fixed rows: what the next year's returns still say about
// this year, adjustments with their date, who signs and files, the yearly reconciliations, and the form as a whole.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmy, errorText, inr, today } from "../format";
import { gst } from "../gstApi";
import type { ChainStep, Column, Earlier, FoundLater, Party } from "../gstApi";

const HEADS: [("value" | "igst" | "cgst" | "sgst" | "cess"), string][] = [["value", "Taxable Value"], ["igst", "IGST"], ["cgst", "Central Tax"], ["sgst", "State Tax"], ["cess", "Cess"]];
const money = (v: string | null | undefined | boolean) => (v === null || v === undefined || typeof v === "boolean" ? "" : Number(v) ? inr(v) : "");

export default function GstAnnual({ ret, view, onClose }: { ret: number; view: string; onClose: () => void }) {
  if (view === "NEXT") return <NextYear ret={ret} onClose={onClose} />;
  if (view === "CERT") return <Certification ret={ret} onClose={onClose} />;
  return <Whole ret={ret} onClose={onClose} />;
}

function Drawer({ title, note, busy, onClose, children }: { title: string; note?: string; busy?: boolean; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer full-drawer annual" role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur?.(); if (!e.repeat) onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">{title} {note && <span className="muted small">{note}</span>}</h2><span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Saving…" : ""}</span><button className="btn ghost" autoFocus aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body stack" style={{ gap: 14 }}>{children}</div>
        <div className="drawer-foot"><span className="grow" /><button className="btn" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}

/** One call at a time, with what went wrong. */
function useCalls<T>(key: unknown[]) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (call: () => Promise<T | void>): Promise<boolean> => {
    if (busy) return false;
    setBusy(true); setError("");
    try { const now = await call(); if (now) qc.setQueryData(key, now); else await qc.refetchQueries({ queryKey: key }); return true; } catch (e) { setError(errorText(e)); return false; } finally { setBusy(false); }
  };
  return { busy, error, run };
}

// ---------------------------------------------------------------- what the next year's returns say about this one

function NextYear({ ret, onClose }: { ret: number; onClose: () => void }) {
  const key = ["gst-next-year", ret];
  const q = useQuery({ queryKey: key, queryFn: () => gst.nextYear(ret), gcTime: 0, staleTime: 0 });
  const { busy, error, run } = useCalls<Awaited<ReturnType<typeof gst.nextYear>>>(key);
  const d = q.data, shut = !!d?.lock || !!d?.frozen;
  const can = d?.rows.filter((r) => d.frozen || r.can) ?? [], out = d?.rows.filter((r) => !d.frozen && !r.can) ?? [];
  const open = can.filter((r) => !d?.frozen && !r.confirmed);
  const decide = (rows: FoundLater[], counts: boolean | null) => run(() => gst.decide(ret, rows.map((r) => r.source), counts));
  return (
    <Drawer title={d?.label ?? "Declared in the next year"} note={d?.period} busy={busy} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && <>
        <div className="alert info">The annual return is not the sum of twelve months. These transactions belong to {d.period}, but were declared in the returns of {d.window}. They go into tables 10 and 11, and their tax into table 14; never into items 4 to 7.</div>
        {d.frozen && <div className="muted small">As it was when the return was filed.</div>}
        {error && <div className="alert err" role="alert">{error}</div>}
        {!d.frozen && <div className="row">
          <span className="grow">{can.length === 0 ? "Nothing was found." : open.length ? <><b>{open.length}</b> of {can.length} still to be looked at. The return is filed only when every one is confirmed.</> : <span className="badge ok">All {can.length} confirmed</span>}</span>
          {open.length > 0 && <button className="btn primary" disabled={shut || busy} onClick={() => decide(open, null)}>Confirm all {open.length} as shown</button>}</div>}
        {can.length > 0 && <div className="grid-scroll"><table className="list found-list">
          <thead><tr><th>Document</th><th>Customer</th><th>Date</th><th>Declared in</th><th>Goes into</th>{HEADS.map(([h, said]) => <th key={h} className="num">{said}</th>)}<th>Counts</th><th /></tr></thead>
          <tbody>
            {can.map((r) => <tr key={r.source} data-found={r.source} className={!d.frozen && !r.counts ? "left-out" : ""}>
              <td><b>{r.name}</b><div className="muted small">{r.kind}</div></td><td>{r.party}</td><td className="nowrap">{dmy(r.date)}</td><td>{r.return}{r.filed_on && <div className="muted small">filed on {dmy(r.filed_on)}</div>}</td>
              <td>Table {r.ref}<div className="muted small">about {r.line}{r.paid ? "; tax paid" : ""}</div></td>{HEADS.map(([h]) => <td key={h} className="num">{money(r[h])}</td>)}
              <td>{d.frozen ? "Yes" : <select className="select" aria-label={`Counts: ${r.name}`} value={r.counts ? "yes" : "no"} disabled={shut || busy} onChange={(e) => decide([r], e.target.value === "yes")}><option value="yes">Yes</option><option value="no">No</option></select>}</td>
              <td>{!d.frozen && (r.confirmed ? <span className="badge ok">Confirmed</span> : <button className="btn sm" disabled={shut || busy} onClick={() => decide([r], null)}>{r.changed ? "Changed: confirm again" : "Confirm"}</button>)}</td>
            </tr>)}
          </tbody>
          {d.totals.length > 0 && <tfoot>{d.totals.map((t) => <tr key={t.table} data-total={t.table}><th scope="row" colSpan={5}>Table {t.ref}, {t.ref === "10" ? "tax declared" : "tax reduced"}</th>{HEADS.map(([h]) => <td key={h} className="num">{money(t[h]) || "0"}</td>)}<td colSpan={2} /></tr>)}</tfoot>}
        </table></div>}
        {can.length > 0 && <div className="muted small">A reason stands with each: {[...new Set(can.map((r) => r.why))].slice(0, 6).join(". ")}.</div>}
        <OtherRows title="Found, but it cannot go into tables 10 and 11" rows={out} />
        <OtherRows title={`Of the preceding financial year, so left out of items 4 to 7`} rows={d.earlier} note="They were declared in the returns of this year. They belong to tables 10 to 14 of the annual return of the year before." />
        <OtherRows title="Amendments whose original is not kept here" rows={d.unknown ?? []} />
        {d.returns.length > 0 && <div className="muted small">Looked in: {d.returns.map((r) => `${r.name}${r.filed_on ? "" : " (not filed)"}`).join(", ")}.{d.over === false && ` More can come until ${dmy(d.filed_until ?? null)}: look again after that day.`}</div>}
      </>}
    </Drawer>
  );
}

function OtherRows({ title, rows, note }: { title: string; rows: Earlier[]; note?: string }) {
  if (!rows.length) return null;
  return (
    <section className="stack" style={{ gap: 6 }}><h3 className="grid-title">{title}</h3>
      <table className="list"><tbody>{rows.map((r) => <tr key={r.source}><td><b>{r.name}</b></td><td>{r.party}</td><td className="nowrap">{dmy(r.date)}</td><td>{r.return}</td><td className="num">{money(r.value)}</td><td className="muted small">{r.why}</td></tr>)}</tbody></table>
      {note && <div className="muted small">{note}</div>}</section>
  );
}

// ---------------------------------------------------------------- adjustments: what is in no return, with its date

export function Adjustments({ ret, group, onClose, onChanged }: { ret: number; group: string; onClose: () => void; onChanged: () => void }) {
  const key = ["gst-adjustments", ret, group];
  const q = useQuery({ queryKey: key, queryFn: () => gst.adjustments(ret, group), gcTime: 0, staleTime: 0 });
  const { busy, error, run } = useCalls<Awaited<ReturnType<typeof gst.adjustments>>>(key);
  const d = q.data;
  const add = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget, f = new FormData(form);
    const data = Object.fromEntries([...f.entries()].map(([k, v]) => [k === "value" ? "taxable_value" : k, String(v).trim()]));
    if (await run(() => gst.addAdjustment(ret, group, data))) { form.reset(); onChanged(); (form.elements.namedItem("doc_no") as HTMLElement | null)?.focus(); }
  };
  return (
    <section className="card stack adjustments" aria-label="Adjustments" data-adjust={group} style={{ padding: "12px 14px", gap: 10 }}>
      <div className="row"><h3 className="grow">Adjustments required but not included above</h3><span className="muted small">{busy ? "Saving…" : ""}</span><button type="button" className="btn sm ghost" aria-label="Close the adjustments" onClick={onClose}>✕</button></div>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && <>
        <div className="muted small">{d.note} Each has a date, from {dmy(d.from)} to {dmy(d.to)}: that is how a transaction of another year is kept out.</div>
        {d.rows.length > 0 && <table className="list"><thead><tr><th>Row</th><th>Date</th><th>Document</th><th>Reason</th>{d.columns.map((c) => <th key={c.name} className="num">{c.label}</th>)}<th /></tr></thead>
          <tbody>{d.rows.map((r) => <tr key={r.id} data-adjustment={r.id}><td>{r.ref}</td><td className="nowrap">{dmy(r.doc_date)}</td><td>{r.doc_no}</td><td>{r.reason}</td>{d.columns.map((c) => <td key={c.name} className="num">{money(r[c.name as "value"])}</td>)}
            <td><button type="button" className="btn sm danger" disabled={!!d.lock || busy} onClick={async () => { if (await run(() => gst.dropAdjustment(ret, group, r.id))) onChanged(); }}>Delete</button></td></tr>)}</tbody></table>}
        {error && <div className="alert err" role="alert">{error}</div>}
        {!d.lock && <form className="stack" style={{ gap: 8 }} onSubmit={add}>
          <div className="grid-4">
            {d.choices.length > 1 ? <label className="field"><span>Row</span><select className="select" name="line">{d.choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></label> : <input type="hidden" name="line" value={d.choices[0].value} />}
            <label className="field"><span>Document No.</span><input className="input" name="doc_no" maxLength={30} /></label>
            <label className="field"><span>Date of the transaction</span><input className="input" type="date" name="doc_date" required /></label>
            <label className="field"><span>Reason</span><input className="input" name="reason" required maxLength={300} /></label>
          </div>
          <div className="grid-4">{d.columns.map((c) => <label key={c.name} className="field"><span>{c.label}</span><input className="input num" name={c.name} inputMode="decimal" /></label>)}</div>
          <div className="row"><button className="btn sm primary" disabled={busy}>Add</button><span className="muted small">A minus sign takes off.</span></div>
        </form>}
      </>}
    </section>
  );
}

// ---------------------------------------------------------------- GSTR-9C: who signs, who files, and the documents

function Certification({ ret, onClose }: { ret: number; onClose: () => void }) {
  const key = ["gst-certification", ret];
  const q = useQuery({ queryKey: key, queryFn: () => gst.certification(ret), gcTime: 0, staleTime: 0 });
  const { busy, error, run } = useCalls<Awaited<ReturnType<typeof gst.certification>>>(key);
  const d = q.data, shut = !!d?.lock;
  return (
    <Drawer title="Certification and documents" busy={busy} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && <>
        {d.lock && <div className="alert info">{d.lock.reason}</div>}
        <div className="alert info" data-certification>{d.certification} <span className="muted small">{d.law}</span></div>
        {error && <div className="alert err" role="alert">{error}</div>}
        {d.parties.map((p) => <PartyCard key={p.role} p={p} shut={shut} busy={busy} onPut={(name, value) => run(() => gst.putParty(ret, p.role, { [name]: value }))} onAttach={(f) => run(() => gst.attachCertificate(ret, p.role, f))} onDetach={() => run(() => gst.dropCertificate(ret, p.role))} />)}
        <section className="stack" style={{ gap: 8 }}><h3 className="grid-title">Documents</h3>
          {d.documents.map((x) => <div key={x.code} className="card stack" data-document={x.code} style={{ padding: "10px 12px", gap: 8 }}>
            <div className="row"><b className="grow">{x.label}</b>{!x.held.length && <span className="badge warn">Not attached</span>}<span className="muted small">PDF or JPEG, at most {x.files} files of {x.mb} MB each</span></div>
            {x.held.map((f) => <div key={f.id} className="row"><button className="go-line" onClick={() => gst.openSupporting(ret, f.id)}>{f.name}</button><span className="muted small grow">{(f.size / 1024 / 1024).toFixed(2)} MB</span><button className="btn sm danger" disabled={shut || busy} onClick={() => run(() => gst.dropSupporting(ret, f.id))}>Delete</button></div>)}
            {!shut && x.held.length < x.files && <input className="input file" type="file" aria-label={`Attach: ${x.label}`} accept=".pdf,.jpg,.jpeg,application/pdf,image/jpeg" disabled={busy} onChange={(e) => { const f = e.target.files?.[0], el = e.target; if (f) run(() => gst.addSupporting(ret, x.code, f)).finally(() => { el.value = ""; }); }} />}
          </div>)}
        </section>
      </>}
    </Drawer>
  );
}

function PartyCard({ p, shut, busy, onPut, onAttach, onDetach }: { p: Party; shut: boolean; busy: boolean; onPut: (name: string, value: string) => void; onAttach: (f: File) => Promise<boolean>; onDetach: () => void }) {
  const c = p.certificate;
  return (
    <section className="card stack" data-party={p.role} style={{ padding: "12px 14px", gap: 10 }}>
      <h3>{p.title}</h3>
      <div className="grid-4">{p.fields.map((f) => <label key={f.name} className="field"><span>{f.label}</span><input className="input" name={f.name} type={f.name === "date" ? "date" : "text"} maxLength={200} disabled={shut} key={f.value} defaultValue={f.value} style={/pan/.test(f.name) ? { textTransform: "uppercase" } : undefined}
        onBlur={(e) => { if (e.target.value.trim() !== f.value) onPut(f.name, e.target.value); }} /></label>)}</div>
      {c ? <div className="row certificate" data-certificate><b>{c.name}</b><span className="muted small">issued by {c.issuer}, valid {dmy(c.from)} to {dmy(c.to)}</span>
        {c.matches === true && <span className="badge ok">PAN in the DSC matches</span>}{c.matches === false && <span className="badge err">Another PAN in the DSC</span>}{!c.has_pan && <span className="badge warn">No PAN in it</span>}
        <span className="grow" /><button className="btn sm danger" disabled={shut || busy} onClick={onDetach}>Take it off</button></div>
        : !shut && <label className="field"><span>Certificate of the DSC{p.certificate_needed ? "" : " (optional)"}: the public part alone (.cer), exported without the private key</span><input className="input file" type="file" accept=".cer,.crt,.pem" disabled={busy} onChange={(e) => { const f = e.target.files?.[0], el = e.target; if (f) onAttach(f).finally(() => { el.value = ""; }); }} /></label>}
      {p.problems.map((x) => <div key={x} className="alert err" role="alert">{x}</div>)}
    </section>
  );
}

// ---------------------------------------------------------------- the year against GSTR-2A and GSTR-2B

export function Yearly({ reg, which, on, part: first, onClose }: { reg: number; which: string; on: string; /** B2B, B2B RC or the notes */ part: string; onClose: () => void }) {
  const [view, setView] = useState("");
  const [part, setPart] = useState(first);
  const q = useQuery({ queryKey: ["gst-yearly", reg, which, on, part, view], queryFn: () => gst.yearly(reg, which, on, part, view), gcTime: 0, staleTime: 0, placeholderData: (old) => old });
  const d = q.data;
  const cols = d?.columns ?? [];
  return (
    <Drawer title={d?.label ?? "Annual reconciliation"} note={d ? `FY ${d.fy}` : ""} onClose={onClose}>
      {q.isLoading && <div className="muted">Loading…</div>}
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && <>
        {d.missing.length > 0 && <div className="alert warn">{d.missing.join(" ")} Fetch it from the return screen first, or what is missing shows as a difference.</div>}
        <table className="list yearly-sum"><thead><tr><th />{cols.map((c) => <th key={c.name} className="num">{c.label}</th>)}</tr></thead>
          <tbody>{d.summary.map((s) => <tr key={s.label} className={s.strong ? "strong" : ""}><th scope="row">{s.label}</th>{cols.map((c) => <td key={c.name} className="num">{s[c.name] === null ? "" : money(s[c.name]) || "0"}</td>)}</tr>)}</tbody></table>
        <div className="row"><span className="muted small">Documents</span><div className="seg" role="group" aria-label="Documents">{[...d.parts, { key: "", label: "All together", count: d.parts.reduce((n, p) => n + p.count, 0) }].map((p) => <button key={p.key} type="button" data-part={p.key || "ALL"} className={p.key === d.part ? "on" : ""} aria-pressed={p.key === d.part} onClick={() => { setPart(p.key); setView(""); }}>{p.label} <span className="small">{p.count}</span></button>)}</div></div>
        <div className="tabs" role="tablist">{d.views.map((v) => <button key={v.key} role="tab" className={`tab${v.key === d.view ? " on" : ""}`} aria-selected={v.key === d.view} onClick={() => setView(v.key)}>{v.label} <span className="muted small">{v.count}</span></button>)}</div>
        <div className="muted small">{d.remedy}</div>
        <div className="grid-scroll"><table className="list yearly-rows">
          <thead><tr><th>From</th><th>Supplier</th><th>GSTIN</th><th>Document</th><th>Date</th><th>In</th>{d.with_rate && <th className="num">Tax Rate (%)</th>}{cols.map((c) => <th key={c.name} className="num">{c.label}</th>)}<th>Credit taken in</th></tr></thead>
          <tbody>{d.rows.flatMap((r) => r.sides.map((s, i) => <tr key={`${r.id}${s.origin}`} className={`${s.origin === "TWOB" ? "from-portal" : ""}${i === r.sides.length - 1 ? " pair-end" : ""}`}>
            <td className="nowrap">{s.of}</td><td>{s.supplier}{i === r.sides.length - 1 && r.notes.map((n) => <div key={n} className="muted small">{n}</div>)}</td><td>{s.gstin}</td><td className={r.differs.includes("doc_no") ? "differs" : ""}>{s.doc_no}<div className="muted small">{s.kind}</div></td><td className={`nowrap${r.differs.includes("doc_date") ? " differs" : ""}`}>{dmy(s.doc_date)}</td><td className="nowrap">{s.period}</td>
            {d.with_rate && <td className="num">{s.rates}</td>}{cols.map((c) => <td key={c.name} className={`num${r.differs.includes(c.name) ? " differs" : ""}`}>{money(s[c.name as "igst"])}</td>)}<td>{i === 0 ? r.claimed_in.join(", ") || <span className="muted">not taken</span> : ""}</td></tr>))}
            {!d.rows.length && <tr><td colSpan={7 + cols.length + (d.with_rate ? 1 : 0)} className="muted">{d.none ? `No document of ${d.name} is kept for this year.` : "None."}</td></tr>}</tbody>
        </table></div>
        {d.more > 0 && <div className="muted small">{d.more} more are not shown.</div>}
        <div className="muted small">{d.said} Differences of tax up to Rs {d.tolerance} are ignored ({d.tolerance_scope}).</div>
      </>}
    </Drawer>
  );
}

// ---------------------------------------------------------------- the form table by table

function Whole({ ret, onClose }: { ret: number; onClose: () => void }) {
  const q = useQuery({ queryKey: ["gst-whole", ret], queryFn: () => gst.whole(ret), gcTime: 0, staleTime: 0 });
  const d = q.data;
  return (
    <Drawer title={d?.label ?? "The whole form"} note={d?.period} onClose={onClose}>
      {q.isLoading && <div className="muted">Loading…</div>}
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d?.tables.map((t) => <section key={t.title} data-table={t.title}><h3 className="grid-title">{t.title}</h3><FigureTable columns={t.columns} rows={t.rows} /></section>)}
      {d && d.reasons.length > 0 && <section><h3 className="grid-title">Reasons</h3><table className="list"><tbody>{d.reasons.map((r) => <tr key={r.ref}><td className="muted">{r.ref}</td><td>{r.label}</td><td>{r.text || <span className="badge warn">missing</span>}</td></tr>)}</tbody></table></section>}
    </Drawer>
  );
}

const FigureTable = ({ columns, rows }: { columns: Column[]; rows: { ref: string; label: string; cells: Record<string, string> }[] }) => (
  <table className="fixed-form"><thead><tr><th className="ref">No.</th><th>Particulars</th>{columns.map((c) => <th key={c.name} className="num amt">{c.label}</th>)}</tr></thead>
    <tbody>{rows.map((r, i) => <tr key={`${r.ref}${i}`} data-ref={r.ref}><td className="ref">{r.ref}</td><th scope="row">{r.label}</th>{columns.map((c) => <td key={c.name} className={`num${r.cells[c.name] === undefined ? " none" : ""}`}>{r.cells[c.name] === undefined ? "" : inr(r.cells[c.name])}</td>)}</tr>)}</tbody></table>
);

// ---------------------------------------------------------------- what follows on what

export const STEP_SAID: Record<ChainStep["state"], [string, string]> = { DONE: ["Done", "ok"], OPEN: ["To do", "indigo"], BLOCKED: ["Waiting", "warn"], NOT_NEEDED: ["Not needed", ""], UNKNOWN: ["Not decided", "warn"] };

/** After filing: GSTR-9C and DRC-03, each with what holds it up or the button that begins it. */
export function NextForms({ steps, onGo }: { steps: ChainStep[]; onGo: (s: ChainStep) => void }) {
  return (
    <div className="stack next-forms" style={{ gap: 6 }}>
      {steps.map((s) => <div key={s.code} className="row" data-next={s.code}><span className={`badge ${STEP_SAID[s.state][1]}`}>{s.name}: {STEP_SAID[s.state][0].toLowerCase()}</span><span className="grow small">{s.why}{s.due_date && s.state !== "DONE" && ` ${s.due_date < today() ? "Was due" : "Due"} on ${dmy(s.due_date)}.`}</span>
        {s.action && s.state !== "BLOCKED" && <button className="btn sm primary" onClick={() => onGo(s)}>{s.action}</button>}</div>)}
    </div>
  );
}
