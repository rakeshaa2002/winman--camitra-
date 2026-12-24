// One import of GST data, from the file to the return: what the columns are, every line before it goes in, and afterwards what
// did not. The lines are changed here, not in Excel, so that it is on record what was changed and by whom.
import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "../api";
import GstMapping from "../components/GstMapping";
import { FOR_RECON, ImportLog, Records, Report } from "../components/GstImportParts";
import StagingGrid from "../components/StagingGrid";
import useLostKeys from "../components/useLostKeys";
import { dmyTime, errorText, figure } from "../format";
import { gst } from "../gstApi";
import type { CellChange, Going, GstImport as Import, StagedLine } from "../gstApi";

const STEPS: [Import["step"], string][] = [["columns", "Columns"], ["rows", "Check the lines"], ["report", "Report"]];
const REGISTERS = /^TALLY_/;
const s = (n: number) => (n === 1 ? "" : "s");

export default function GstImport() {
  const id = Number(useParams().id);
  const [search, setSearch] = useSearchParams();
  const tab = search.get("tab") ?? "";
  const qc = useQueryClient();
  const nav = useNavigate();
  const key = ["gst-import", id, tab];
  const q = useQuery({ queryKey: key, queryFn: () => gst.imported(id, tab), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false, placeholderData: (old) => (old?.id === id ? old : undefined), refetchInterval: (x) => (x.state.data?.status === "waiting" ? 15_000 : false) });
  const imp = q.data;
  const [error, setError] = useState<{ text: string; code: string } | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(0);
  const [log, setLog] = useState(false);
  const line = useRef<Promise<boolean>>(Promise.resolve(true)); // one after the other: an older answer never overwrites a newer
  const keep = useRef<Set<string>>(new Set()); // lines changed under this tab stay in sight until another one is opened
  useLostKeys("Escape");
  useEffect(() => { keep.current = new Set(); setError(null); setSaid(""); }, [id, tab]);

  const run = useCallback((call: () => Promise<Import | void>) => {
    const next = line.current.then(async () => {
      setBusy((n) => n + 1);
      try {
        const now = await call();
        if (now) qc.setQueryData(["gst-import", id, tab], now);
        setError(null);
        return true;
      } catch (e) { setError({ text: errorText(e), code: e instanceof ApiError ? e.code : "" }); return false; } finally { setBusy((n) => n - 1); }
    });
    line.current = next;
    return next;
  }, [id, tab]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!imp) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const change = (changes: CellChange[]) => { setSaid(""); changes.forEach((c) => keep.current.add(c.key)); return run(() => gst.editImport(id, changes, imp.tab ?? tab, [...keep.current])); };
  const back = FOR_RECON.includes(imp.form) ? `/gst/${imp.registration}/reconcile?on=${imp.on}` : `/gst/${imp.registration}?${new URLSearchParams({ on: imp.on, ...(imp.type === "YEAR" ? { type: "YEAR" } : {}) })}`;
  const register = REGISTERS.test(imp.kind);
  const discard = () => { if (confirm(imp.typed ? "Throw away what is typed in here? Nothing of it goes into the books." : "Discard this import? Nothing of it goes into the return.")) run(async () => { await gst.discardImport(id); nav(back); }); };
  const usual = () => run(async () => { (imp.blocks ?? []).forEach((b) => b.rows.forEach((r) => keep.current.add(r.key))); const now = await gst.usual(id, imp.tab ?? tab, [...keep.current]); setSaid(now.filled ? `${now.filled} cells filled in. They are marked, and each can be changed.` : "Nothing was blank that has a usual value."); return now; });
  return (
    <div className="gst-import">
      <header className="gst-head">
        <Link to="/gst" className="muted">GST</Link><span className="muted">/</span><Link to={back} className="who">{imp.client_name}</Link><b>{imp.gstin}</b>
        <span className="muted">/</span><h1>{imp.kind_label}</h1><span className="badge indigo">{imp.form_label}, {imp.period}</span><span className="badge">{imp.origin_label}</span>
        <span className="grow" /><span className={`saving${busy ? " on" : ""}`} role="status">{busy ? "Working…" : ""}</span>
        <button className="btn sm" onClick={() => setLog(true)}>What was changed</button>
        {imp.status !== "posted" && imp.status !== "discarded" && <button className="btn sm danger" onClick={discard}>Discard</button>}
        <Link className="btn sm" to={back}>{FOR_RECON.includes(imp.form) ? "Back to the reconciliation" : "Back to the return"}</Link>
      </header>
      <div className="import-steps"><ol>{STEPS.filter(([k]) => k !== "columns" || register).map(([k, label], i) => <li key={k} className={imp.step === k ? "on" : ""} aria-current={imp.step === k ? "step" : undefined}><span>{i + 1}</span>{imp.typed && k === "rows" ? "Type them in" : label}</li>)}</ol>
        <span className="muted small">{imp.name} · {dmyTime(imp.created_at)}{imp.by && `, ${imp.by}`}</span>
        {imp.step === "rows" && register && <button className="btn sm" disabled={!!busy} onClick={() => { if (confirm("Assign the columns again? What you typed in the lines is kept.")) run(() => gst.assign(id, { back: true })); }}>Change the columns</button>}</div>
      {error && error.code !== "confirm" && error.code !== "fetch_first" && <div className="alert err" role="alert">{error.text}</div>}
      {said && <div className="alert info" role="status">{said}</div>}
      {imp.notice && <div className="alert warn">{imp.notice}</div>}
      {imp.step === "columns" && imp.columns && <div className="import-body"><GstMapping imp={imp} busy={!!busy} onAssign={(d) => run(() => gst.assign(id, d))} /></div>}
      {imp.step === "stopped" && <Stopped imp={imp} run={run} />}
      {(imp.parts.length > 1 || imp.parts.some((p) => !p.here)) && imp.step !== "report" && imp.step !== "stopped" && <Parts imp={imp} run={run} />}
      {imp.step === "rows" && <Rows imp={imp} busy={!!busy} onTab={(t) => setSearch({ tab: t }, { replace: true })} onChange={change} onUsual={usual} />}
      {imp.step === "rows" && imp.going && <Commit imp={imp} going={imp.going} busy={!!busy} error={error} onCommit={(d) => run(async () => { const now = await gst.commitImport(id, d); ["gst-screen", "gst-schedule", "gst-recon"].forEach((k) => qc.removeQueries({ queryKey: [k] })); /* not the return as it was before, not even for a moment */ return now; })} onFetch={() => nav(`${back}&fetch=${imp.form}`)} />}
      {imp.step === "report" && <div className="import-body"><Report imp={imp} back={back} /></div>}
      {log && <ImportLog id={id} typed={imp.typed} onClose={() => setLog(false)} />}
    </div>
  );
}

