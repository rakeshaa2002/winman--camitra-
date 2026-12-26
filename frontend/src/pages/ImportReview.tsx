// The review between reading a document and writing into a return, the same for every kind of document.
//   Form 16      side by side: the page on the left with the box each figure was read from, the figures on the right.
//                Down/Up move; Enter or Space ticks a figure (and moves on); typing corrects it (a typed value counts as
//                checked); Delete leaves it out. Nothing is committed until every figure is ticked or left out.
//   Last year    a list by group: untick what should not go into the new return, correct an amount or an answer.
//   26AS, AIS    a list: untick what should not be used, correct an amount, and for AIS choose the income to enter.
// After the commit the page shows what did not go in, why, and what to do about it.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, imageUrl } from "../api";
import { errorText, inr, parseTyped } from "../format";
import type { StagedImport, StagedItem } from "../types";

type Change = { key: string; value?: string; accepted?: boolean; dropped?: boolean; enter?: boolean };
type Patch = (changes: Change[]) => Promise<boolean>;
const OPEN = ["parsed", "unmatched", "scanned"];
const toggleSelect = (f: StagedItem): Change =>
  f.accepted && !f.dropped ? { key: f.key, accepted: false, dropped: true } : { key: f.key, accepted: true, dropped: false };
const toggleDrop = (f: StagedItem): Change =>
  f.dropped ? { key: f.key, dropped: false, accepted: true } : { key: f.key, dropped: true, accepted: false };
const amountOf = (text: string) => parseTyped(text) ?? "";

