// ITR Info: what the form asks and the computation does not hold. The questions come from the server, from its table for the
// year and the form, so nothing about a particular year or form is written here.
// Each answer is saved as soon as the field is left. Until someone answers, a field shows what the client master says.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { errorText, inr } from "../format";
import type { InfoAnswer, InfoColumn, InfoField, ItrInfo as Info } from "../types";

type Rows = Record<string, unknown>[];

export default function ItrInfo() {
  const id = Number(useParams().id);
  const qc = useQueryClient();
  const [at] = useSearchParams(); // ?at=banks&index=0&field=ifsc: where an error or a warning led to
  const q = useQuery({ queryKey: ["itr-info", id], queryFn: () => api.itrInfo(id), gcTime: 0 });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(0);
  const [moved, setMoved] = useState("");
  const page = useRef<HTMLDivElement>(null);
  const wanted = useRef(at.get("at"));

  useEffect(() => {
    if (!q.data || !wanted.current || !page.current) return;
    const key = CSS.escape(wanted.current);
    const row = at.get("index") !== null ? `[data-row="${Number(at.get("index"))}"] ` : "";
    const box = page.current.querySelector<HTMLElement>(`[data-key="${key}"]`);
    wanted.current = null;
    if (!box) return;
    const target = (at.get("field") && box.querySelector<HTMLElement>(`${row}[name="${CSS.escape(at.get("field")!)}"]`)) || box.querySelector<HTMLElement>("input, select, button");
    box.classList.add("asked-for");
    target?.focus({ preventScroll: true });
    box.scrollIntoView({ block: "center" });
  }, [q.data, at]);

  const save = async (f: InfoField, value: InfoAnswer) => {
    const form = q.data!.form;
    setSaving((n) => n + 1);
    try {
      const p = await api.saveItrInfo(id, { [f.key]: value });
      setErrors(({ [f.key]: _, ...rest }) => rest);
      setMoved(p.form !== form ? `This return now goes on ${p.form}${f.rules_out.includes(form) ? `: "${f.label}" is Yes` : ""}. The questions below are those of ${p.form}.` : "");
      qc.setQueryData(["itr-info", id], p);
      qc.removeQueries({ queryKey: ["sheet", id] }); // its checks and the form depend on these answers
    } catch (e) {
      setErrors((x) => ({ ...x, [f.key]: errorText(e) }));
    } finally { setSaving((n) => n - 1); }
  };

  const confirm = async () => {
    setSaving((n) => n + 1);
    try { qc.setQueryData(["itr-info", id], await api.confirmCarried(id)); qc.removeQueries({ queryKey: ["sheet", id] }); setMoved(""); } catch (e) { setMoved(errorText(e)); } finally { setSaving((n) => n - 1); }
  };

  if (!q.data) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const info = q.data;
  const answer = answersOf(info);
  const shows = (f: InfoField) => !f.shown_if || (f.shown_if.startsWith("!") ? answer[f.shown_if.slice(1)] !== true : answer[f.shown_if] === true);

  return (
    <div className="info-page stack" ref={page}>
      <div className="row">
        <div className="grow">
          <h1>ITR Info <span className="muted" style={{ fontWeight: 400 }}>{info.form} {info.title && `(${info.title})`} · AY {info.ay}</span></h1>
          {info.scope_line && <div className="muted small">{info.scope_line}</div>}
        </div>
        <span className={`saving${saving ? " on" : ""}`} role="status">{saving ? "Saving…" : info.locked ? "Filed: nothing can be changed" : "Answers are saved as you leave each field"}</span>
        <Link className="btn primary" to={`/computations/${id}`}>Back to the computation</Link>
      </div>
      {moved && <div className="alert warn" role="status">{moved}</div>}
      {info.carried && (
        <div className="alert warn row">
          <span className="grow">{info.carried.keys.length === 1 ? "One answer comes" : `${info.carried.keys.length} answers come`} from A.Y. {info.carried.ay}. They hold for one year only: ask the client, change what is different, then confirm.</span>
          {!info.locked && <button className="btn sm primary" onClick={confirm}>The client confirmed them</button>}
        </div>
      )}
      {info.groups.map((g) => (
        <section key={g.title} className="card">
          <h2>{g.title}</h2>
          {g.sections.map((s) => {
            const fields = s.fields.filter(shows);
            if (!fields.length) return null;
            const plain = fields.filter((f) => f.kind !== "bool" && f.kind !== "rows");
            const rest = fields.filter((f) => f.kind === "bool" || f.kind === "rows");
            // what a question asks for once it is answered Yes stands right under it
            const under = (f: InfoField) => plain.filter((x) => x.shown_if.replace("!", "") === f.key);
            const loose = plain.filter((x) => !rest.some((r) => under(r).includes(x)));
            const box = (f: InfoField) => <Question key={f.key} f={f} error={errors[f.key]} onSave={(v) => save(f, v)} />;
            return (
              <div key={s.title} className="info-section">
                {s.title && <h3>{s.title}</h3>}
                {loose.length > 0 && <div className="grid-3">{loose.map(box)}</div>}
                {rest.map((f) => <div key={f.key}>{box(f)}{under(f).length > 0 && <div className="grid-3 info-under">{under(f).map(box)}</div>}</div>)}
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}

const answersOf = (p: Info) => Object.fromEntries(p.groups.flatMap((g) => g.sections.flatMap((s) => s.fields.map((f) => [f.key, f.value]))));

function Question({ f, error, onSave }: { f: InfoField; error?: string; onSave: (v: InfoAnswer) => void }) {
  const [text, setText] = useState(String(f.value ?? ""));
  useEffect(() => { setText(String(f.value ?? "")); }, [f.value]);
  const off = f.locked;
  const note = [f.help, f.from_client && f.kind !== "shown" ? "From the client master" : "", f.locked && f.rules_out.length ? "Decides the form: move the computation back to draft to change it" : ""].filter(Boolean).join(". ");
  const below = <>{error && <em className="small info-error" role="alert">{error}</em>}{note && <em className="small">{note}</em>}</>;
  const label = <span>{f.label}{f.required && <b className="must" title="The return needs this"> *</b>}</span>;

  if (f.kind === "bool") {
    return (
      <div className="info-yesno" data-key={f.key} role="radiogroup" aria-label={f.label}>
        <div className="grow">{f.label}{f.value === null || f.value === undefined ? <span className="badge warn">not answered</span> : f.value && f.rules_out.length ? <span className="badge err">rules out {f.rules_out.join(", ")}</span> : null}{f.from_ay && <span className="badge warn">from A.Y. {f.from_ay}</span>}
          <div className="muted small">{below}</div></div>
        {([true, false] as const).map((v) => (
          <label key={String(v)} className="row"><input type="radio" name={f.key} disabled={off} checked={f.value === v} onChange={() => onSave(v)} />{v ? "Yes" : "No"}</label>
        ))}
      </div>
    );
  }
  if (f.kind === "rows") return <div className="info-rows" data-key={f.key}><div className="info-rows-head">{label}</div><RowsInput f={f} onSave={onSave} />{below}</div>;
  if (f.kind === "shown") return <div className="field-shown" data-key={f.key}><span>{f.label}</span><b>{text || "-"}</b>{below}</div>;
  const leave = () => { const v = f.kind === "amount" ? text.replace(/[,₹\s]/g, "") : text.trim(); if (v !== String(f.value ?? "")) onSave(v); };
  return (
    <label className="field" data-key={f.key}>{label}
      {f.kind === "select" ? (
        <select className="select" name={f.key} disabled={off} value={text} onChange={(e) => { setText(e.target.value); onSave(e.target.value); }}>
          <option value="">Select…</option>
          {(f.options as [string, string][]).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      ) : (
        <input className={`input${f.kind === "amount" ? " num" : ""}`} name={f.key} type={f.kind === "date" ? "date" : "text"} disabled={off} inputMode={f.kind === "amount" ? "decimal" : undefined}
               value={f.kind === "amount" && text === String(f.value ?? "") ? inr(text) : text} onChange={(e) => setText(e.target.value)} onBlur={leave}
               onKeyDown={(e) => e.key === "Enter" && leave()} />
      )}{below}
    </label>
  );
}

/** A small table of answers: bank accounts, other forms filed. A new row is kept here until something is written in it. */
function RowsInput({ f, onSave }: { f: InfoField; onSave: (v: Rows) => void }) {
  const columns = f.options as InfoColumn[];
  const [rows, setRows] = useState<Rows>((f.value as Rows) ?? []);
  const box = useRef<HTMLTableSectionElement>(null);
  const saved = JSON.stringify(f.value ?? []);
  useEffect(() => { setRows((mine) => (box.current?.contains(document.activeElement) ? mine : JSON.parse(saved))); }, [saved]);
  const set = (ri: number, key: string, v: unknown) => rows.map((r, i) => (i === ri ? { ...r, [key]: v } : r));
  const send = (next: Rows) => { setRows(next); onSave(next); };
  const blank = () => Object.fromEntries(columns.map(([k, , type, options]) => [k, type === "bool" ? !rows.length : type === "select" ? options?.[0]?.[0] ?? "" : ""]));
  return (
    <div>
      <table className="sched-table">
        <thead><tr>{columns.map(([k, l]) => <th key={k}>{l}</th>)}<th style={{ width: 30 }} /></tr></thead>
        <tbody ref={box}>
          {rows.map((r, ri) => (
            <tr key={ri} data-row={ri}>
              {columns.map(([k, l, type, options]) => (
                <td key={k}>
                  {type === "select" ? (
                    <select name={k} aria-label={l} disabled={f.locked} value={String(r[k] ?? "")} onChange={(e) => send(set(ri, k, e.target.value))}>{options?.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
                  ) : type === "bool" ? (
                    <input name={k} aria-label={l} type="checkbox" style={{ width: "auto" }} disabled={f.locked} checked={!!r[k]} onChange={(e) => send(set(ri, k, e.target.checked))} />
                  ) : (
                    <input name={k} aria-label={l} type={type === "date" ? "date" : "text"} disabled={f.locked} value={String(r[k] ?? "")}
                           onChange={(e) => setRows(set(ri, k, e.target.value))} onBlur={() => JSON.stringify(rows) !== saved && onSave(rows)} />
                  )}
                </td>
              ))}
              <td>{!f.locked && <button className="btn sm ghost danger" title="Remove row" aria-label={`Remove row ${ri + 1}`} onClick={() => send(rows.filter((_, i) => i !== ri))}>✕</button>}</td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan={columns.length + 1} className="muted small">None entered.</td></tr>}
        </tbody>
      </table>
      {!f.locked && <button className="btn sm" style={{ marginTop: 6 }} onClick={() => {
        setRows([...rows, blank()]);
        setTimeout(() => box.current?.querySelector<HTMLElement>(`[data-row="${rows.length}"] input`)?.focus(), 0);
      }}>Add row</button>}
    </div>
  );
}