/** Waiting for the portal, or not to be read at all. */
function Stopped({ imp, run }: { imp: Import; run: (call: () => Promise<Import | void>) => Promise<boolean> }) {
  return (
    <div className="import-body stack" style={{ gap: 12 }}>
      {imp.status === "waiting" ? <div className="alert info">Asked for from the portal. {imp.form === "GSTR9" ? "The portal states a wait of twenty minutes. That is what it expects, not a lock: the status can be checked at any time before." : "The answer can take from a minute to some hours."} This page looks again by itself.</div> : <div className="alert err" role="alert">{imp.error || imp.status_label}</div>}
      {(imp.parts.length > 1 || imp.parts.some((p) => !p.here)) && <Parts imp={imp} run={run} />}
    </div>
  );
}

/** The files an import is made of: four quarters, twelve months. */
function Parts({ imp, run }: { imp: Import; run: (call: () => Promise<Import | void>) => Promise<boolean> }) {
  const open = imp.status !== "posted" && imp.status !== "discarded";
  return (
    <ul className="parts">{imp.parts.map((p) => (
      <li key={p.id} className={p.here ? "here" : "gone"}><b>{p.label}</b><span className="muted small">{p.here ? p.name : p.error || (p.asked ? "Asked for, not here yet" : "No file yet")}</span>
        {!p.here && p.asked && <button className="btn sm" onClick={() => run(async () => { await gst.check(p.asked!); return gst.imported(imp.id); })}>Check the status now</button>}
        {!p.here && open && <label className="btn sm file-button">Add its file<input type="file" aria-label={`File for ${p.label}`} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) run(() => gst.addPart(imp.id, p.id, f)); }} /></label>}</li>
    ))}</ul>
  );
}