export default function ImportReview() {
  const id = Number(useParams().id);
  const qc = useQueryClient();
  const nav = useNavigate();
  const key = ["import", id];
  const q = useQuery({ queryKey: key, queryFn: () => api.import(id) });
  const imp = q.data;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const set = (data: StagedImport) => { qc.setQueryData(key, data); setError(""); };
  const run = async (fn: () => Promise<StagedImport>) => {
    setError("");
    try { set(await fn()); return true; } catch (e) { setError(errorText(e)); return false; }
  };
  const patch: Patch = (items) => run(() => api.patchImport(id, { items }));
  const refresh = () => {
    qc.removeQueries({ queryKey: ["sheet"] }); // the sheet opens with the new figures, never with its old copy first
    ["imports", "computations", "portal-requests", "26as"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  };

  if (!imp) return <div className="muted">{q.error ? errorText(q.error) : "Loading…"}</div>;
  const items = imp.items ?? [];
  const pending = imp.every_item_ticked ? items.filter((f) => !f.accepted && !f.dropped).length : 0;
  const editable = OPEN.includes(imp.status);
  const commit = async () => { setBusy(true); if (await run(() => api.commitImport(id))) refresh(); setBusy(false); };

  const head = (
    <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--line)" }} className="stack">
      <div className="row">
        <h2 className="grow" title={imp.original_name}>{imp.kind === "ROLLOVER" ? `Carry forward: ${imp.original_name} into A.Y. ${imp.ay}` : `${imp.kind_label}: ${imp.original_name}`}</h2>
        <span className={`badge ${imp.status === "posted" ? "ok" : ""}`}>{imp.status_label}</span>
      </div>
      <div className="small muted">
        {imp.client ? <>Client <b>{imp.client.name}</b> ({imp.client.pan})</> : "No client matched"} · AY {imp.ay || "?"}
        {imp.kind === "FORM16" && <> · TAN {imp.tan || "?"} · {imp.is_traces ? "made by TRACES" : "made by the employer"}{imp.ocr_used && " · read by OCR"}</>}
      </div>
      {editable && !["FORM16", "ROLLOVER"].includes(imp.kind) && (
        <div className="row">
          <label className="field"><span>Downloaded on</span>
            <input className="input" type="date" value={imp.as_of ?? ""} onChange={(e) => e.target.value && run(() => api.patchImport(id, { as_of: e.target.value }))} /></label>
          {!imp.ay && <label className="field"><span>Assessment year</span>
            <select className="select" value="" onChange={(e) => run(() => api.patchImport(id, { ay: e.target.value }))}><option value="">Choose…</option><option value="2026-27">2026-27</option></select></label>}
        </div>
      )}
      {imp.error && <div className="alert warn">{imp.error}</div>}
      {imp.notice && <div className="alert warn">{imp.notice}</div>}
      {imp.status === "needs_password" && <PasswordBox id={id} onDone={set} />}
      {["unmatched", "needs_password"].includes(imp.status) && <ClientPicker id={id} onDone={set} />}
    </div>
  );
  const foot = (
    <div className="drawer-foot" style={{ flexWrap: "wrap" }}>
      {error && <div className="alert err" role="alert" style={{ width: "100%" }}>{error}</div>}
      <span className="grow small muted">{imp.status !== "parsed" ? "" : imp.every_item_ticked
        ? <><span className="kbd">↑↓</span> move · <span className="kbd">Space</span> toggle · type to correct · <span className="kbd">Del</span> leave out · {pending ? `${pending} to check` : `${items.filter((f) => !f.dropped).length}/${items.length} selected`}</>
        : "Nothing is used before you commit."}</span>
      {imp.source_return_id && <Link className="btn" to={`/computations/${imp.source_return_id}`}>Back to last year's sheet</Link>}
      {!["posted", "discarded"].includes(imp.status) && (
        <button className="btn danger" onClick={async () => { if (confirm("Discard this import?") && await run(() => api.patchImport(id, { discard: true }))) { refresh(); nav("/imports"); } }}>Discard</button>
      )}
      {imp.status === "parsed" && <button className="btn primary" disabled={busy || pending > 0} title={pending ? "Tick or leave out every figure first" : ""} onClick={commit}>
        {busy ? "Working…" : imp.kind === "TIS" ? "Keep the document" : imp.kind === "ROLLOVER" ? `Begin the A.Y. ${imp.ay} return` : "Commit"}</button>}
    </div>
  );

  if (imp.status === "posted") return <div className="review-list">{head}<Report imp={imp} />{error && <div className="alert err">{error}</div>}</div>;
  if (imp.kind === "FORM16") return <SideBySide imp={imp} items={items} editable={editable} patch={patch} head={head} foot={foot} />;
  return (
    <div className="review-list">
      {head}
      <div className="review-body">
        {imp.kind === "26AS" && <TdsLines items={items} disabled={!editable} patch={patch} />}
        {imp.kind === "ROLLOVER" && <CarriedLines imp={imp} items={items} disabled={!editable} patch={patch} />}
        {imp.kind === "AIS" && <AisLines items={items} disabled={!editable} patch={patch} />}
        {imp.kind === "TIS" && imp.status === "parsed" && <p className="muted" style={{ padding: 12 }}>The TIS is a summary of the AIS. It is kept with the client's documents; the figures are taken from the AIS itself.</p>}
      </div>
      {foot}
    </div>
  );
}

/** After the commit: what did not go in, why, and what the preparer should do. */
function Report({ imp }: { imp: StagedImport }) {
  const comps = useQuery({ queryKey: ["computations", imp.client?.id], queryFn: () => api.computations(imp.client!.id), enabled: !!imp.client });
  const comp = imp.computation_id ?? comps.data?.find((c) => c.ay === imp.ay && !c.superseded_by_id)?.id;
  return (
    <div className="stack" style={{ padding: 14, gap: 12 }}>
      <div className="row">
        <div className="alert info grow">{imp.kind === "FORM16" ? "The checked figures are in the computation, marked Form 16." : imp.kind === "26AS" ? "The deductors are saved for this client and year."
          : imp.kind === "ROLLOVER" ? `The A.Y. ${imp.ay} return has begun with last year's data. The answers about eligibility are marked until the client confirms them, under ITR Info.`
          : imp.kind === "AIS" ? "The AIS is saved for this client and year." : "The document is kept with the client's documents."}</div>
        {comp && imp.kind === "AIS" && <Link className="btn primary" to={`/computations/${comp}?ais=1`}>Compare with the computation</Link>}
        {comp && imp.kind !== "AIS" && <Link className="btn primary" to={`/computations/${comp}`}>Open the sheet</Link>}
        {imp.client && <Link className="btn" to={`/clients/${imp.client.id}`}>Open the client</Link>}
      </div>
      <h2>What did not go into the return</h2>
      {imp.exceptions.length === 0 ? <div className="muted">Everything that was kept has been used.</div> : (
        <table className="list">
          <thead><tr><th>Figure</th><th className="num">{imp.kind === "ROLLOVER" ? "Last year" : "On the document"}</th><th>Why</th><th>What to do</th></tr></thead>
          <tbody>{imp.exceptions.map((x, i) => (
            <tr key={i}><td><b>{x.field}</b></td><td className="num">{/^-?\d/.test(x.figure) ? inr(x.figure) : x.figure}</td>
              <td title={x.reason}>{imp.reasons?.[x.reason] ?? x.reason}<div className="muted small">{x.reason}</div></td><td>{x.todo}</td></tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}

function Keep({ f, disabled, patch }: { f: StagedItem; disabled: boolean; patch: Patch }) {
  return <input type="checkbox" aria-label={`Use ${f.label}`} checked={!f.dropped} disabled={disabled} onChange={(e) => patch([{ key: f.key, dropped: !e.target.checked }])} />;
}

/** An amount that is saved when the field is left. */
function Amount({ f, disabled, patch }: { f: StagedItem; disabled: boolean; patch: Patch }) {
  return <input key={f.value} className="input num" style={{ width: 120 }} aria-label={`Amount: ${f.label}`} inputMode="decimal" defaultValue={inr(f.value)} disabled={disabled || f.dropped}
                onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
                onBlur={async (e) => { const el = e.currentTarget; if (el.value !== inr(f.value) && !await patch([{ key: f.key, value: amountOf(el.value) }])) el.value = inr(f.value); }} />;
}

function TdsLines({ items, disabled, patch }: { items: StagedItem[]; disabled: boolean; patch: Patch }) {
  const d = (f: StagedItem, k: string) => String(f.data[k] ?? "");
  return (
    <table className="list">
      <thead><tr><th>Use</th><th>Deductor</th><th>TAN</th><th>Section</th><th className="num">Paid / credited</th><th className="num">TDS deducted</th><th className="num">TDS deposited</th></tr></thead>
      <tbody>
        {items.map((f) => (
          <tr key={f.key} className={f.dropped ? "dropped" : ""}>
            <td><Keep f={f} disabled={disabled} patch={patch} /></td>
            <td>{d(f, "deductor_name") || "-"}<div className="muted small">{f.group}</div></td><td>{d(f, "tan")}</td><td>{d(f, "section")}</td>
            <td className="num">{inr(d(f, "amount_paid"))}</td><td className="num">{inr(d(f, "tds_deducted"))}</td><td className="num">{inr(f.value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** What last year's return carries into this one, group by group. */
function CarriedLines({ imp, items, disabled, patch }: { imp: StagedImport; items: StagedItem[]; disabled: boolean; patch: Patch }) {
  const client = useQuery({ queryKey: ["client", imp.client?.id], queryFn: () => api.client(imp.client!.id), enabled: !!imp.client });
  const groups = [...new Set(items.map((f) => f.group))];
  const value = (f: StagedItem) => {
    if (f.kind === "amount") return <Amount f={f} disabled={disabled} patch={patch} />;
    if (f.kind === "yesno") return <select className="select" aria-label={f.label} value={f.value} disabled={disabled || f.dropped} onChange={(e) => patch([{ key: f.key, value: e.target.value }])}><option>Yes</option><option>No</option></select>;
    if (f.kind === "regime") return <select className="select" aria-label={f.label} value={f.value} disabled={disabled || f.dropped} onChange={(e) => patch([{ key: f.key, value: e.target.value }])}>
      {(client.data?.regimes ?? [{ code: f.value, label: f.value }]).map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}</select>;
    return f.value || "-";
  };
  if (!items.length) return <p className="muted" style={{ padding: 12 }}>This return has nothing to carry forward.</p>;
  return (
    <table className="list carried">
      <thead><tr><th style={{ width: 44 }}>Take</th><th>What</th><th>From last year</th><th>Note</th></tr></thead>
      {groups.map((g) => (
        <tbody key={g}>
          <tr className="group"><th colSpan={4}>{g}</th></tr>
          {items.filter((f) => f.group === g).map((f) => (
            <tr key={f.key} data-key={f.key} className={f.dropped ? "dropped" : ""}>
              <td><Keep f={f} disabled={disabled} patch={patch} /></td><td>{f.label}{f.corrected && <span className="badge teal"> corrected</span>}</td>
              <td className={f.kind === "amount" ? "" : "wrap"}>{value(f)}</td><td className="small muted">{String(f.data.note ?? "")}</td>
            </tr>
          ))}
        </tbody>
      ))}
    </table>
  );
}

function AisLines({ items, disabled, patch }: { items: StagedItem[]; disabled: boolean; patch: Patch }) {
  const can = items.filter((f) => f.data.can_enter && !f.dropped);
  return (
    <table className="list">
      <thead><tr><th>Use</th><th>Category</th><th>Reported by</th><th>Information</th><th className="num">Amount</th>
        <th style={{ width: 170 }}><label className="row small" title="Interest and dividends can be written into the computation. The other income needs more facts than the AIS has.">
          <input type="checkbox" disabled={disabled || !can.length} checked={can.length > 0 && can.every((f) => f.enter)} onChange={(e) => patch(can.map((f) => ({ key: f.key, enter: e.target.checked })))} />
          Enter in the computation</label></th></tr></thead>
      <tbody>
        {items.map((f) => (
          <tr key={f.key} className={f.dropped ? "dropped" : ""}>
            <td><Keep f={f} disabled={disabled} patch={patch} /></td><td>{f.group}</td><td>{f.label}</td>
            <td className="small">{String(f.data.code ?? "")}<div className="muted">{String(f.data.description ?? "")}</div></td>
            <td className="num"><Amount f={f} disabled={disabled} patch={patch} /></td>
            <td>{f.data.can_enter ? <input type="checkbox" aria-label={`Enter ${f.label} in the computation`} checked={f.enter} disabled={disabled || f.dropped} onChange={(e) => patch([{ key: f.key, enter: e.target.checked }])} />
              : <span className="muted small">comparison only</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SideBySide({ imp, items, editable, patch, head, foot }: {
  imp: StagedImport; items: StagedItem[]; editable: boolean; patch: Patch; head: React.ReactNode; foot: React.ReactNode;
}) {
  const [active, setActive] = useState(0);
  const [edit, setEdit] = useState<string | null>(null);
  const [images, setImages] = useState<Record<number, string>>({});
  const listRef = useRef<HTMLDivElement>(null);
  const pageRefs = useRef<Record<number, HTMLDivElement | null>>({});
  const pages = useMemo(() => imp.page_images, [imp.id, imp.page_images.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const cur = items[active];
  const next = () => setActive((a) => Math.min(a + 1, items.length - 1));
  // the cursor moves on at once; what is ticked while a request is on its way goes together with the next one
  const waiting = useRef<Change[]>([]);
  const sending = useRef(false);
  const send = async (change: Change) => {
    next();
    waiting.current.push(change);
    if (sending.current) return;
    sending.current = true;
    while (waiting.current.length) await patch(waiting.current.splice(0));
    sending.current = false;
  };

  useEffect(() => {
    let alive = true;
    const urls: string[] = [];
    pages.forEach((p) => imageUrl(p.url).then((u) => {
      urls.push(u);
      if (alive) setImages((m) => ({ ...m, [p.page]: u }));
    }).catch(() => undefined));
    return () => { alive = false; urls.forEach((u) => URL.revokeObjectURL(u)); };
  }, [pages]);

  useEffect(() => {
    listRef.current?.querySelector(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" });
    if (cur?.page) pageRefs.current[cur.page]?.querySelector(".hl:not(.dim)")?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [active, cur?.page]);

  const onKey = async (e: React.KeyboardEvent) => {
    if (!cur || !editable) return;
    if (edit !== null) {
      if (e.key === "Escape") { e.preventDefault(); setEdit(null); listRef.current?.focus(); }
      else if (e.key === "Enter") {
        e.preventDefault();
        if (await patch([{ key: cur.key, value: edit, accepted: true, dropped: false }])) { setEdit(null); next(); listRef.current?.focus(); }
      }
      return;
    }
    if (e.key === "ArrowDown") { e.preventDefault(); next(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Delete") { e.preventDefault(); send(toggleDrop(cur)); }
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (e.key === "Enter" && cur.accepted && !cur.dropped) next();
      else send(e.key === "Enter" ? { key: cur.key, accepted: true, dropped: false } : toggleSelect(cur));
    } else if (e.key === "F2" || (e.key.length === 1 && !e.ctrlKey && !e.metaKey && cur.kind !== "json")) {
      e.preventDefault();
      setEdit(e.key === "F2" ? cur.value : e.key);
    }
  };

  return (
    <div className="review">
      <div className="pdf-pane">
        {pages.length === 0 && <div className="muted">No page image (the PDF could not be shown).</div>}
        {pages.map((p) => (
          <div key={p.page} className="pdf-page" ref={(el) => { pageRefs.current[p.page] = el; }} style={{ maxWidth: p.width * p.scale }}>
            {images[p.page] ? <img src={images[p.page]} alt={`Page ${p.page}`} /> : <div style={{ aspectRatio: `${p.width}/${p.height}` }} />}
            {items.filter((f) => f.page === p.page && f.bbox).map((f) => <div key={f.key} className={`hl${cur?.key === f.key ? "" : " dim"}`} style={box(f, p.width, p.height)} />)}
          </div>
        ))}
      </div>
      <div className="fields-pane">
        {head}
        <div className="fields-list" ref={listRef} tabIndex={0} onKeyDown={onKey} autoFocus>
          {items.map((f, i) => (
            <div key={f.key} data-i={i} className={`frow${i === active ? " active" : ""}${f.dropped ? " dropped" : ""}`} onMouseDown={() => setActive(i)}>
              <span className={`tick${f.accepted && !f.dropped ? " on" : ""}`} onMouseDown={(e) => { e.stopPropagation(); setActive(i); if (editable) patch([toggleSelect(f)]); }}>
                {f.accepted && !f.dropped ? "✓" : ""}</span>
              <span className="lbl" title={`${f.label}\nread: "${f.extracted_text}" (${f.method})`}>{f.label}
                {f.corrected && <span className="badge teal" style={{ marginLeft: 4 }}>corrected</span>}</span>
              {edit !== null && i === active ? <input className="input" autoFocus value={edit} onChange={(e) => setEdit(e.target.value)} />
                : <span className={`val${f.kind === "amount" ? " num" : ""}`}>{display(f)}</span>}
              <span className={`conf ${confClass(f.confidence)}`}>{Math.round(Number(f.confidence) * 100)}%</span>
              <button className="del" tabIndex={-1} disabled={!editable} title={f.dropped ? "Use this figure after all" : "Leave this figure out (Del)"} aria-label={`${f.dropped ? "Use" : "Leave out"} ${f.label}`}
                      onMouseDown={(e) => { e.stopPropagation(); setActive(i); patch([toggleDrop(f)]); }}>{f.dropped ? "↺" : "✕"}</button>
            </div>
          ))}
        </div>
        {foot}
      </div>
    </div>
  );
}

function box(f: StagedItem, w: number, h: number): React.CSSProperties {
  const [x0, top, x1, bottom] = f.bbox!;
  const pad = 2;
  return { left: `${((x0 - pad) / w) * 100}%`, top: `${((top - pad) / h) * 100}%`,
           width: `${((x1 - x0 + 2 * pad) / w) * 100}%`, height: `${((bottom - top + 2 * pad) / h) * 100}%` };
}

function display(f: StagedItem): string {
  if (f.kind === "amount") return f.value === "" ? "-" : inr(f.value, { paise: true });
  if (f.kind === "regime") return f.value === "old" ? "Old (opted out)" : f.value === "new" ? "New (115BAC)" : "-";
  return f.value || "-";
}

function confClass(c: string) {
  const n = Number(c);
  return n >= 0.9 ? "high" : n >= 0.7 ? "mid" : "low";
}

function PasswordBox({ id, onDone }: { id: number; onDone: (f: StagedImport) => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  return (
    <div className="row">
      <input className="input grow" type="password" autoComplete="off" placeholder="Password of the file" value={pw} onChange={(e) => setPw(e.target.value)} />
      <button className="btn" disabled={!pw} onClick={async () => {
        try { onDone(await api.importPassword(id, pw)); setErr(""); } catch (e) { setErr(errorText(e)); }
      }}>Open</button>
      {err && <span className="small" style={{ color: "var(--err)" }}>{err}</span>}
    </div>
  );
}

function ClientPicker({ id, onDone }: { id: number; onDone: (f: StagedImport) => void }) {
  const clients = useQuery({ queryKey: ["clients", ""], queryFn: () => api.clients() });
  const [cid, setCid] = useState("");
  const [err, setErr] = useState("");
  return (
    <div className="row" style={{ flexWrap: "wrap" }}>
      <select className="select grow" aria-label="Client" value={cid} onChange={(e) => setCid(e.target.value)}>
        <option value="">Choose the client…</option>
        {clients.data?.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.pan})</option>)}
      </select>
      <button className="btn" disabled={!cid} onClick={async () => {
        try { onDone(await api.patchImport(id, { client_id: Number(cid) })); setErr(""); } catch (e) { setErr(errorText(e)); }
      }}>Use</button>
      {err && <div className="alert err" style={{ width: "100%" }}>{err}</div>}
    </div>
  );
}
