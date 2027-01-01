// The page behind an invitation: the person chooses a password, then logs in. No login is needed for this page.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import "./accounting.css";
import { Busy, Empty, why } from "./ui";

async function call<T>(token: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api/accounting/invite/${encodeURIComponent(token)}`, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined), d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail ?? "This link does not work.");
  return d as T;
}
export default function Invite() {
  const { token = "" } = useParams(), q = useQuery({ queryKey: ["ac-invite", token], retry: false, queryFn: () => call<{ name: string; username: string; firm: string }>(token) });
  const [a, setA] = useState(""), [b, setB] = useState(""), [bad, setBad] = useState(""), [done, setDone] = useState(false), [busy, setBusy] = useState(false);
  const send = async (e: React.FormEvent) => { e.preventDefault(); setBusy(true); setBad(""); try { await call(token, { password: a, again: b }); setDone(true); } catch (x) { setBad(why(x)); } setBusy(false); };
  return <div className="ac" style={{ minHeight: "100vh", background: "var(--bg)" }}>
    {q.error ? <Empty t="This link does not work" p={why(q.error)} /> : !q.data ? <Busy on /> : <div className="invite"><h1>{done ? "Your password is saved" : `Welcome, ${q.data.name}`}</h1>
      {done ? <><p>Your user name is <b>{q.data.username}</b>.</p><Link className="btn main" to="/login">Log in</Link></> : <form onSubmit={send}><p>{q.data.firm} has made a login for you. Your user name is <b>{q.data.username}</b>. Choose your password.</p>
        <label>Password<input className="in" type="password" autoComplete="new-password" autoFocus value={a} onChange={(e) => setA(e.target.value)} /></label><label>The password again<input className="in" type="password" autoComplete="new-password" value={b} onChange={(e) => setB(e.target.value)} /></label>
        {bad && <div className="warn bad" role="alert">{bad}</div>}<button className="btn main" disabled={busy || !a || !b}>Save the password</button></form>}</div>}
  </div>;
}