function Rows({ imp, busy, onTab, onChange, onUsual }: { imp: Import; busy: boolean; onTab: (t: string) => void; onChange: (c: CellChange[]) => Promise<boolean>; onUsual: () => void }) {
  const [cells, setCells] = useState<Record<string, { row: StagedLine | null; text: string }>>({}); // the cell each table is on
  const [used, setUsed] = useState(""); // and the table that is worked in; before that, the first
  const summed = imp.blocks?.some((b) => b.formulas) ?? false;
  const [beside, setBeside] = useState<boolean | null>(null); // the document beside the lines: from the start where figures are derived from it
  const showing = beside ?? (summed || !imp.blocks?.[0]?.editable);
  const [put, setPut] = useState<((t: string) => void) | null>(null);
  const foot = useRef<HTMLDivElement>(null);
  const onActive = useCallback((block: string, row: StagedLine | null, text: string) => setCells((c) => ({ ...c, [block]: { row, text } })), []);
  const onInsert = useCallback((fn: ((t: string) => void) | null) => setPut(() => fn), []);
  const names = imp.blocks?.map((b) => `${imp.tab}${b.key}`) ?? [];
  const at = cells[names.includes(used) ? used : names[0] ?? ""] ?? { row: null, text: "" }, r = at.row;
  const toNext = () => document.querySelector<HTMLElement>(".commit-bar input, .commit-bar button:not([disabled])")?.focus();
  return (
    <div className="import-body rows-step">
      {(imp.asked?.length ?? 0) > 0 && (
        <div className="asked-bar"><b>The register does not say:</b>{imp.asked!.map((a) => <span key={a.name} className="badge warn">{a.label}: {a.count}</span>)}
          <span className="grow" /><button className="btn sm primary" disabled={busy} onClick={onUsual}>Fill in the usual values</button>
          <span className="muted small">Regular supply, no reverse charge, no cess, the state of the GSTIN. Where that is not certain the cell stays blank.</span></div>
      )}
      <div className="row tabs-row"><div className="tabs" role="tablist">{imp.tabs?.map((t) => <button key={t.key} role="tab" aria-selected={t.key === imp.tab} className={`tab${t.key === imp.tab ? " on" : ""}${t.key === "fix" && t.count ? " open" : ""}`} onClick={() => onTab(t.key)}>{t.label} <span className="count">{t.count}</span></button>)}</div>
        <span className="grow" />{imp.typed && <span className="muted small">Type, or paste from Excel. Nothing is in the books before you say so below; until then it waits here.</span>}{imp.sections.length > 0 && <label className="row small nowrap"><input type="checkbox" checked={showing} onChange={(e) => setBeside(e.target.checked)} />The document beside it</label>}</div>
      <div className={`beside${showing && imp.sections.length ? " two" : ""}`}>
        <div className="lines">
          <div className="formula-bar"><span className="address">{r ? (r.raw.length ? `R${r.raw[0]}${r.raw.length > 1 ? ` and ${r.raw.length - 1} more` : ""}` : "") : ""}</span><span className="text" data-formula>{at.text}</span>{put && <span className="muted small">Click a record beside to add it</span>}</div>
          {imp.blocks?.map((b) => (
            <section key={`${imp.tab}${b.key}`} data-block={b.key} onFocusCapture={() => setUsed(`${imp.tab}${b.key}`)}>
              {b.title && <h3 className="grid-title">{b.title}</h3>}
              <StagingGrid block={b} tab={imp.tab ?? ""} onChange={onChange} onActive={(row, text) => onActive(`${imp.tab}${b.key}`, row, text)} onInsert={onInsert} onDone={toNext} />
            </section>
          ))}
          {!imp.blocks?.length && <div className="muted">There are no lines in it.</div>}
          <div className="line-details" ref={foot} role="status">
            {r?.problem && <div className="alert err"><b>{r.problem}</b> {r.todo}{r.can_late && <> <button className="btn sm" onClick={() => onChange([{ key: r.key, late: true }])}>Take it in all the same</button></>}</div>}
            {r && !r.problem && r.changes.length > 0 && <div className="alert warn">In the return with other figures: {r.changes.map((c) => `${c.label} ${figure(c.old, "nothing")} there, ${figure(c.new, "nothing")} here`).join("; ")}.</div>}
            {r && !r.problem && r.notes.map((n) => <div key={n} className="alert info">{n}</div>)}
            {r && !r.problem && imp.tab === "fix" && r.goes_to && <div className="alert info">Ready. It goes to: {r.goes_to}.</div>}
          </div>
          <div className="help-keys"><span><span className="kbd">↑ ↓ ← →</span> move</span><span><span className="kbd">Shift</span> mark a block</span>{imp.blocks?.some((b) => b.editable) ? <><span>type, or <span className="kbd">F2</span> to change</span><span><span className="kbd">Ctrl+D</span> fill down</span><span><span className="kbd">Ctrl+Enter</span> into the whole block</span><span><span className="kbd">Ctrl+C / V</span> copy, paste</span></> : <span><span className="kbd">Ctrl+C</span> copy</span>}<span><span className="kbd">Ctrl+Z</span> undo</span><span><span className="kbd">Ctrl+Del</span> {imp.typed ? "clear the line" : "leave out"}</span><span><span className="kbd">Esc</span> leave the table</span></div>
        </div>
        {showing && imp.sections.length > 0 && <Records imp={imp} marked={[...new Set([...(r?.raw ?? []), ...(r?.used ?? [])])]} onPick={put} />}
      </div>
    </div>
  );
}

