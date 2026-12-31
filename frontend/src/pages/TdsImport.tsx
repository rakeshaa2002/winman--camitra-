// One file on its way into a return: whose it is, what its columns are, every row with what it would do, then the save and what came of it.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import PageHead from "../components/PageHead";
import { Demo } from "../components/TdsBits";
import { Progress, StateOf, count } from "../components/TdsImportBits";
import { Columns, Done, NotIn, Password, Place, Sure, listed } from "../components/TdsImportParts";
import TdsImportRows, { useTab } from "../components/TdsImportRows";
import { errorText, inr } from "../format";
import { tds } from "../tdsApi";
import { intake, running } from "../tdsImportApi";
import type { Mode, TdsImport as Import } from "../tdsImportApi";

const sum = (v: string | undefined) => inr(v ?? "0", { paise: !/\.00$|^\d+$/.test(v ?? "0") }) || "0";

/** In a window of the workspace the page gets the file as `of`; `onLeave` then takes the place of going back. */
export default function TdsImport({ of, onLeave, onSaved }: { of?: number; onLeave?: () => void; onSaved?: () => void } = {}) {
  const asked = Number(useParams().id), id = of ?? asked, nav = useNavigate(), qc = useQueryClient(), key = ["tds-import", id];
  const may = !!useQuery({ queryKey: ["tds-tans"], queryFn: tds.tans }).data?.can.PREPARE;
  const q = useQuery({ queryKey: key, queryFn: () => intake.one(id), staleTime: 0, gcTime: 0, refetchInterval: (x) => (running(x.state.data) ? 1000 : false) });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [want, setWant] = useState<Mode | null>(null); // shown at once, while the rows are looked through again
  const imp = q.data;
  const [tab, setTab] = useTab(imp);
  const run = async (call: () => Promise<Import | void>) => {
    setBusy(true); setError("");
    try { const now = await call(); if (now) { await qc.invalidateQueries({ queryKey: ["tds-import-rows", id] }); qc.setQueryData(key, now); if (now.status === "posted" || now.status === "undone") { ["tds-table", "tds-return", "tds-imports"].forEach((k) => qc.removeQueries({ queryKey: [k] })); onSaved?.(); } } return true; }
    catch (x) { setError(errorText(x)); return false; } finally { setBusy(false); }
  };
  const step = (what: Parameters<typeof intake.step>[1], data?: object) => run(() => intake.step(id, what, data));
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!imp) return <div className="muted">Loading…</div>;
  const o = imp.outcome, works = running(imp), p = imp.period, open = !["posted", "undone", "discarded"].includes(imp.status);
  const where = p ? `Form ${p.form}, Q${p.quarter} ${p.fy}` : "", table = imp.tables.find((t) => t.kind === tab), looked = !!o.counts && !o.stopped;
  const n = Object.values(o.counts ?? {}).reduce((s, of) => ({ go: s.go + (of?.add ?? 0) + (of?.change ?? 0), wrong: s.wrong + (of?.error ?? 0) }), { go: 0, wrong: 0 });
  const removes = o.removes ?? {}, takes = listed(removes);
  const mode = (m: Mode) => { if (m !== o.mode) { setWant(m); step("review", { mode: m }).then(() => setWant(null)); } }, now = want ?? o.mode;
  const discard = () => { if (window.confirm(`Discard "${imp.name}"? Nothing of it is saved.`)) run(async () => { await intake.discard(id); if (onLeave) return onLeave(); nav(imp.kind === "TDS_FILE" && !imp.ret ? "/tds/import" : back); }); };
  const back = imp.ret ? `/tds/returns/${imp.ret}/import` : "/tds/import";
  return (
    <div className="stack tds-import">
      {onLeave ? <div className="row wrap"><b className="grow">{imp.name}. {imp.kind_label}{where && `. ${where}`}. <StateOf i={imp} /></b>{open && may && !works && <button className="btn sm" disabled={busy} onClick={discard}>Discard</button>}</div> : <PageHead title={<>{imp.name} {imp.demo && <Demo />}</>} way={<><Link to="/tds/firm">TDS and TCS</Link> / <Link to={back}>{imp.ret ? "Import and export" : "Import return files"}</Link></>} said={<>{imp.kind_label}{imp.client_name && `. ${imp.client_name}, ${imp.tan}`}{where && `. ${where}`}. <StateOf i={imp} /></>}>
        {open && may && !works && <button className="btn" disabled={busy} onClick={discard}>Discard</button>}<Link className="btn" to={back}>Back</Link>
      </PageHead>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {!works && imp.job?.state === "FAILED" && !error && <div className="alert err" role="alert">{imp.job.error}</div>}
      {works ? <section className="card"><Progress job={imp.job} /></section>
        : imp.status === "needs_password" ? <Password imp={imp} busy={busy} step={step} />
        : imp.status === "columns" && imp.columns ? <Columns key={`${imp.columns.sheet}${imp.columns.head}`} m={imp.columns} busy={busy} step={step} />
        : imp.status === "unmatched" || imp.status === "refused" ? <Place imp={imp} busy={busy} step={step} />
        : imp.status === "failed" || (imp.status === "parsed" && o.stopped) ? <div className="alert err" role="alert">{imp.error || "This file could not be read."}</div> : null}
      {(imp.status === "posted" || imp.status === "undone") && !works && <><Done imp={imp} busy={busy} may={may} step={step} /><NotIn imp={imp} title="Not taken in" /></>}
      {imp.status === "parsed" && !works && looked && <>
        {imp.unknown.length > 0 && <div className="alert info">Columns that are not known, and not used: {imp.unknown.join(", ")}.</div>}
        <div className="row wrap import-choice">
          {imp.kind === "TDS_PAID" ? imp.range && <Range key={imp.range.join()} range={imp.range} busy={busy || !may} onSet={(from, to) => step("range", { from, to })} /> : <fieldset className="mode-pick" disabled={busy || !may}><legend>The rows of the file</legend>
            <label className="row"><input type="radio" name="mode" checked={now !== "REPLACE"} onChange={() => mode("ADD")} />Add to what is there</label><label className="row"><input type="radio" name="mode" checked={now === "REPLACE"} onChange={() => mode("REPLACE")} />Replace all</label></fieldset>}
          <dl className="import-sums">{o.counts?.C && <div><dt>Challans, tax</dt><dd>{sum(o.sums?.challans.tax)}</dd></div>}{o.counts?.D && <><div><dt>Amount</dt><dd>{sum(o.sums?.rows.amount)}</dd></div><div><dt>Tax</dt><dd>{sum(o.sums?.rows.tax)}</dd></div></>}{o.sums?.salaries && <><div><dt>Total income</dt><dd>{sum(o.sums.salaries.income)}</dd></div><div><dt>Tax of the year</dt><dd>{sum(o.sums.salaries.tax)}</dd></div></>}</dl>
        </div>
        {takes.length > 0 && <div className="alert warn" role="status">Replace all deletes {takes.join(" and ")} of {where} that {takes.length === 1 && takes[0].startsWith("1 ") ? "is" : "are"} not in the file.</div>}
        <div className="tabs" role="tablist">{imp.tables.map((t) => { const c = o.counts?.[t.kind] ?? {}, all = Object.values(c).reduce((a, b) => a + (b ?? 0), 0); return <button key={t.kind} role="tab" aria-selected={t.kind === tab} className={`tab${t.kind === tab ? " on" : ""}`} onClick={() => setTab(t.kind)}>{t.title}{t.kind !== "H" && <span className="count">{all.toLocaleString("en-IN")}</span>}{c.error ? <span className="badge err" style={{ marginLeft: 6 }}>{c.error} wrong</span> : null}</button>; })}</div>
        {table && <TdsImportRows key={table.kind} imp={imp} table={table} busy={busy} may={may} onChange={(changes) => run(() => intake.change(id, changes))} />}
        <NotIn imp={imp} title="In the file, and not taken" />
        <div className="commit-bar">
          <div><b>{n.go ? `${count(n.go, "row")} will be saved.` : takes.length ? "Only the deletion is left to save." : "There is nothing to save."}</b>{n.wrong > 0 && <span className="late"> {count(n.wrong, "row")} with an error {n.wrong === 1 ? "stays" : "stay"} out until {n.wrong === 1 ? "it is" : "they are"} corrected.</span>}</div><span className="grow" />
          {n.wrong > 0 && imp.kind !== "TDS_FILE" && imp.kind !== "TDS_PAID" && <button className="btn" disabled={busy} title="Excel with the wrong cells in red and the reasons beside them" onClick={() => run(() => intake.marked(id))}>Get the file with the errors marked</button>}
          {may && (o.stale ? <button className="btn primary" disabled={busy} onClick={() => step("review")}>Look again</button>
            : <button className="btn primary" disabled={busy || (!n.go && !takes.length)} onClick={() => (takes.length ? setAsking(true) : step("save"))}>{busy ? "Working…" : `Save in ${where}`}</button>)}
        </div>
      </>}
      {asking && <Sure removes={removes} where={where} busy={busy} onNo={() => setAsking(false)} onYes={() => step("save", { sure: removes }).then(() => setAsking(false))} />}
    </div>
  );
}

/** Which days of the bank's list are taken. */
function Range({ range, busy, onSet }: { range: [string, string]; busy: boolean; onSet: (from: string, to: string) => void }) {
  const [from, setFrom] = useState(range[0]), [to, setTo] = useState(range[1]);
  return (
    <form className="row wrap" onSubmit={(e) => { e.preventDefault(); onSet(from, to); }}>
      <label className="field"><span>Challans paid from</span><input className="input" type="date" required value={from} onChange={(e) => setFrom(e.target.value)} /></label><label className="field"><span>to</span><input className="input" type="date" required value={to} onChange={(e) => setTo(e.target.value)} /></label>
      {(from !== range[0] || to !== range[1]) && <button className="btn" disabled={busy}>Use this range</button>}
    </form>
  );
}
