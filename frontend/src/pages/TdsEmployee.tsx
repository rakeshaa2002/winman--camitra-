// The salary of one employee for the year: the computation sheet of the income tax module, and beside it what a TDS return asks for
// besides: the tax deducted, both regimes, the superannuation fund, landlords and lenders, and the employee's own return.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError } from "../api";
import { SidePanel } from "../components/GstForms";
import ScheduleDrawer from "../components/ScheduleDrawer";
import { Demo, Masked } from "../components/TdsBits";
import { dmy, errorText, inr, today } from "../format";
import type { Values } from "../gstApi";
import { tds } from "../tdsApi";
import type { Fill, Party, SalaryOf } from "../tdsApi";
import Sheet from "./Sheet";

const money = (v: string | null | undefined) => inr(v ?? "0") || "0";
const typed = (form: HTMLFormElement): Values => Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v)]));

export default function TdsEmployee() {
  const p = useParams(), ret = Number(p.id), who = Number(p.who), qc = useQueryClient(), nav = useNavigate();
  const key = ["tds-salary", ret, who];
  const q = useQuery({ queryKey: key, queryFn: () => tds.salary(ret, who), staleTime: 0, retry: false });
  const head = useQuery({ queryKey: ["tds-return", ret], queryFn: () => tds.header(ret) }).data;
  const list = useQuery({ queryKey: ["tds-table", ret, "salary"], queryFn: () => tds.salaries(ret) }).data?.block.rows ?? [];
  const [error, setError] = useState("");
  const [part, setPart] = useState<number | null>(null);
  const [own, setOwn] = useState(false);
  const back = `/tds/returns/${ret}?tab=salary`, s = q.data;
  const refresh = async () => { await Promise.all([qc.invalidateQueries({ queryKey: key }), qc.invalidateQueries({ queryKey: ["tds-table", ret] }), s && qc.invalidateQueries({ queryKey: ["sheet", s.computation] })]); };
  const run = async (work: () => Promise<unknown>) => { setError(""); try { await work(); await refresh(); return true; } catch (x) { setError(errorText(x)); return false; } };
  if (q.error) return (
    <div className="stack"><div className="alert err">{errorText(q.error)}</div><div className="row"><Link className="btn" to={back}>Back to the employees</Link>
      {q.error instanceof ApiError && q.error.code === "none" && head?.can.PREPARE && <button className="btn primary" onClick={() => run(() => tds.openSalary(ret, who))}>Enter the salary</button>}</div></div>);
  if (!s) return <div className="muted">Loading…</div>;
  const can = !s.locked && !!head?.can.PREPARE;
  const at = list.findIndex((r) => r.row_id === who), step = (by: number) => { const to = list[at + by]; if (to) nav(`/tds/returns/${ret}/salary/${to.row_id}`); };

  const top = (
    <div className="employee-top">
      <div className="who"><div className="crumb-line"><Link to="/tds/firm">TDS and TCS</Link><span>/</span><Link to={back}>{head ? `Form ${head.form}, ${head.fy}` : "The return"}</Link></div>
        <h1>{s.name} {s.employee_id && <span className="muted small">{s.employee_id}</span>} {head?.demo && <Demo />}</h1></div>
      <div className="row">
        {can && <button className="btn sm" title="From the totals of a Form 16 to every allowance, perquisite and its calculator" onClick={async () => { setError(""); try { setPart((await tds.salaryByParts(ret, who)).row); await refresh(); } catch (x) { setError(errorText(x)); } }}>Enter every part of the salary</button>}
        <button className="btn sm" disabled={at < 1} onClick={() => step(-1)}>Previous</button><button className="btn sm" disabled={at < 0 || at >= list.length - 1} onClick={() => step(1)}>Next employee</button>
      </div>
      {error && <div className="alert err" role="alert">{error}</div>}
    </div>);
  const aside = <>
    <Regimes s={s} can={can} onPick={(regime) => run(() => tds.changeSalary(ret, who, { regime }))} />
    <Deducted key={`t${s.tds.other_tds}${s.tds.source_tds}`} s={s} can={can} onSave={(v) => run(() => tds.changeSalary(ret, who, v))} />
    <section className="card stack" data-own>
      <h3>The employee's own return</h3>
      {s.own ? <><span className="small">{s.own.name} is a client of the firm{s.own.computation ? "" : ", without a computation for this year yet"}.</span><button className="btn sm" onClick={() => setOwn(true)}>Compare and fill</button></> : <span className="muted small">{s.notes[0] ?? "Enter the PAN to find the employee among the clients of the firm."}</span>}
      {s.consents.map((c) => <span key={c.at} className="muted small">{c.way}. Consent of {dmy(c.given_on)}: {c.how}. Entered by {c.by}.</span>)}
    </section>
    <Parties key={`p${JSON.stringify(s.parties)}`} s={s} can={can} mayRead={!!head?.can.PAN} onSave={(parties) => run(() => tds.changeSalary(ret, who, { parties }))} onTake={() => run(() => tds.takeParties(ret, who))} />
    <Fund key={`f${JSON.stringify(s.fund)}`} s={s} can={can} onSave={(v) => run(() => tds.changeSalary(ret, who, v))} />
  </>;
  return <>
    <Sheet key={s.computation} of={{ id: s.computation, top, aside, onChanged: () => { qc.invalidateQueries({ queryKey: key }); qc.invalidateQueries({ queryKey: ["tds-table", ret] }); } }} />
    {part && <ScheduleDrawer compId={s.computation} target={{ row_id: part, title: `Salary of ${s.name}` }} onSheet={() => { refresh(); }} onClose={() => { setPart(null); refresh(); }} />}
    {own && <OwnReturn ret={ret} who={who} s={s} can={can} onClose={() => setOwn(false)} onDone={refresh} />}
  </>;
}

