// A correction, side by side: what the department has and what it is now. Only this is sent. The type of the correction follows from what
// was changed; nobody has to pick it.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import type { Header, Screen } from "../tdsApi";
import { filing } from "../tdsFilingApi";
import type { ChangeItem } from "../tdsFilingApi";
import { Failed, useRun } from "./TdsFiling";
import { PaperPanel } from "./GstPaper";

const SCREEN: Record<ChangeItem["kind"], Screen> = { deductor: "deductor", challan: "challans", payment: "deductions", salary: "salary" };
const TONE: Record<string, string> = { changed: "indigo", added: "ok", removed: "err" };

export default function TdsChanges({ head, onGo }: { head: Header; onGo: (screen: Screen, row: number | null, field: string) => void }) {
  const ret = head.id, nav = useNavigate(), qc = useQueryClient();
  const [full, setFull] = useState(false), [paper, setPaper] = useState(false);
  const q = useQuery({ queryKey: ["tds-return", ret, "changes", full], queryFn: () => filing.changes(ret, full), staleTime: 0, placeholderData: (old) => old });
  const { busy, error, run } = useRun(ret), d = q.data;
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!d) return <div className="muted">Comparing with what was filed…</div>;
  const can = d.can_change && head.can.PREPARE;
  const back = (x: ChangeItem) => run(async () => { await filing.takeBack(ret, { kind: x.kind, key: x.key }); await qc.invalidateQueries({ queryKey: ["tds-table", ret] }); });
  const discard = async () => {
    if (!window.confirm("This correction is removed, and what was changed in it is put back as it was filed. Go on?")) return;
    await run(async () => { const r = await filing.discard(ret); qc.removeQueries({ queryKey: ["tds-return", ret] }); await qc.invalidateQueries({ queryKey: ["tds-return", r.id] }); nav(`/tds/returns/${r.id}?tab=filing`); });
  };
  return (
    <div className="stack tds-changes">
      <Failed error={error} />
      <section className="card stack" data-part="basis">
        <div className="row wrap"><h3>Correction of <Link to={`/tds/returns/${d.corrects_id}?tab=filing`}>{d.corrects.toLowerCase()}</Link>, token {d.token_no}</h3><span className="grow" />
          <button className="btn" onClick={() => setPaper(true)}>What changed, for the client</button>{can && <button className="btn" disabled={busy} onClick={discard}>Discard this correction</button>}</div>
        <div className="row wrap" style={{ gap: "6px 24px" }}><span>Starts from <button className="link-btn" disabled={!head.can.PAN} title={head.can.PAN ? "The consolidated file" : "Your role may not see full PANs"} onClick={() => tds.file(d.file.id)}>{d.file.name}</button></span>
          {d.limit.text && <span className={d.limit.over ? "minus" : "muted"}>{d.limit.text}</span>}</div>
        {d.said.length > 0 && <div className="alert info">{d.said.map((s) => <div key={s}>{s}</div>)}</div>}
        {d.cannot && <div className="alert warn">{d.cannot}</div>}
        {d.problems.length > 0 && <div className="alert err">{d.problems.map((s, i) => <div key={i}>{s.where && <b>{s.where}: </b>}{s.text} {!d.locked && (s.row !== null || s.screen === "deductor") && <button className="link-btn small" onClick={() => onGo(s.screen, s.row, s.field)}>Open</button>}</div>)}</div>}
        <div className="row wrap" data-types={d.types.map((t) => t.value).join(",")}>{d.types.length ? <>Sent as {d.types.map((t) => <span key={t.value} className="badge indigo" title={t.label}>{t.value}: {t.label}</span>)}</> : <span>Nothing is changed yet. Go to the other tabs and put it right there; it then stands here beside what was filed.</span>}</div>
        {d.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
      </section>
      {d.items.length > 0 && <section className="card stack" data-part="items">
        <div className="row wrap"><h3>{d.items.length} {d.items.length === 1 ? "change" : "changes"}</h3><span className="grow" />{head.can.PAN && <label className="row small nowrap"><input type="checkbox" checked={full} onChange={(e) => setFull(e.target.checked)} />Full PANs</label>}</div>
        <Items items={d.items} onOpen={d.locked ? undefined : (x) => onGo(SCREEN[x.kind], x.row, x.fields[0]?.name ?? "")} onBack={can ? back : undefined} busy={busy} /></section>}
      {d.before.length > 0 && <details className="card" data-part="before" open={d.differs_too}><summary>Different before this correction began ({d.before.length})</summary>
        <div className="stack" style={{ marginTop: 10 }}><p className="muted small">Here CA Mitra and the consolidated file differed from the start, for example because something was put right elsewhere. The figures of the department stay as they are, unless you say so.</p>
          <label className="row"><input type="checkbox" checked={d.differs_too} disabled={!can || busy} onChange={(e) => run(() => filing.takeBack(ret, { differs_too: e.target.checked }))} />Correct these too</label>
          <Items items={d.before} busy={busy} /></div></details>}
      {paper && <Paper head={head} full={full} onFull={setFull} onClose={() => setPaper(false)} />}
    </div>
  );
}

function Items({ items, onOpen, onBack, busy }: { items: ChangeItem[]; onOpen?: (x: ChangeItem) => void; onBack?: (x: ChangeItem) => void; busy: boolean }) {
  return (
    <div className="grid-scroll"><table className="list tight change-table"><thead><tr><th>What</th><th>Field</th><th>As filed</th><th>Now</th><th /></tr></thead>
      {items.map((x, i) => <tbody key={`${x.kind}${x.key}${i}`} data-item={x.kind} data-did={x.did}>{(x.fields.length ? x.fields : [null]).map((f, n) => <tr key={f?.name ?? "none"}>
        {n === 0 && <td rowSpan={Math.max(1, x.fields.length)}><b>{x.where}</b><div className="row" style={{ gap: 6 }}><span className={`badge ${TONE[x.did] ?? ""}`}>{x.did_label}</span><span className="muted small">{x.types.join(", ")}</span></div></td>}
        <td>{f?.label}</td><td className="was">{f?.was}</td><td className="is">{f?.now}</td>
        {n === 0 && <td rowSpan={Math.max(1, x.fields.length)} className="acts">{onOpen && (x.row !== null || x.kind === "deductor") && <button className="btn sm" onClick={() => onOpen(x)}>Open</button>}
          {onBack && x.back && <button className="btn sm" disabled={busy} title="As it was filed" onClick={() => onBack(x)}>Put back</button>}</td>}</tr>)}</tbody>)}</table></div>
  );
}

function Paper({ head, full, onFull, onClose }: { head: Header; full: boolean; onFull: (v: boolean) => void; onClose: () => void }) {
  const q = useQuery({ queryKey: ["tds-paper", head.id, "changes", full], queryFn: () => filing.changesPaper(head.id, full), staleTime: 0, gcTime: 0 });
  return <PaperPanel q={q} who={head.client_name} onFile={(as) => filing.changesFile(head.id, full, as)} onClose={onClose} extra={head.can.PAN && <label className="row small nowrap"><input type="checkbox" checked={full} onChange={(e) => onFull(e.target.checked)} />Full PANs</label>} />;
}