function Commit({ imp, going, busy, error, onCommit, onFetch }: {
  imp: Import; going: Going; busy: boolean; error: { text: string; code: string } | null; onCommit: (d: { overwrite?: boolean; clear?: boolean; confirm?: string; anyway?: boolean }) => Promise<boolean>; onFetch: () => void;
}) {
  const [overwrite, setOverwrite] = useState(imp.defaults?.overwrite ?? false); // a statement the portal made anew takes the place of the one before
  const [clear, setClear] = useState(imp.defaults?.clear ?? false);
  const [asking, setAsking] = useState(false);
  const n = going.replaces.length, gone = going.removes.length;
  const replace = overwrite && n > 0, remove = clear && gone > 0;
  const nothing = !going.new && !replace && !remove && !going.same;
  const send = async (anyway = false) => { await onCommit({ overwrite: replace, clear: remove, confirm: replace || remove ? going.confirm : "", anyway }); setAsking(false); };
  const lines = (imp.tabs ?? []).filter((t) => t.key !== "fix" && t.key !== "out").reduce((sum, t) => sum + t.count, 0), rows = going.new + going.same + n;
  const what = [going.new && `${going.new} new`, going.same && `${going.same} there already, the same`, n && `${n} there with other figures`].filter(Boolean).join(", ") || "Nothing is ready yet";
  return (
    <div className="commit-bar">
      <div className="stack" style={{ gap: 4 }}>
        <div><b>{what}.</b>{lines > rows && <span className="muted"> {lines} lines, one for each rate.</span>}{going.fix > 0 && imp.typed && <span className="late"> {going.fix} line{s(going.fix)} not finished: complete {going.fix === 1 ? "it" : "them"}, or clear {going.fix === 1 ? "it" : "them"}.</span>}{going.fix > 0 && !imp.typed && <span className="late"> {going.fix} line{s(going.fix)} to be corrected {going.fix === 1 ? "stays" : "stay"} out and {going.fix === 1 ? "is" : "are"} named in the report.</span>}{going.out > 0 && <span className="muted"> {going.out} not taken in.</span>}</div>
        <div className="row small" style={{ gap: 18 }}>
          {n > 0 && <label className="row"><input type="checkbox" name="overwrite" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />Overwrite the {n} that differ{n === 1 ? "s" : ""}</label>}
          {gone > 0 && <label className="row"><input type="checkbox" name="clear" checked={clear} onChange={(e) => setClear(e.target.checked)} />Delete the {gone} row{s(gone)} of the return that {gone === 1 ? "is" : "are"} not in the file</label>}
          {n > 0 && !overwrite && <span className="muted">Without it they stay as they are and are reported.</span>}
        </div>
      </div>
      <span className="grow" />
      {error?.code === "fetch_first" ? <div className="alert warn row" role="alert"><span>{error.text}</span><button className="btn sm primary" onClick={onFetch}>Fetch first</button><button className="btn sm" onClick={() => send(true)}>All the same</button></div>
        : <button className="btn primary" disabled={busy || nothing || imp.typed && going.fix > 0} onClick={() => (replace || remove ? setAsking(true) : send())}>{busy ? "Working…" : imp.typed ? "Take into the books" : `Take into ${imp.form_label}`}</button>}
      {asking && (
        <div className="overlay" onMouseDown={() => setAsking(false)}>
          <div className="modal stack" style={{ gap: 12 }} role="alertdialog" aria-label="What will be replaced" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setAsking(false); } }}>
            {replace && <><h2>{n} row{s(n)} of the return will be replaced</h2>
              <div className="replace-list"><table className="list"><thead><tr><th>Row</th><th>What</th><th className="num">In the return</th><th className="num">In the file</th></tr></thead><tbody>
                {going.replaces.flatMap((x) => x.changes.map((c, i) => <tr key={`${x.dest}${x.name}${i}`}>{i === 0 && <td rowSpan={x.changes.length}><b>{x.name}</b><div className="muted small">{x.table}{x.sent && ". It is on the portal: afterwards it has to be uploaded again"}</div></td>}<td>{c.label}</td><td className="num">{figure(c.old)}</td><td className="num">{figure(c.new)}</td></tr>))}
              </tbody></table></div></>}
            {remove && <><h2>{gone} row{s(gone)} will be deleted</h2><ul className="replace-list plain-list">{going.removes.map((x) => <li key={`${x.dest}${x.name}`}><b>{x.name}</b> <span className="muted small">{x.table}{x.sent && ". It is on the portal: it is marked, and goes when it is deleted there"}</span></li>)}</ul></>}
            <div className="row"><span className="grow" /><button className="btn" autoFocus onClick={() => setAsking(false)}>Cancel</button><button className="btn primary" disabled={busy} onClick={() => send()}>{busy ? "Working…" : replace && remove ? "Replace and delete" : replace ? `Replace ${n === 1 ? "it" : `these ${n}`}` : `Delete ${gone === 1 ? "it" : `these ${gone}`}`}</button></div>
          </div>
        </div>
      )}
    </div>
  );
}
