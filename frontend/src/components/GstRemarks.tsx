// Footnotes / Pending issues of a period: what somebody wrote beside the return, in the same window as every table. One empty
// row stands at the end of each block, and a line is saved when it is left. A pending issue is cleared, not deleted: who
// cleared it and when is written by the server.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dmyTime, errorText } from "../format";
import { gst } from "../gstApi";
import type { Remark, Remarks } from "../gstApi";
import { RowMenu, cut } from "./CellGrid";
import { Help, asSaid, useBackKeys } from "./GstToolbar";
import GstWindow, { Tool, ToolMenu, useAsk } from "./GstWindow";

type Kind = Remark["kind"];
const BLOCKS = [{ kind: "FOOTNOTE", of: "footnotes", one: "footnote" }, { kind: "PENDING", of: "pending", one: "pending issue" }] as const;
const KEYS: [string, string][] = [["Enter", "save the line, on to the next row"], ["Shift+Enter", "a new line in the same row"], ["↑ ↓", "the row above, the row below"], ["Space on the box", "cleared, or open again"], ["Ctrl+V", "several lines at once: each becomes a row"], ["Ctrl+Z, Ctrl+Y", "undo, and do it again"], ["F12 or Esc", "save and close"]];
const HOW = ["Tick an issue when it is settled. Who ticked it and when is kept with it. Without the tick it is open again.", "A cleared issue stays on record: it is changed or deleted only after its tick is taken off.", "Undo goes back to the moment this window was opened."];

interface Draft { key: number; text: string }
interface Step { said: string; back: () => Promise<Remarks>; again: () => Promise<Remarks> }

