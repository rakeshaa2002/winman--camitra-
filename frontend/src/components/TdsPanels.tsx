// What opens beside a table: one payee with certificates and declarations, and one challan with its codes and its use.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { dmy, errorText, inr, parseTyped } from "../format";
import type { ListEntry, Values } from "../gstApi";
import { tds, told } from "../tdsApi";
import type { Header } from "../tdsApi";
import { SidePanel } from "./GstForms";
import { Masked } from "./TdsBits";
import { MarkPan } from "./TdsCheckPanels";

const text = (form: HTMLFormElement): Values => Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v)]));

export function PayeePanel({ head, id, onClose, onChanged }: { head: Header; id: number; codes?: ListEntry[]; onClose: () => void; onChanged: () => Promise<unknown> }) {
  const q = useQuery({ queryKey: ["tds-payee", id], queryFn: () => tds.payee(id), staleTime: 0, gcTime: 0 });
  const sections = useQuery({ queryKey: ["tds-table", head.id, "challans"], queryFn: () => tds.table(head.id, "challans") }).data?.lists.codes ?? [];
  const [error, setError] = useState("");
  const [adding, setAdding] = useState<"" | "certificate" | "declaration">("");
  const [kept, setKept] = useState(0);
  const p = q.data, can = head.can.PREPARE;
  const run = async (work: () => Promise<unknown>) => { setError(""); try { await work(); await q.refetch(); await onChanged(); return true; } catch (x) { setError(errorText(x)); return false; } };
  const add = async (e: React.FormEvent<HTMLFormElement>) => { e.preventDefault(); const data = text(e.currentTarget); if (await run(() => tds.addCertificate(head.id, id, { what: adding, ...data }))) setAdding(""); };
  const label = (code: string) => sections.find((s) => s.value === code)?.label ?? code;
  return (
    <SidePanel title={p?.name ?? "…"} note={p?.kind_label} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {p && <>
        <div className="grid-3">
          <div className="field-shown"><span>PAN</span><b>{p.pan ? <Masked number={p.pan} what="payee" id={p.id} can={head.can.PAN} /> : p.pan_state_label}</b></div>
          <div className="field-shown"><span>PAN check</span><b>{p.check_label}</b></div>
          <div className="field-shown"><span>Name in the records</span><b>{p.check_name || "-"}</b></div>
        </div>
        {can && p.has_pan && !head.locked && <MarkPan key={`${p.id}${p.check_name}`} payee={p} onDone={async (n) => { setKept(n); await q.refetch(); await onChanged(); }} />}
        {kept > 0 && <div className="alert warn" role="status">{kept} {told(head, `deduction${kept === 1 ? " keeps" : "s keep"} the tax that was deducted`)}. Without a valid PAN more is due; the check shows the difference.</div>}
        <form className="grid-3" key={`${p.email}${p.phone}${p.address}`} onSubmit={(e) => { e.preventDefault(); const data = text(e.currentTarget); run(() => tds.changePayee(id, data)); }}>
          <label className="field"><span>Email</span><input className="input" name="email" type="email" defaultValue={p.email} disabled={!can} /></label>
          <label className="field"><span>Phone</span><input className="input" name="phone" defaultValue={p.phone} disabled={!can} /></label>
          <label className="field"><span>Address</span><input className="input" name="address" defaultValue={p.address} disabled={!can} /></label>
          {can && <div><button className="btn sm">Save contact</button></div>}
        </form>
        <section className="stack">
          <div className="row"><h3 className="grow">Certificates for a lower rate ({head.words.lower})</h3>{can && <button className="btn sm" onClick={() => setAdding(adding === "certificate" ? "" : "certificate")}>Add a certificate</button>}</div>
          {p.more.certificates.length > 0 && <table className="list"><thead><tr><th>Number</th><th>{head.words.code}</th><th className="num">Rate</th><th className="num">Limit</th><th className="num">Used</th><th>Valid</th><th /></tr></thead><tbody>
            {p.more.certificates.map((c) => <tr key={c.id}><td>{c.number}</td><td>{label(c.code)}</td><td className="num">{c.rate}%</td><td className="num">{inr(c.limit)}</td><td className="num">{inr(c.used) || "0"}</td><td className="nowrap">{dmy(c.valid_from)} to {dmy(c.valid_to)}</td><td>{can && <button className="del" aria-label="Delete this certificate" onClick={() => window.confirm("Delete this certificate? The tax is worked out again without it.") && run(() => tds.removeCertificate("certificate", c.id))}>✕</button>}</td></tr>)}</tbody></table>}
          {adding === "certificate" && <form className="card grid-3" onSubmit={add}>
            <label className="field"><span>Certificate number</span><input className="input" name="number" required maxLength={15} autoFocus /></label>
            <label className="field"><span>{head.words.code}</span><select className="select" name="code" required><option value="" />{sections.map((s) => <option key={s.value} value={s.value}>{s.label}, {s.note}</option>)}</select></label>
            <label className="field"><span>Rate %</span><input className="input num" name="rate" required inputMode="decimal" /></label>
            <label className="field"><span>Limit</span><input className="input num" name="limit" required inputMode="decimal" /></label>
            <label className="field"><span>Used before, elsewhere</span><input className="input num" name="used_before" inputMode="decimal" /></label><span />
            <label className="field"><span>Valid from</span><input className="input" type="date" name="valid_from" required /></label>
            <label className="field"><span>Valid until</span><input className="input" type="date" name="valid_to" required /></label>
            <div className="row" style={{ alignSelf: "end" }}><button className="btn primary">Save</button><button type="button" className="btn" onClick={() => setAdding("")}>Cancel</button></div>
          </form>}
          {!p.more.certificates.length && !adding && <span className="muted small">None.</span>}
        </section>
        <section className="stack">
          <div className="row"><h3 className="grow">Declarations that no tax is due (Form {head.words.declaration})</h3>{can && <button className="btn sm" onClick={() => setAdding(adding === "declaration" ? "" : "declaration")}>Add a declaration</button>}</div>
          {p.more.declarations.length > 0 && <table className="list"><thead><tr><th>Form</th><th>Year</th><th>UIN</th><th className="num">Amount</th><th>Date</th><th /></tr></thead><tbody>
            {p.more.declarations.map((x) => <tr key={x.id}><td>{x.form}</td><td>{x.fy}</td><td>{x.uin}</td><td className="num">{inr(x.amount)}</td><td>{dmy(x.date)}</td><td>{can && <button className="del" aria-label="Delete this declaration" onClick={() => window.confirm("Delete this declaration? The tax is worked out again without it.") && run(() => tds.removeCertificate("declaration", x.id))}>✕</button>}</td></tr>)}</tbody></table>}
          {adding === "declaration" && <form className="card grid-3" onSubmit={add}>
            <label className="field"><span>Form</span><select className="select" name="form" required>{head.words.declaration.split("/").map((f) => <option key={f} value={f.trim()}>{f.trim()}</option>)}</select></label>
            <label className="field"><span>UIN</span><input className="input" name="uin" required maxLength={26} autoFocus /></label>
            <label className="field"><span>Amount declared</span><input className="input num" name="amount" inputMode="decimal" /></label>
            <label className="field"><span>Date received</span><input className="input" type="date" name="date" required /></label><span />
            <div className="row" style={{ alignSelf: "end" }}><button className="btn primary">Save</button><button type="button" className="btn" onClick={() => setAdding("")}>Cancel</button></div>
          </form>}
          {!p.more.declarations.length && adding !== "declaration" && <span className="muted small">None.</span>}
        </section>
        <section className="stack"><h3>In these returns</h3>{p.more.in.length ? <ul className="plain-list">{p.more.in.map((x) => <li key={x}>{x} {x.endsWith(": 1") ? "row" : "rows"}</li>)}</ul> : <span className="muted small">None yet.</span>}</section>
        {can && p.more.others.length > 0 && <form className="row" onSubmit={(e) => { e.preventDefault(); const other = Number(text(e.currentTarget).other); const x = p.more.others.find((o) => o.value === other); if (x && window.confirm(`Join ${x.label} into ${p.name}? All rows of ${x.label} go over, and that record is gone.`)) run(() => tds.join(id, other)); }}>
          <label className="field grow"><span>The same person is there twice? Pick the other record</span><select className="select" name="other" required><option value="" />{p.more.others.map((o) => <option key={o.value} value={o.value}>{o.label}, {o.note}</option>)}</select></label><button className="btn" style={{ alignSelf: "end" }}>Join</button></form>}
      </>}
    </SidePanel>
  );
}