/** Both regimes side by side. The employee chooses; the employer deducts by that choice. */
function Regimes({ s, can, onPick }: { s: SalaryOf; can: boolean; onPick: (regime: string) => void }) {
  return (
    <section className="card stack" data-regimes>
      <h3>Both regimes</h3>
      <table className="list tight"><thead><tr><th /><>{s.regimes.map((r) => <th key={r.value} className="num" title={r.label}><label className="nowrap"><input type="radio" name="regime" value={r.value} checked={s.regime === r.value} disabled={!can} onChange={() => onPick(r.value)} /> {r.label.split(" ")[0]}</label></th>)}</></tr></thead>
        <tbody>{s.compare.filter((c) => ["total_income", "net_tax", "left"].includes(c.key) || s.regimes.some((r) => Number(c[r.value]))).map((c) => <tr key={c.key} data-line={c.key} className={["total_income", "net_tax", "left"].includes(c.key) ? "strong" : ""}><td>{c.label}</td>{s.regimes.map((r) => <td key={r.value} className={`num${c.key === "left" && c[r.value].startsWith("-") ? " minus" : ""}`}>{money(c[r.value])}</td>)}</tr>)}</tbody></table>
      <span className="muted small">The employee chooses the regime.</span>
    </section>
  );
}

function Deducted({ s, can, onSave }: { s: SalaryOf; can: boolean; onSave: (v: Values) => void }) {
  const t = s.tds, m = s.monthly, over = t.left.startsWith("-");
  const box = (name: "other_tds" | "source_tds", label: string) => <label className="field"><span>{label}</span><input className="input num" name={name} inputMode="decimal" disabled={!can} defaultValue={Number(t[name]) ? t[name].replace(/\.00$/, "") : ""} /></label>;
  return (
    <section className="card stack" data-deducted>
      <h3>Tax deducted</h3>
      <table className="list tight"><tbody>
        {t.quarters.map((x) => <tr key={x.quarter}><td>Quarter {x.quarter}</td><td className="num">{money(x.tax)}</td></tr>)}
        <tr className="strong"><td>Here, in all</td><td className="num">{money(t.here)}</td></tr>
        <tr className="strong" data-left><td>{over ? "Deducted too much" : "Still to be deducted"}</td><td className={`num${over ? " minus" : ""}`}>{money(t.left.replace("-", ""))}</td></tr>
      </tbody></table>
      {!over && Number(m.open) > 0 && <div className="alert info" data-monthly>{m.months ? <>About <b>{money(m.amount)}</b> a month for {m.months} {m.months === 1 ? "month" : "months"}, from {m.from}.</> : "The year or the employment is over: nothing is left to spread it over."}</div>}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); onSave(typed(e.currentTarget)); }}>
        {box("other_tds", "By other employers")}{box("source_tds", "On other income, as told by the employee")}
        {can && <div><button className="btn sm">Save</button></div>}
      </form>
    </section>
  );
}

