// What a file may need before its rows can be looked through: whose it is, what its columns are, its password. And what is said afterwards.
import { useState } from "react";
import { Link } from "react-router-dom";
import { figure } from "../format";
import { NOT_USED } from "../tdsImportApi";
import type { Mapping, Offers, TdsImport } from "../tdsImportApi";
import { count } from "./TdsImportBits";

type Step = (what: "review" | "save" | "undo" | "columns" | "range" | "password" | "place", data?: object) => Promise<boolean>;

/** A file of a TAN that is not the open one, or not in the software yet. */
export function Place({ imp, busy, step }: { imp: TdsImport; busy: boolean; step: Step }) {
  const o: Offers = imp.offers;
  return (
    <section className="card stack" data-place><div className={`alert ${imp.status === "refused" ? "err" : "warn"}`} role="alert">{imp.error}</div>
      {o.move && <div className="row wrap"><span>This TAN belongs to <b>{o.move.client_name}</b>.</span><button className="btn primary" disabled={busy} onClick={() => step("place", { move: true })}>Bring it in there</button></div>}
      {o.client && <div className="row wrap"><span>The client is here: <b>{o.client.name}</b> has the same PAN.</span><button className="btn primary" disabled={busy} onClick={() => step("place", { client: o.client!.id })}>Add this TAN to {o.client.name}</button></div>}
      {o.new && <NewClient given={o.new} busy={busy} onSave={(d) => step("place", { new: d })} />}
      {!o.move && !o.client && !o.new && <p className="muted" style={{ margin: 0 }}>Open the return of this TAN and bring the file in there.</p>}
    </section>
  );
}

function NewClient({ given, busy, onSave }: { given: NonNullable<Offers["new"]>; busy: boolean; onSave: (d: Record<string, string>) => void }) {
  const fits = given.statuses.filter((s) => s.fits), list = fits.length ? fits : given.statuses;
  const [status, setStatus] = useState(list.length === 1 ? list[0].value : "");
  const born = given.statuses.find((s) => s.value === status)?.born;
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); onSave(Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)]))); }}>
      <h3>Add a new client with this TAN</h3>
      <div className="grid-2">
        <label className="field"><span>Name</span><input className="input" name="name" required defaultValue={given.name} /></label>
        <label className="field"><span>PAN</span>{given.pan ? <b className="as-text">{given.pan}, from the file</b> : <input className="input" name="pan" required maxLength={10} style={{ textTransform: "uppercase" }} />}</label>
        <label className="field"><span>Status</span><select className="select" name="status" required value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Choose…</option>{list.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></label>
        <label className="field"><span>{born ? "Date of birth" : "Date of formation"}</span><input className="input" name="date" type="date" required /></label>
      </div>
      <div className="row"><span className="grow" /><button className="btn primary" disabled={busy}>Add the client and go on</button></div>
    </form>
  );
}

/** What each column of the client's own sheet is. Said once, and kept for the client. */
export function Columns({ m, busy, step }: { m: Mapping; busy: boolean; step: Step }) {
  const [to, setTo] = useState<Record<string, string>>(() => Object.fromEntries(m.entries.map((e) => [e.column, e.to])));
  const [head, setHead] = useState(String(m.head));
  const open = m.entries.filter((e) => !to[e.column]);
  const missing = m.targets.filter((t) => t.needed && !Object.values(to).includes(t.value));
  const taken = (v: string, column: string) => v !== NOT_USED && Object.entries(to).some(([c, x]) => x === v && c !== column);
  return (
    <section className="card stack" data-columns>
      <h3>What is each column?</h3>
      <p className="muted small">{m.version ? `As you said the last time (version ${m.version}). What you change is kept for this client.` : "You say it once. It is kept for this client, and offered the next time."}</p>
      <div className="row wrap">{m.sheets.length > 1 && <label className="row small">Sheet<select className="select" value={m.sheet} disabled={busy} onChange={(e) => step("columns", { sheet: e.target.value })}>{m.sheets.map((s) => <option key={s}>{s}</option>)}</select></label>}
        <form className="row small" onSubmit={(e) => { e.preventDefault(); step("columns", { head }); }}><label className="row">Headings are in row<input className="input" style={{ width: 64 }} inputMode="numeric" value={head} onChange={(e) => setHead(e.target.value.replace(/\D/g, ""))} /></label>{head !== String(m.head) && <button className="btn sm" disabled={busy || !head}>Look there</button>}</form>
        <span className="muted small">{count(m.rows, "row")} below it</span></div>
      <table className="list map-table"><thead><tr><th>Column in your file</th><th>For example</th><th>What it is</th></tr></thead>
        <tbody>{m.entries.map((e) => <tr key={e.column} className={to[e.column] ? "" : "undecided"} data-column={e.column}><td><b>{e.column}</b></td><td className="muted">{e.sample.filter(Boolean).slice(0, 3).join(", ")}</td>
          <td><select className="select" aria-label={`What ${e.column} is`} value={to[e.column]} disabled={busy} onChange={(x) => setTo((t) => ({ ...t, [e.column]: x.target.value }))}><option value="">Choose…</option><option value={NOT_USED}>Not used</option>{m.targets.map((t) => <option key={t.value} value={t.value} disabled={taken(t.value, e.column)}>{t.label}{t.needed ? " *" : ""}</option>)}</select>
            {e.how === "suggested" && to[e.column] === e.to && <span className="badge warn" style={{ marginLeft: 8 }}>Suggested</span>}</td></tr>)}</tbody></table>
      <div className="row wrap foot-bar"><span className="grow muted">{missing.length > 0 ? <span className="late">No column is {missing.map((t) => t.label).join(" or ")} yet.</span> : open.length > 0 ? `${count(open.length, "column")} to decide.` : "Every column is decided."}</span>
        {open.length > 0 && <button className="btn" disabled={busy} onClick={() => setTo((t) => ({ ...t, ...Object.fromEntries(open.map((e) => [e.column, NOT_USED])) }))}>The others are not used</button>}
        <button className="btn primary" disabled={busy || open.length > 0 || missing.length > 0} onClick={() => step("columns", { entries: m.entries.map((e) => ({ column: e.column, to: to[e.column] })) })}>{busy ? "Reading…" : "Go on to the rows"}</button></div>
    </section>
  );
}

