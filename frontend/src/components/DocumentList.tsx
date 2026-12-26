// The documents and forms the rows of the sheet need: pending, received or filed, or not needed; with the file, if there is one.
import { useEffect, useRef, useState } from "react";
import { openFile } from "../api";
import { errorText } from "../format";
import { itemsApi, type Change, type ItemPayload, type SheetDocument } from "../itemsApi";

export default function DocumentList({ p, send, onSheet, onClose }: { p: ItemPayload; send: (c: Change[]) => Promise<ItemPayload | null>; onSheet: (p: ItemPayload) => void; onClose: () => void }) {
  const dlg = useRef<HTMLDialogElement>(null);
  const [said, setSaid] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => { dlg.current?.showModal(); }, []);
  const open = p.documents.filter((d) => !d.answer).length;

  const copy = async () => {
    setText("");
    try { await navigator.clipboard.writeText(p.ask); setSaid("Copied. Paste it in WhatsApp or email."); }
    catch { setSaid(""); setText(p.ask); } // over http on the office network the browser does not allow it
  };
  const attach = async (d: SheetDocument, file?: File) => {
    if (!file) return;
    setBusy(d.id); setError("");
    try { onSheet(await itemsApi.attach(String(p.return.id), d.id, file)); } catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  const group = (title: string, list: SheetDocument[]) => list.length > 0 && (
    <><h3>{title}</h3><div className="dl">{list.map((d) => (
      <div className="doc" key={d.id}>
        <div>{d.text}<small>{[d.by && `${d.by.charAt(0).toUpperCase()}${d.by.slice(1)}`, d.maybe, d.rows.length > 0 && `For: ${d.rows.join("; ")}`].filter(Boolean).map((x) => (/\.$/.test(String(x)) ? x : `${x}.`)).join(" ")}</small>
          {d.file ? <button className="file" onClick={() => openFile(`/documents/${d.file!.id}/file`, d.file!.name).catch((e) => setError(errorText(e)))}>{d.file.name}</button>
            : !p.return.locked && <label className="file">{busy === d.id ? "Saving the file…" : "Attach the file"}<input type="file" aria-label={`Attach: ${d.text}`} disabled={!!busy} onChange={(e) => { attach(d, e.target.files?.[0]); e.target.value = ""; }} /></label>}</div>
        <select aria-label={d.text} value={d.answer} disabled={p.return.locked} onChange={(e) => send([{ op: "document", code: d.id, answer: e.target.value }])}>
          <option value="">Pending</option><option value="yes">{d.form ? "Filed" : "Received"}</option><option value="no">Not needed</option></select>
      </div>))}</div></>);
  return (
    <dialog ref={dlg} aria-labelledby="docs-title" onClose={onClose}>
      <h2 id="docs-title">Documents: {p.documents.length - open} of {p.documents.length} done</h2><p>The list follows the rows in the sheet.</p>
      <div className="acts"><button className="go" onClick={() => dlg.current?.close()}>Done</button>{p.ask && <button onClick={copy}>Copy the pending list for the client</button>}</div>
      <p role="status">{said}</p>
      {text && <label>Copy this text<textarea rows={10} readOnly value={text} ref={(e) => e?.select()} /></label>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {group("Forms to file on the income tax portal", p.documents.filter((d) => d.form))}
      {group("Documents to collect from the client", p.documents.filter((d) => !d.form))}
      {!p.documents.length && <p>No row needs a document yet.</p>}
    </dialog>
  );
}
