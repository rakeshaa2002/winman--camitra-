// Set up the books of a client (K1): three steps, then what comes first.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { http } from "../api";
import { token, type Answer, type Frame, type Here, type WinField } from "./api";
import "./accounting.css";
import { question, Switch, WinControl } from "./run";
import { Busy, Empty, Ic, Overlays, Pick, toast, why } from "./ui";

type Field = WinField & { of?: string };
interface Draw { steps: string[]; today: string; clients: [string, string, string][]; client: string; name?: string; pan?: string; fields: [Field[], Field[]]; modules: [string, boolean, string][] }
interface Made extends Answer { client: number; name: string; first: [string, string, string, string][] }

export default function SetUp() {
  const nav = useNavigate(), cache = useQueryClient(), [at, setAt] = useSearchParams(), client = at.get("client") ?? "", [made, setMade] = useState<Made | null>(null);
  const q = useQuery({ queryKey: ["ac", "new", client], queryFn: () => http.get<Draw>(`/accounting/new${client ? `?client=${client}` : ""}`), placeholderData: (o) => o, retry: false, enabled: !made }), d = q.data;
  const [n, setN] = useState(0), [v, setV] = useState<Record<string, unknown>>({}), [text, setText] = useState<Record<string, string>>({}), [on, setOn] = useState<string[]>([]), [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!d || d.client !== client || made) return;
    const all = d.fields.flat();
    setV(Object.fromEntries(all.map((f) => [f.key, f.v ?? ""]))); setText(Object.fromEntries(all.map((f) => [f.key, f.text ?? String(f.v ?? "")])));
    setOn(d.modules.filter((m) => m[1]).map((m) => m[0])); setN(0);
  }, [d, client, made]);
  const here = { client: 0, frame: { today: d?.today ?? "" } as Frame, go: (to: string) => nav(to), toast, fresh: () => undefined } as unknown as Here;
  const shown = (f: Field): boolean => !f.of || ((f.of === "composition" ? !!v.composition && v.gst === "Yes" : v[f.of] === "Yes"));
  const check = (to: number) => {
    for (let i = n; i < to; i++) {
      const empty = (d?.fields[i] ?? []).find((f) => f.must && shown(f) && !String(v[f.key] ?? "").trim());
      if (!client) { toast("Choose the client", true); return; }
      if (empty) { setN(i); toast(`${empty.l} must be filled`, true); return; }
    }
    setN(to);
  };
  const send = async (ok: string[] = [], tk = token()): Promise<void> => {
    setBusy(true);
    try {
      const a = await http.post<Made>("/accounting/new", { client, v, modules: on, ok, token: tk });
      if (a.ask) question(here, a.ask, (code) => void send([...ok, code], tk), () => undefined);
      else { setMade(a); setTimeout(() => void cache.invalidateQueries({ queryKey: ["ac"] }), 50); if (a.toast) toast(a.toast); }
    } catch (e) { toast(why(e), true); } finally { setBusy(false); }
  };
  const head = (t: string) => <div className="ph"><h1>{t}</h1><div className="grow" /><button type="button" className="ib" aria-label="Close" onClick={() => nav("/accounting")}><Ic n="x" /></button></div>;
  if (made) return <div className="ac firm">{head(`The books of ${made.name} are ready`)}<Overlays /><div className="pad" style={{ maxWidth: 820, margin: "auto" }}>
    <h2>First steps</h2>
    <table className="t"><tbody>{made.first.map(([t, note, go, done]) => <tr key={t} className="go" tabIndex={0} onClick={() => nav(`/accounting/${made.client}/${go}`)} onKeyDown={(e) => e.key === "Enter" && nav(`/accounting/${made.client}/${go}`)}><td style={{ width: 30 }}>{done && <Ic n="check" />}</td><td><b>{t}</b><br /><span className="grey">{note}</span></td><td className="r"><span className="link">Open</span></td></tr>)}</tbody></table>
    <p><button type="button" className="btn main" onClick={() => nav(`/accounting/${made.client}/home`)}>Open the books</button></p></div></div>;
  return <div className="ac firm">{head("Set up the books of a client")}<Overlays /><Busy on={busy || q.isFetching} />
    {q.error ? <Empty t="The books cannot be set up" p={why(q.error)}><button type="button" className="btn" onClick={() => setAt({})}>Choose another client</button></Empty> : d && <div className="pad" style={{ maxWidth: 820, margin: "auto" }}>
      <div className="steps">{d.steps.map((s, i) => <span key={s} className={i === n ? "on" : ""} aria-current={i === n ? "step" : undefined}><i>{i + 1}</i>{s}</span>)}</div>
      {n === 0 && <><div className="f must" style={{ marginBottom: 9 }}><label>Client*</label><div><Pick label="Client" ph="Choose from the clients of the firm" text={d.clients.find((c) => c[0] === client)?.[1] ?? ""} v={client} opts={d.clients} take={(x) => setAt(x ? { client: x } : {}, { replace: true })} /><small>{d.clients.length ? "Name, GSTIN, PAN and address come from the client record" : "Every client of the firm has books already, or there is no client yet"}</small></div></div>
        {d.client && <div className="f" style={{ marginBottom: 9 }}><label>PAN</label><div className="show">{d.pan || "-"}</div></div>}</>}
      {n < 2 && d.client && d.fields[n].filter(shown).map((f) => <div key={f.key} className={`f ${f.must ? "must" : ""}`} style={{ marginBottom: 9 }}><label>{f.k === "tick" ? "" : f.l}{f.must ? "*" : ""}</label><div><WinControl f={f} v={v[f.key]} text={text[f.key] ?? ""} set={(x, t) => { setV((o) => ({ ...o, [f.key]: x })); if (t !== undefined) setText((o) => ({ ...o, [f.key]: t })); }} here={here} /></div></div>)}
      {n === 2 && <table className="t tight"><tbody>{d.modules.map(([m, , note]) => <tr key={m}><td style={{ width: 60 }}><Switch on={on.includes(m)} label={m} set={() => setOn((o) => (o.includes(m) ? o.filter((x) => x !== m) : [...o, m]))} /></td><td><b style={{ fontWeight: 500 }}>{m}</b></td><td className="grey">{note}</td></tr>)}</tbody></table>}
      <div style={{ display: "flex", gap: 9, marginTop: 18 }}>{n > 0 && <button type="button" className="btn" onClick={() => setN(n - 1)}>Previous</button>}{n < 2 ? <button type="button" className="btn main" onClick={() => check(n + 1)}>Next</button> : <button type="button" className="btn main" disabled={busy} onClick={() => void send()}>Set up the books</button>}</div>
      {n === 2 && <p className="note">Each of these can be switched on or off later in Settings.</p>}
    </div>}
  </div>;
}