export function Password({ imp, busy, step }: { imp: TdsImport; busy: boolean; step: Step }) {
  const [text, setText] = useState("");
  return (
    <form className="card stack" onSubmit={(e) => { e.preventDefault(); step("password", { password: text }).then((ok) => ok && setText("")); }}>
      <h3>This file has a password</h3>{imp.error && <div className="muted">{imp.error}</div>}
      <div className="row wrap"><input className="input" type="password" autoFocus required aria-label="Password of the file" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} /><button className="btn primary" disabled={busy}>Open it</button><span className="muted small">It is used once and not kept.</span></div>
    </form>
  );
}

const NAMES: Record<string, [string, string?]> = { deductions: ["deduction"], challans: ["challan"], salaries: ["salary", "salaries"] };
export const listed = (removes: Record<string, number>) => Object.entries(removes).filter(([, n]) => n > 0).map(([k, n]) => count(n, ...(NAMES[k] ?? [k]) as [string, string?]));

/** Replacing deletes. What exactly is said here, and Cancel is what Enter presses. */
export function Sure({ removes, where, busy, onYes, onNo }: { removes: Record<string, number>; where: string; busy: boolean; onYes: () => void; onNo: () => void }) {
  return (
    <div className="overlay" onMouseDown={onNo}>
      <div className="modal small-modal stack" style={{ gap: 12 }} role="alertdialog" aria-label="What will be deleted" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onNo(); } }}>
        <h2>This deletes {listed(removes).join(" and ")}</h2>
        <p style={{ margin: 0 }}>They are in {where} and not in the file. You can take the import back afterwards, as long as nothing else is brought in after it.</p>
        <div className="row"><span className="grow" /><button className="btn" autoFocus onClick={onNo}>Cancel</button><button className="btn danger" disabled={busy} onClick={onYes}>{busy ? "Working…" : "Delete them and save the file"}</button></div>
      </div>
    </div>
  );
}

/** What of a file did not go in, each with what to do about it. */
export function NotIn({ imp, title }: { imp: TdsImport; title: string }) {
  if (!imp.exceptions.length) return null;
  return (
    <section className="stack" data-not-in><h3>{title}</h3>
      <div className="table-wrap"><table className="list"><thead><tr><th>What</th><th className="num">Amount</th><th>Why, and what to do</th></tr></thead>
        <tbody>{imp.exceptions.map((x, i) => <tr key={i}><td>{x.field}</td><td className="num">{figure(x.figure, "")}</td><td>{x.todo}</td></tr>)}</tbody></table></div>
    </section>
  );
}

export function Done({ imp, busy, may, step }: { imp: TdsImport; busy: boolean; may: boolean; step: Step }) {
  const o = imp.outcome, undone = imp.status === "undone";
  const of = (k: "C" | "D" | "S", one: string, more?: string) => { const c = o.counts?.[k]; return c && [c.add && `${count(c.add, one, more)} added`, c.change && `${count(c.change, one, more)} changed`, c.same && `${c.same.toLocaleString("en-IN")} the same`].filter(Boolean).join(", "); };
  const lines = [of("C", "challan"), of("D", "deduction"), of("S", "salary", "salaries"), o.new_payees ? `${count(o.new_payees, "new person", "new people")} added` : "", o.removes && listed(o.removes).length ? `${listed(o.removes).join(" and ")} deleted` : "", o.later ? `The tax of ${count(o.later, "other row")} was worked out anew, because a limit counts the whole year` : ""].filter(Boolean);
  return (
    <section className="card stack" data-done>
      <div className={`alert ${undone ? "info" : "ok"}`} role="status">{undone ? "This import was taken back. The return is as it was before it." : `Saved in Form ${o.form}, Q${o.quarter} ${o.fy}.`}</div>
      {!undone && <ul className="tight">{lines.map((l) => <li key={l}>{l}.</li>)}</ul>}
      {!undone && imp.token && <p className="muted small">The file names the token number {imp.token}.</p>}
      <div className="row wrap">{imp.ret && <Link className="btn primary" to={`/tds/returns/${imp.ret}`}>Open the return</Link>}{imp.ret && <Link className="btn" to={`/tds/returns/${imp.ret}/import`}>Bring in another file</Link>}
        {!undone && may && <button className="btn" disabled={busy || !imp.undo.can} title={imp.undo.why_not || undefined} onClick={() => { if (window.confirm("Take this import back? The return becomes as it was before this file was saved.")) step("undo"); }}>Take it back</button>}
        {!undone && imp.undo.why_not && <span className="muted small">{imp.undo.why_not}</span>}</div>
    </section>
  );
}