const KINDS: [Party["kind"], string][] = [["LANDLORD", "Landlords"], ["LENDER", "Lenders of home loans"]];

function Parties({ s, can, mayRead, onSave, onTake }: { s: SalaryOf; can: boolean; mayRead: boolean; onSave: (p: Party[]) => Promise<boolean>; onTake: () => void }) {
  const [draft, setDraft] = useState<Party[]>(s.parties);
  const put = (i: number, more: Partial<Party>) => setDraft((d) => d.map((x, j) => (j === i ? { ...x, ...more } : x)));
  const dirty = JSON.stringify(draft) !== JSON.stringify(s.parties);
  return (
    <details className="card" open={draft.length > 0 || s.found_parties.length > 0} data-parties><summary>Landlords and lenders{s.parties.length ? ` (${s.parties.length})` : ""}</summary>
      <div className="stack">
        {s.found_parties.length > 0 && can && <div className="alert info row"><span className="grow">In the details of rent and home loans: {s.found_parties.map((p) => p.name).join(", ")}.</span><button className="btn sm" onClick={onTake}>Take over</button></div>}
        {KINDS.map(([kind, words]) => <div key={kind} className="stack" style={{ gap: 6 }}><b className="small">{words}</b>
          {draft.map((p, i) => p.kind === kind && <div key={p.id ?? `n${i}`} className="row party">
            <input className="input grow" aria-label={`${words}: name`} placeholder="Name" value={p.name} disabled={!can} maxLength={75} onChange={(e) => put(i, { name: e.target.value })} />
            {p.id && p.pan ? <Masked number={p.pan} what="party" id={p.id} can={mayRead} /> : <input className="input pan" aria-label={`${words}: PAN`} placeholder="PAN" value={p.pan} disabled={!can} maxLength={10} onChange={(e) => put(i, { pan: e.target.value.toUpperCase() })} />}
            {can && <button type="button" className="del" aria-label={`Remove ${p.name || "this line"}`} onClick={() => setDraft((d) => d.filter((_, j) => j !== i))}>✕</button>}</div>)}
          {can && draft.filter((p) => p.kind === kind).length < 4 && <div><button type="button" className="link-btn" onClick={() => setDraft((d) => [...d, { kind, name: "", pan: "" }])}>+ Add</button></div>}</div>)}
        {can && dirty && <div className="row"><button className="btn sm primary" onClick={() => onSave(draft)}>Save</button><button className="btn sm" onClick={() => setDraft(s.parties)}>Undo</button></div>}
        <span className="muted small">The return has room for four of each.</span>
      </div>
    </details>
  );
}

function Fund({ s, can, onSave }: { s: SalaryOf; can: boolean; onSave: (v: Values) => void }) {
  const f = s.fund, n = (v: string) => (Number(v) ? v.replace(/\.?0+$/, "") : "");
  return (
    <details className="card" open={!!f.fund_name} data-fund><summary>Superannuation fund</summary>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); onSave(typed(e.currentTarget)); }}>
        <label className="field"><span>Name of the fund</span><input className="input" name="fund_name" maxLength={75} defaultValue={f.fund_name} disabled={!can} /></label>
        <div className="grid-2"><label className="field"><span>Contributed from</span><input className="input" type="date" name="fund_from" defaultValue={f.fund_from ?? ""} disabled={!can} /></label>
          <label className="field"><span>Contributed to</span><input className="input" type="date" name="fund_to" defaultValue={f.fund_to ?? ""} disabled={!can} /></label>
          <label className="field"><span>Amount paid back</span><input className="input num" name="fund_amount" inputMode="decimal" defaultValue={n(f.fund_amount)} disabled={!can} /></label>
          <label className="field"><span>Average rate, 3 years, %</span><input className="input num" name="fund_rate" inputMode="decimal" defaultValue={n(f.fund_rate)} disabled={!can} /></label>
          <label className="field"><span>Tax deducted</span><input className="input num" name="fund_tds" inputMode="decimal" defaultValue={n(f.fund_tds)} disabled={!can} /></label></div>
        <span className="muted small">This tax is shown in the return, but not taken off what is still to be deducted. <span className="badge warn">CA to confirm</span></span>
        {can && <div><button className="btn sm">Save</button></div>}
      </form>
    </details>
  );
}

