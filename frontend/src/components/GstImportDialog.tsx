// Getting data into a return. The two groups are named after whose word it is, not after the kind of file: "I have a file" and
// "the portal has it" read the same JSON, and mixing them up leaves a return that differs from what was really filed.
import { useEffect, useState } from "react";
import { ApiError } from "../api";
import { errorText } from "../format";
import { gst } from "../gstApi";
import type { ImportHead, Offer, SignIn } from "../gstApi";

export default function GstImportDialog({ reg, title, offers, notConnected, first, onDone, onClose }: {
  reg: number; title: string; offers: Offer[]; notConnected: string; /** the one that was asked for */ first?: { kind?: string; origin?: string }; onDone: (imp: ImportHead) => void; onClose: () => void;
}) {
  const [at, setAt] = useState(() => Math.max(0, first ? offers.findIndex((o) => (!first.kind || o.kind === first.kind) && (!first.origin || o.origin === first.origin)) : offers.length === 1 ? 0 : -1));
  const [picked, setPicked] = useState(!!first || offers.length === 1);
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fetchFirst, setFetchFirst] = useState("");
  const [signIn, setSignIn] = useState<{ ask: SignIn; imp: ImportHead } | null>(null);
  const o = picked ? offers[at] : undefined;
  const portal = o?.origin === "PORTAL", canAsk = portal && !notConnected;
  const chosen = o ? (o.parts.length ? o.parts.flatMap((p) => (files[p.on] ?? []).map((file) => ({ file, on: p.on }))) : (files.all ?? []).map((file) => ({ file }))) : [];
  const pick = (i: number) => { setAt(i); setPicked(true); setFiles({}); setError(""); setFetchFirst(""); };
  const run = async (call: () => Promise<void>) => {
    setBusy(true); setError(""); setFetchFirst("");
    try { await call(); } catch (e) { if (e instanceof ApiError && e.code === "fetch_first") setFetchFirst(e.message); else setError(errorText(e)); setBusy(false); }
  };
  const typed = !!o?.typed;
  const send = (anyway = false) => run(async () => onDone(await gst.takeIn(reg, o!, chosen, { anyway })));
  const ask = () => run(async () => { const imp = await gst.ask(reg, o!); if (imp.waiting) { setSignIn({ ask: imp.waiting, imp }); setBusy(false); } else onDone(imp); });
  const groups = [...new Set(offers.map((x) => x.group))];
  const fromPortal = offers.findIndex((x) => x.origin === "PORTAL");
  if (signIn) return <SignInDialog ask={signIn.ask} onDone={() => onDone(signIn.imp)} onLater={() => onDone(signIn.imp)} />;
  return (
    <div className="overlay" onMouseDown={onClose}>
      <form className="modal stack" style={{ gap: 14, width: "min(760px, 94vw)" }} role="dialog" aria-label={title} onSubmit={(e) => { e.preventDefault(); if (chosen.length || typed) send(); }} onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <div className="row"><h2 className="grow">{title}</h2><button type="button" className="btn ghost" aria-label="Close" onClick={onClose}>✕</button></div>
        {groups.map((g) => (
          <fieldset key={g} className="offers"><legend>{g}</legend>
            {offers.map((x, i) => x.group === g && (
              <label key={`${x.kind}${x.origin}`} className={`offer${picked && i === at ? " on" : ""}`}><input type="radio" name="offer" autoFocus={i === (picked ? at : 0)} checked={picked && i === at} onChange={() => pick(i)} /><span><b>{x.label}</b><span className="muted small">{x.hint}</span></span></label>
            ))}
          </fieldset>
        ))}
        {o && !typed && <div className="stack">
          {portal && notConnected && <div className="alert info" title={notConnected}>The portal is not connected yet. Download the file there and choose it here.</div>}
          {canAsk && <div className="row"><button type="button" className="btn primary" disabled={busy} onClick={ask}>{busy ? "Asking…" : "Fetch it from the portal"}</button><span className="muted small">or choose the file, if it is downloaded already:</span></div>}
          {o.parts.length > 0 ? <div className="grid-2">{o.parts.map((p) => <FileField key={`${o.kind}${p.on}`} label={p.label} name={p.on} accept={o.accept} onFiles={(f) => setFiles((s) => ({ ...s, [p.on]: f }))} />)}</div>
            : <FileField key={o.kind + o.origin} label={o.several ? "Files" : "File"} name="files" accept={o.accept} several={o.several} onFiles={(f) => setFiles({ all: f })} />}
          {o.parts.length > 0 && chosen.length > 0 && chosen.length < o.parts.length && <div className="muted small">The quarters without a file can be added later.</div>}
        </div>}
        {fetchFirst && <div className="alert warn stack" role="alert"><span>{fetchFirst}</span><span className="row">{fromPortal >= 0 && <button type="button" className="btn sm primary" onClick={() => pick(fromPortal)}>Fetch what the portal holds</button>}<button type="button" className="btn sm" onClick={() => send(true)}>Import this file all the same</button></span></div>}
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow muted small">Nothing goes into the return yet. You see every line first.</span><button type="button" className="btn" onClick={onClose}>Cancel</button><button className={`btn${canAsk ? "" : " primary"}`} disabled={busy || !chosen.length && !typed}>{typed ? "Open the sheets" : busy ? "Reading…" : "Read the file"}</button></div>
      </form>
    </div>
  );
}

function FileField({ label, name, accept, several, onFiles }: { label: string; name: string; accept: string; several?: boolean; onFiles: (f: File[]) => void }) {
  return <label className="field"><span>{label}</span><input className="input file" type="file" name={name} accept={accept} multiple={several} onChange={(e) => onFiles([...(e.target.files ?? [])])} /></label>;
}

/** The portal wants a code that only a person has. The request waits for it and goes on by itself. */
export function SignInDialog({ ask, onDone, onLater }: { ask: SignIn; onDone: () => void; onLater: () => void }) {
  const [now, setNow] = useState(ask);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => setCode(""), [now]);
  const send = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError("");
    try { const r = await gst.signIn(now, code); if (r.waiting) setNow(r.waiting); else return onDone(); } catch (x) { setError(errorText(x)); }
    setBusy(false);
  };
  return (
    <div className="overlay">
      <form className="modal small-modal stack" style={{ gap: 12 }} role="dialog" aria-label="Sign in to the portal" onSubmit={send} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape") { e.preventDefault(); onLater(); } }}>
        <h2>Sign in to the portal</h2>
        <div>{now.asked_for}</div>
        {now.picture && <img alt="Characters to copy" src={now.picture} />}
        <label className="field"><span>Code for {now.gstin}. It is used once and not kept</span><input className="input" name="code" autoFocus required autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></label>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onLater}>Later</button><button className="btn primary" disabled={busy}>Continue</button></div>
      </form>
    </div>
  );
}
