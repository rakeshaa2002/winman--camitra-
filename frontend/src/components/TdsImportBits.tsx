// Small things of the import screens: choosing files, how far a file is, what it would do in one line.
import { useRef, useState } from "react";
import type { Action, ImportHead, Job } from "../tdsImportApi";

export const DOES: Record<Action, string> = { add: "New", change: "Changed", same: "Same", error: "Wrong", skip: "Left out" };
export const TONE: Record<Action, string> = { add: "teal", change: "indigo", same: "", error: "err", skip: "" };
export const count = (n: number, one: string, more = `${one}s`) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : more}`;

/** Files by click or by dropping them. The same files can be chosen again. */
export function FileDrop({ label, hint, accept, busy, onFiles }: { label: string; hint: string; accept: string; busy: boolean; onFiles: (files: File[]) => void }) {
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const take = (list: FileList | null) => { const f = [...(list ?? [])]; if (f.length) onFiles(f); };
  return (
    <div className={`dropzone${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); if (!busy) take(e.dataTransfer.files); }}>
      <button type="button" className="btn primary" disabled={busy} onClick={() => input.current?.click()}>{busy ? "Reading…" : label}</button>
      <input ref={input} type="file" multiple hidden accept={accept} aria-label={label} onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      <div className="small" style={{ marginTop: 8 }}>{hint}</div>
    </div>
  );
}

/** How far the server is with a file. */
export function Progress({ job }: { job: Job | null }) {
  const part = job && job.total > 0 ? Math.min(100, Math.round((job.done / job.total) * 100)) : null;
  return (
    <div className="job-line" role="status"><span>{job?.doing || "Working"}{job && job.total > 0 && `: ${job.done.toLocaleString("en-IN")} of ${job.total.toLocaleString("en-IN")}`}…</span>
      <progress max={100} {...(part === null ? {} : { value: part })} aria-label="Progress" /></div>
  );
}

/** "12 new, 1 changed, 2 wrong" of all tables of a file together. */
export function summed(i: ImportHead): string {
  const sum: Partial<Record<Action, number>> = {};
  Object.values(i.outcome.counts ?? {}).forEach((of) => Object.entries(of ?? {}).forEach(([k, n]) => { sum[k as Action] = (sum[k as Action] ?? 0) + (n ?? 0); }));
  const words: [Action, string][] = [["add", "new"], ["change", "changed"], ["same", "the same"], ["error", "wrong"], ["skip", "left out"]];
  return words.filter(([k]) => sum[k]).map(([k, w]) => `${sum[k]!.toLocaleString("en-IN")} ${w}`).join(", ");
}

export const wrongIn = (i: ImportHead) => Object.values(i.outcome.counts ?? {}).reduce((n, of) => n + (of?.error ?? 0), 0);
export const toSave = (i: ImportHead) => Object.values(i.outcome.counts ?? {}).reduce((n, of) => n + (of?.add ?? 0) + (of?.change ?? 0), 0);

/** Where a file stands, in the words of this screen. */
export function StateOf({ i }: { i: ImportHead }) {
  if (i.status === "reading" || i.job?.state === "RUNNING") return <span className="badge indigo">Working</span>;
  if (i.status === "parsed") return i.outcome.stopped || i.job?.state === "FAILED" ? <span className="badge err">Not saved</span> : <span className="badge warn">To check and save</span>;
  if (i.status === "posted") return <span className="badge ok">Saved</span>;
  if (i.status === "undone") return <span className="badge">Taken back</span>;
  if (i.status === "columns") return <span className="badge warn">Columns to assign</span>;
  if (i.status === "needs_password") return <span className="badge warn">Needs the password</span>;
  if (i.status === "unmatched") return <span className="badge warn">TAN not here yet</span>;
  if (i.status === "refused") return <span className="badge err">Another TAN</span>;
  return <span className="badge err">{i.status_label}</span>;
}