/** The two records of one person beside each other; one fills the other only after the employee agreed. */
export function OwnReturn({ ret, who, s, can, onClose, onDone }: { ret: number; who: number; s: SalaryOf; can: boolean; onClose: () => void; onDone: () => Promise<void> }) {
  const q = useQuery({ queryKey: ["tds-own", ret, who, s.compare], queryFn: () => tds.ownReturn(ret, who), staleTime: 0, gcTime: 0 });
  const [way, setWay] = useState<Fill["way"]>("IN");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ text: string[]; open?: number } | null>(null);
  const d = q.data, writesOver = !!d && (way === "IN" ? d.here_filled : d.there_filled), possible = !!d && (way === "OUT" || d.computation !== null);
  const fill = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = typed(e.currentTarget);
    if (writesOver && !window.confirm(way === "IN" ? "Replace the figures of this salary record with those of the employee's return?" : "Replace the salary from this employer in the employee's return with the figures from here?")) return;
    setBusy(true); setError(""); setSaid(null);
    try {
      const r = await tds.fillSalary(ret, who, { way, consent: { given_on: String(v.given_on), how: String(v.how) }, replace: writesOver });
      setSaid("done" in r ? { text: [...r.done, ...(r.left_alone.length ? [`Left as it was in the return: ${r.left_alone.join(", ")}.`] : [])], open: r.computation } : { text: ["The salary record has the figures of the employee's return now."] });
      await onDone();
      await q.refetch();
    } catch (x) { setError(errorText(x)); }
    setBusy(false);
  };
  return (
    <SidePanel title={`${s.name}: salary record and own return`} onClose={onClose}>
      {q.error && <div className="alert err">{errorText(q.error)}</div>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {said && <div className="alert ok row" role="status"><span className="grow">{said.text.join(" ")}</span>{said.open && <Link className="btn sm" to={`/computations/${said.open}`}>Open the return</Link>}</div>}
      {!d && !q.error && <div className="muted">Loading…</div>}
      {d && <>
        {d.computation === null ? <div className="alert info">{d.name} has no computation for this year yet. Filling the return begins one.</div> : d.same ? <div className="alert ok">Both records have the same figures.</div> : <div className="alert warn">The two records differ. Nothing is changed until you say which to keep.</div>}
        <table className="list" data-compare><thead><tr><th /><th className="num">Salary record</th><th className="num">Own return</th></tr></thead>
          <tbody>{d.lines.filter((l) => Number(l.here) || Number(l.there ?? 0)).map((l) => <tr key={l.key} className={l.differs ? "differs" : ""}><td>{l.label}</td><td className="num">{money(l.here)}</td><td className="num">{l.there === null ? "-" : money(l.there)}</td></tr>)}</tbody></table>
        {d.notes.map((n) => <span key={n} className="muted small">{n}</span>)}
        {can && <form className="card stack" onSubmit={fill}>
          <h3>Fill one from the other</h3>
          <label className="row"><input type="radio" name="way" checked={way === "IN"} onChange={() => setWay("IN")} />Fill this salary record from the employee's return</label>
          <label className="row"><input type="radio" name="way" checked={way === "OUT"} onChange={() => setWay("OUT")} />Fill the employee's return from this salary record</label>
          <p className="muted small" style={{ margin: 0 }}>This moves a person's figures between two clients of the firm. Write down when and how the employee agreed; it is kept with your name.</p>
          <div className="grid-2"><label className="field"><span>Consent given on</span><input className="input" type="date" name="given_on" max={today()} required /></label>
            <label className="field"><span>How</span><input className="input" name="how" maxLength={200} placeholder="Signed letter, email of …" required /></label></div>
          {way === "IN" && d.computation === null && <span className="small minus">The employee has no computation for this year to fill from.</span>}
          <div><button className="btn primary" disabled={busy || !possible}>{writesOver ? "Replace and fill" : "Fill"}</button></div>
        </form>}
      </>}
    </SidePanel>
  );
}
