// Sending certificates by e-mail: first the list of who gets what, to be confirmed; then one mail after the other. Each line has a mark of exactly
// what was shown, and the server sends nothing else.
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { errorText } from "../format";
import { certs } from "../tdsCertsApi";

type How = Record<number, { ok: boolean; text: string }>;
const GIVE_UP = 3; // failures in a row: then it is the mail server and not the address

export default function TdsCertSend({ ret, ids, onClose }: { ret: number; ids: number[]; onClose: (sent: boolean) => void }) {
  const q = useQuery({ queryKey: ["tds-cert-list", ret, ids], queryFn: () => certs.list(ret, ids), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false });
  const [how, setHow] = useState<How>({}), [going, setGoing] = useState(false), [over, setOver] = useState(false), [said, setSaid] = useState(""), stop = useRef(false);
  const d = q.data, ready = (d?.lines ?? []).filter((x) => x.mark), done = Object.values(how), sent = done.filter((x) => x.ok).length;
  const close = () => { if (!going) onClose(done.length > 0); };
  const go = async () => {
    setGoing(true); stop.current = false;
    let failed = 0;
    for (const x of ready) {
      if (stop.current) { setSaid("Stopped. The others were not sent."); break; }
      let r: How[number];
      try { const a = await certs.send(ret, x.id, x.mark); r = { ok: a.state === "SENT", text: a.error || "Sent" }; } catch (e) { r = { ok: false, text: errorText(e) }; }
      setHow((o) => ({ ...o, [x.id]: r }));
      failed = r.ok ? 0 : failed + 1;
      if (failed === GIVE_UP) { setSaid(`${GIVE_UP} in a row could not be sent, so it was stopped. Look at the mail settings.`); break; }
    }
    setGoing(false); setOver(true);
  };
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="modal stack" style={{ gap: 12, width: "min(860px, 96vw)" }} role="dialog" aria-label="Send certificates" tabIndex={-1} ref={(el) => { if (el && !el.contains(document.activeElement)) el.focus(); }} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape") close(); }}>
        <h2>Send certificates by e-mail</h2>
        {q.error && <div className="alert err">{errorText(q.error)}</div>}
        {!d && !q.error && <div className="muted">Making the list…</div>}
        {d && !d.mail && <div className="alert warn">{d.mail_why}</div>}
        {d && <p>{over ? `${sent} of ${ready.length} sent.` : <>Check who gets what. Each payee gets one mail with only their own certificate{d.mail && <>, from <b>{d.from}</b></>}.</>} {said}</p>}
        {d && <div className="kept-scroll"><table className="list tight send-list"><thead><tr><th>Payee</th><th>E-mail</th><th>What is attached</th><th /></tr></thead><tbody>{d.lines.map((x) => <tr key={x.id} data-send={x.id} data-ready={!!x.mark}><td className={x.mark ? "lead" : "muted"}>{x.name}</td><td className="break">{x.email}</td>
          <td className="small">{x.files.map((f) => <div key={f}>{f}</div>)}{x.notes.map((n) => <div key={n} className="minus">{n}</div>)}</td><td>{how[x.id] ? <span className={how[x.id].ok ? "badge ok" : "small minus"}>{how[x.id].text}</span> : x.why ? <span className="small minus">{x.why}</span> : going ? <span className="muted small">waits</span> : ""}</td></tr>)}</tbody></table></div>}
        <div className="row wrap"><span className="grow" />{going && <><progress max={ready.length} value={done.length} aria-label="Sent so far" /><button className="btn" onClick={() => { stop.current = true; }}>Stop after this one</button></>}
          {!going && <button className="btn" onClick={close}>{over ? "Close" : "Cancel"}</button>}{!over && !going && <button className="btn primary" disabled={!d?.mail || !ready.length} onClick={go}>{ready.length ? `The list is right: send ${ready.length} ${ready.length === 1 ? "mail" : "mails"}` : "Nothing can be sent"}</button>}</div>
      </div>
    </div>
  );
}