export function ChallanPanel({ head, id, codes, split, can, onClose, onChanged }: { head: Header; id: number; codes: ListEntry[]; split: boolean; can: boolean; onClose: () => void; onChanged: () => Promise<unknown> }) {
  const q = useQuery({ queryKey: ["tds-challan", id], queryFn: () => tds.challanUse(id), staleTime: 0, gcTime: 0 });
  const [draft, setDraft] = useState<{ code: string; tax: string }[] | null>(null);
  const [error, setError] = useState("");
  const d = q.data;
  const rows = draft ?? d?.codes.map((c) => ({ code: c.code, tax: c.tax.replace(/\.00$/, "") })) ?? [];
  const sum = rows.reduce((n, r) => n + Number(parseTyped(r.tax) ?? 0), 0), left = Number(d?.tax ?? 0) - sum;
  const set = (i: number, more: Partial<{ code: string; tax: string }>) => setDraft(rows.map((r, j) => (j === i ? { ...r, ...more } : r)));
  const save = async () => {
    setError("");
    try { await tds.changeChallan(head.id, id, { codes: rows.filter((r) => r.code || r.tax).map((r) => ({ code: r.code, tax: parseTyped(r.tax) ?? "" })) }); setDraft(null); await q.refetch(); await onChanged(); } catch (x) { setError(errorText(x)); }
  };
  return (
    <SidePanel title={split ? "Codes of the challan" : "Where this challan is used"} note={d ? `${dmy(d.date)}${d.bsr ? `, BSR ${d.bsr}` : ""}${d.serial_no ? `, no. ${d.serial_no}` : ""}` : ""} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {d && split && <>
        <p className="muted" style={{ margin: 0 }}>One challan can have up to {d.most} payment codes, each once. Together they are the tax of the challan: {inr(d.tax)}.</p>
        {error && <div className="alert err" role="alert">{error}</div>}
        <table className="list"><thead><tr><th>{head.words.code}</th><th className="num">Tax</th><th /></tr></thead><tbody>
          {rows.map((r, i) => <tr key={i}><td><select className="select" aria-label={`Code ${i + 1}`} value={r.code} disabled={!can} onChange={(e) => set(i, { code: e.target.value })}><option value="" />{codes.map((c) => <option key={c.value} value={c.value} disabled={rows.some((x, j) => j !== i && x.code === c.value)}>{c.label}, {c.note}</option>)}</select></td>
            <td className="num"><input className="input num" aria-label={`Tax ${i + 1}`} inputMode="decimal" value={r.tax} disabled={!can} onChange={(e) => set(i, { tax: e.target.value })} /></td><td>{can && <button className="del" aria-label={`Remove code ${i + 1}`} onClick={() => setDraft(rows.filter((_, j) => j !== i))}>✕</button>}</td></tr>)}
          {!rows.length && <tr><td colSpan={3} className="muted">No code yet.</td></tr>}
        </tbody></table>
        {can && <div className="row"><button className="btn" disabled={rows.length >= d.most} onClick={() => setDraft([...rows, { code: "", tax: left > 0 ? String(left) : "" }])}>Add a code</button><span className={`grow ${left ? "minus" : "muted"}`}>{left ? `${inr(String(Math.abs(left)))} ${left > 0 ? "still to be split" : "too much"}` : "It adds up"}</span><button className="btn primary" disabled={!draft || !!left} onClick={save}>Save codes</button></div>}
      </>}
      {d && <section className="stack">
        {split && <h3>Where it is used</h3>}
        <table className="list" data-use><thead><tr><th>Form</th><th>Year</th><th>Quarter</th><th className="num">Rows</th><th className="num">Used</th></tr></thead>
          <tbody>{d.lines.map((x) => <tr key={`${x.form}${x.fy}${x.quarter}`}><td>{x.form}</td><td>{x.fy}</td><td>{x.quarter}</td><td className="num">{x.rows}</td><td className="num">{inr(x.used) || "0"}</td></tr>)}{!d.lines.length && <tr><td colSpan={5} className="muted">Not used yet.</td></tr>}</tbody>
          <tfoot><tr><td colSpan={4}>Deposited, without interest and fee</td><td className="num">{inr(d.deposited) || "0"}</td></tr><tr><td colSpan={4}>Used</td><td className="num">{inr(d.used) || "0"}</td></tr><tr><td colSpan={4}><b>Balance</b></td><td className="num"><b>{inr(d.balance) || "0"}</b></td></tr></tfoot></table>
      </section>}
    </SidePanel>
  );
}
