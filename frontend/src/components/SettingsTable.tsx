// The settings at one scope. Each row says what holds and, where nothing is set here, from which broader scope it comes.
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { errorText } from "../format";
import type { SettingRow, Settings, SettingScope, SheetPayload } from "../types";

const AS_BROADER = "-"; // "" is a value of its own: "ask each time"

export default function SettingsTable({ scope, client, computation, locked, onSheet }: {
  scope: SettingScope; client?: number; computation?: number; locked?: boolean; onSheet?: (p: SheetPayload) => void;
}) {
  const qc = useQueryClient();
  const of = { ...(client ? { client } : {}), ...(computation ? { computation } : {}) };
  const key = ["settings", scope, client ?? computation ?? 0];
  const q = useQuery({ queryKey: key, queryFn: () => api.settings(scope, of) });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  if (!q.data) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;

  const save = async (r: SettingRow, value: string | null) => {
    setBusy(r.key); setError("");
    try {
      const { sheet, ...now } = await api.putSetting(scope, of, r.key, value);
      qc.invalidateQueries({ queryKey: ["settings"] }); // the narrower scopes read this one
      qc.setQueryData<Settings>(key, now);
      if (sheet) onSheet?.(sheet); else qc.removeQueries({ queryKey: ["sheet"] });
    } catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  return <SettingRows data={q.data} can={q.data.can_change && !locked} busy={busy} error={error} onSave={save} />;
}

/** A setting that is a number. Left blank, the broader scope holds. */
function Amount({ r, can, busy, onSave }: { r: SettingRow; can: boolean; busy: boolean; onSave: (r: SettingRow, value: string | null) => void }) {
  const held = r.own ?? (r.inherited ? "" : r.value);
  const [text, setText] = useState(held);
  useEffect(() => setText(held), [held, r]);
  const send = () => { const v = text.trim(); if (v !== held) { if (!v && !r.inherited) setText(held); else onSave(r, v || null); } };
  return <input className="input num" style={{ width: 130 }} name={r.key} aria-label={r.label} inputMode="decimal" disabled={!can} aria-busy={busy} placeholder={r.inherited ? `Not set: ${r.inherited.value_label}` : ""} value={text} onChange={(e) => setText(e.target.value)} onBlur={send} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); send(); } }} />;
}

/** The rows themselves, wherever they are from. onSave gets null when the broader scope is to hold again. */
export function SettingRows({ data, can, busy, error, onSave }: { data: Settings; can: boolean; busy: string; error: string; onSave: (r: SettingRow, value: string | null) => void }) {
  return (
    <div className="stack">
      <table className="list settings">
        <thead><tr><th>Setting</th><th style={{ width: 330 }}>Here</th><th>What holds</th></tr></thead>
        <tbody>
          {data.rows.map((r) => (
            <tr key={r.key}>
              <td><b>{r.label}</b>{r.help && <div className="muted small">{r.help}</div>}</td>
              <td>{r.kind === "amount" ? <Amount r={r} can={can} busy={busy === r.key} onSave={onSave} /> : <select className="select" style={{ width: "100%" }} name={r.key} aria-label={r.label} disabled={!can} aria-busy={busy === r.key} value={r.own ?? (r.inherited ? AS_BROADER : r.value)} onChange={(e) => onSave(r, e.target.value === AS_BROADER ? null : e.target.value)}>
                {r.inherited && <option value={AS_BROADER}>Not set here: {r.inherited.value_label}</option>}
                {r.options?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>}</td>
              <td>{r.value_label} <span className={`badge${r.differs ? " warn" : ""}`}>{r.scope_label}</span>{r.differs && <div className="muted small">The firm has: {r.firm_value_label}</div>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!data.can_change && <div className="muted small">{data.scope === "installation" ? "Only the administrator of this installation changes these." : "Only a reviewer or a partner changes these."}</div>}
      {error && <div className="alert err" role="alert">{error}</div>}
    </div>
  );
}