export default function GstRemarks({ reg, on, type, found = [], onClose }: { reg: number; on: string; type: string; /** what the software itself has to say */ found?: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const key = ["gst-remarks", reg, on, type];
  const q = useQuery({ queryKey: key, queryFn: () => gst.remarks(reg, on, type), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false });
  const box = useRef<HTMLDivElement>(null);
  const count = useRef(2);
  const line = useRef<Promise<boolean>>(Promise.resolve(true));
  const [drafts, setDrafts] = useState<Record<Kind, Draft[]>>({ FOOTNOTE: [{ key: 0, text: "" }], PENDING: [{ key: 1, text: "" }] });
  const [bad, setBad] = useState<{ row: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [help, setHelp] = useState(false);
  const [told, setTold] = useState("");
  const [at, setAt] = useState(""); // the row the cursor is in
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [menu, setMenu] = useState<{ x: number; y: number; sub?: boolean } | null>(null);
  const [done, setDone] = useState<Step[]>([]);
  const [undone, setUndone] = useState<Step[]>([]);
  const { ask, asking } = useAsk();
  const all = q.data ? [...q.data.footnotes, ...q.data.pending] : [];
  const cells = () => [...(box.current?.querySelectorAll<HTMLElement>("textarea[data-note]") ?? [])];
  useEffect(() => { if (q.data) cells().at(-2)?.focus(); }, [!q.data]); // eslint-disable-line react-hooks/exhaustive-deps

  /** One after the other: the number of a line depends on the one before it. */
  const run = (row: string, call: () => Promise<Remarks>, step?: Step) => {
    const next = line.current.then(async () => {
      setBusy(true);
      try { qc.setQueryData(key, await call()); setBad(null); if (step) { setDone((d) => [...d, step]); setUndone([]); } return true; }
      catch (e) { setBad({ row, text: errorText(e) }); return false; } finally { setBusy(false); }
    });
    line.current = next;
    return next;
  };
  const settled = async () => { (document.activeElement as HTMLElement | null)?.blur?.(); await new Promise((r) => setTimeout(r, 0)); return line.current; };

  const add = async (kind: Kind, draft: Draft) => {
    const text = draft.text.trim();
    if (!text) return true;
    const it = { id: 0 }, b = BLOCKS.find((x) => x.kind === kind)!;
    const write = async () => { const now = await gst.addRemark(reg, on, type, kind, text); it.id = now[b.of].at(-1)!.id; return now; };
    const ok = await run(`new-${draft.key}`, write, { said: `new ${b.one}`, back: () => gst.dropRemark(it.id), again: write });
    if (ok) setDrafts((d) => ({ ...d, [kind]: d[kind].filter((x) => x.key !== draft.key) }));
    return ok;
  };
  const change = (r: Remark, text: string) => { if (text.trim() !== r.text) run(`r-${r.id}`, () => gst.changeRemark(r.id, { text }), { said: `the text of ${name(r)}`, back: () => gst.changeRemark(r.id, { text: r.text }), again: () => gst.changeRemark(r.id, { text }) }); };
  const clear = (r: Remark, yes: boolean) => run(`r-${r.id}`, () => gst.changeRemark(r.id, { cleared: yes }), { said: `${name(r)} ${yes ? "cleared" : "opened again"}`, back: () => gst.changeRemark(r.id, { cleared: !yes }), again: () => gst.changeRemark(r.id, { cleared: yes }) });
  const type_ = (kind: Kind, draft: Draft, text: string) => setDrafts((d) => { // something in the last row: a new empty one comes under it
    const rows = d[kind].map((x) => (x.key === draft.key ? { ...x, text } : x));
    return { ...d, [kind]: rows.at(-1)!.text ? [...rows, { key: count.current++, text: "" }] : rows };
  });
  const paste = async (kind: Kind, texts: string[]) => {
    let n = 0;
    for (const text of texts.filter((t) => t.trim())) { if (!(await add(kind, { key: -1, text }))) break; n++; }
    setTold(n ? `${n} row${n === 1 ? "" : "s"} added.` : "There was nothing to add.");
  };
  const current = (): Kind => (at.startsWith("new-") ? (drafts.PENDING.some((x) => `new-${x.key}` === at) ? "PENDING" : "FOOTNOTE") : all.find((r) => `r-${r.id}` === at)?.kind ?? "FOOTNOTE");
  const fromClipboard = async () => {
    const text = await navigator.clipboard?.readText().catch(() => "");
    if (text) await paste(current(), cut(text).map((l) => l.join(" ").trim())); else setTold("The browser does not give the copied rows by itself. Click the empty row and press Ctrl+V.");
  };
  const target = () => (picked.size ? all.filter((r) => picked.has(r.id)) : all.filter((r) => `r-${r.id}` === at));
  const remove = async (rows: Remark[], asked = true) => {
    if (!rows.length || asked && !(await ask("Do you want to delete the selected rows?", rows.map((r) => `${r.number}. ${r.text}`).join("\n").slice(0, 300)))) return;
    for (const r of rows) {
      const it = { id: r.id };
      const again = async () => { const now = await gst.addRemark(reg, on, type, r.kind, r.text); it.id = now[BLOCKS.find((b) => b.kind === r.kind)!.of].at(-1)!.id; return now; };
      if (!(await run(`r-${r.id}`, () => gst.dropRemark(it.id), { said: `${name(r)} deleted`, back: again, again: () => gst.dropRemark(it.id) }))) break;
    }
    setPicked(new Set());
  };
  const back = async (redo: boolean) => {
    await settled();
    const [from, to] = redo ? [undone, setDone] as const : [done, setUndone] as const, step = from.at(-1);
    if (!step || !(await run("", redo ? step.again : step.back))) return;
    (redo ? setUndone : setDone)((x) => x.slice(0, -1)); to((x) => [...x, step]);
    setTold(`${redo ? "Done again" : "Undone"}: ${asSaid(step.said)}.`);
    box.current?.focus();
  };
  const keys = useBackKeys(back, () => busy);
  const close = async () => { if (await settled()) onClose(); else { line.current = Promise.resolve(true); box.current?.focus(); } };
  const pick = (what: string) => {
    const rows = target(); setMenu(null);
    if (what === "insert") cells().filter((c) => c.dataset.note!.startsWith(current()) && c.dataset.spare).at(-1)?.focus();
    if (what === "copy" || what === "cut") navigator.clipboard?.writeText(rows.map((r) => r.text.replace(/\n/g, " ")).join("\n")).catch(() => setTold("The browser did not let the rows be copied."));
    if (what === "delete" || what === "cut") remove(rows, what === "delete");
    if (what === "paste" || what === "excel-add") fromClipboard();
    if (what === "excel-over") setTold("What is cleared stays on record, so these rows are not overwritten. Delete the lines that are not wanted, then add the new ones.");
  };
  const move = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget, lines = cells(), i = lines.indexOf(el), one = !el.value.includes("\n");
    const to = e.key === "Enter" && !e.shiftKey ? 1 : e.key === "ArrowDown" && (one || el.selectionStart === el.value.length) ? 1 : e.key === "ArrowUp" && (one || el.selectionStart === 0) ? -1 : 0;
    if (!to || e.nativeEvent.isComposing) return;
    e.preventDefault();
    if (lines[i + to]) lines[i + to].focus(); else if (e.key === "Enter") box.current?.querySelector<HTMLElement>(".win-ok")?.focus();
  };
  const said = (row: string) => bad?.row === row && <div className="wrong-text" role="alert">{bad.text}</div>;

  const Rows = (b: (typeof BLOCKS)[number]) => {
    const pending = b.kind === "PENDING", held = q.data![b.of];
    return (
      <table className="notes-table" data-kind={b.kind}>
        <thead><tr><th className="handle" aria-label="Row" />{!pending && <th className="no">Sl.No.</th>}<th>{pending ? "Pending issues" : "Footnotes"}</th>{pending && <th className="by">Cleared by</th>}</tr></thead>
        <tbody>
          {held.map((r) => { const row = `r-${r.id}`; return (
            <tr key={row} data-remark={r.number} className={[at === row ? "on" : "", picked.has(r.id) ? "picked" : "", r.cleared_at ? "cleared" : ""].filter(Boolean).join(" ")} onFocus={() => setAt(row)} onContextMenu={(e) => { e.preventDefault(); setAt(row); setMenu({ x: e.clientX, y: e.clientY }); }}>
              <td className="handle" title={`Written by ${r.by || "?"} on ${dmyTime(r.at)}`} onClick={(e) => setPicked((p) => { const s = new Set(e.ctrlKey || e.metaKey ? p : []); if (p.has(r.id)) s.delete(r.id); else s.add(r.id); return s; })}>{at === row ? "▸" : ""}</td>
              {!pending && <td className="no">{r.number}</td>}
              <td className="say"><textarea rows={1} data-note={`${b.kind}-${r.id}`} aria-label={`${b.one} ${r.number}`} readOnly={!!r.cleared_at} maxLength={1000} defaultValue={r.text} key={r.text} onKeyDown={move} onBlur={(e) => { if (!r.cleared_at) change(r, e.currentTarget.value); }} />{said(row)}</td>
              {pending && <td className="by"><label><input type="checkbox" checked={!!r.cleared_at} disabled={busy} aria-label={`${b.one} ${r.number} is cleared`} onChange={(e) => clear(r, e.target.checked)} />{r.cleared_at ? <span>{r.cleared_by || "?"}, {dmyTime(r.cleared_at)}</span> : at === row && <span className="muted">tick when settled</span>}</label></td>}
            </tr>); })}
          {drafts[b.kind].map((d, i, rows) => { const row = `new-${d.key}`; return (
            <tr key={row} className={at === row ? "on" : ""} onFocus={() => setAt(row)} onContextMenu={(e) => { e.preventDefault(); setAt(row); setMenu({ x: e.clientX, y: e.clientY }); }}>
              <td className="handle">{at === row ? "▸" : i === rows.length - 1 ? "*" : ""}</td>{!pending && <td className="no" />}
              <td className="say"><textarea rows={1} data-note={`${b.kind}-new`} data-spare={i === rows.length - 1 || undefined} aria-label={`New ${b.one}`} maxLength={1000} value={d.text} onKeyDown={move} onChange={(e) => type_(b.kind, d, e.target.value)}
                onBlur={() => add(b.kind, d)} onPaste={(e) => { const lines = cut(e.clipboardData.getData("text")).map((l) => l.join(" ").trim()); if (lines.length > 1) { e.preventDefault(); paste(b.kind, lines); } }} />{said(row)}</td>
              {pending && <td className="by shut" />}
            </tr>); })}
        </tbody>
      </table>
    );
  };
  const file = () => gst.remarksExcel(reg, on, type).catch((e) => setBad({ row: "", text: errorText(e) }));
  const rows = target();
  return (
    <GstWindow ref={box} name="REMARKS" title="Footnotes / Pending issues" sub={q.data?.period} busy={busy} steps={{ undo: done.at(-1)?.said ?? "", redo: undone.at(-1)?.said ?? "" }} onBack={back} helpOpen={help} onHelp={() => setHelp(!help)} help={<Help keys={KEYS} notes={HOW} />}
               notes={["An issue is cleared with its tick. Who cleared it and when stays with it."]} onOk={close} onFocusCapture={keys.onFocusCapture} over={<>{menu && <><div className="overlay clear" onMouseDown={() => setMenu(null)} /><RowMenu {...menu} onSub={(sub) => setMenu({ ...menu, sub })} busy={busy} locked={false} canDelete={rows.length > 0} run={pick} onClose={() => setMenu(null)} /></>}{asking}</>}
               onKeyDown={(e) => { if (menu && e.key === "Escape") { setMenu(null); return true; } return keys.key(e); }}
               tools={q.data && <>
                 <ToolMenu icon="excel" label="Excel" entries={[{ label: "Export data only", go: file, off: all.length ? undefined : "Nothing here yet" }, { label: "Paste from Excel", sub: [{ label: "Overwrite", off: "What is cleared stays on record" }, { label: "Add to existing rows", go: fromClipboard }] }]} />
                 <Tool icon="delete" label="Delete" disabled={busy || !rows.length} title={rows.length ? "Delete the selected rows" : "Click a row first"} onClick={() => remove(rows)} />
               </>}>
      {q.isLoading && <div className="muted">Loading…</div>}
      {q.error && !q.data && <div className="alert err">{errorText(q.error)}</div>}
      {told && <div className="alert info row" role="status"><span className="grow">{told}</span><button type="button" className="btn ghost sm" aria-label="Close this message" onClick={() => setTold("")}>✕</button></div>}
      {bad && !all.some((r) => `r-${r.id}` === bad.row) && !Object.values(drafts).flat().some((d) => `new-${d.key}` === bad.row) && <div className="alert err" role="alert">{bad.text}</div>}
      {q.data && BLOCKS.map((b) => <div key={b.kind}>{Rows(b)}</div>)}
      {found.length > 0 && <section><h3 className="grid-title">Found by the software</h3><ul className="statement-notes">{found.map((x) => <li key={x}>{x}</li>)}</ul><div className="muted small">These go away by themselves when they are put right.</div></section>}
    </GstWindow>
  );
}
const name = (r: Remark) => `${r.kind === "PENDING" ? "pending issue" : "footnote"} ${r.number}`;
