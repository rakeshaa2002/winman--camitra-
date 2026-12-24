// One field for the files of a client: dropped or chosen, one or several, or a table pasted as text. What each file is,
// the server finds out from its contents. Everything uploaded here is only staged; nothing reaches a return before the review.
import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { errorText } from "../format";
import type { StagedImport } from "../types";

export default function UploadBox({ clientId, ay, kind = "", label, hint, multiple, password, paste, onDone }: {
  clientId?: number; ay?: string; kind?: string; label: string; hint?: string; multiple?: boolean; password?: string;
  /** offer a box for pasted text; the kinds it may hold */
  paste?: [string, string][]; onDone: (done: StagedImport[]) => void;
}) {
  const qc = useQueryClient();
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [textKind, setTextKind] = useState(paste?.[0][0] ?? "");
  const fileRef = useRef<HTMLInputElement>(null);

  const send = async (fill: (f: FormData) => void) => {
    const form = new FormData();
    fill(form);
    if (clientId) form.append("client_id", String(clientId));
    if (ay) form.append("ay", ay);
    if (password) form.append("password", password);
    setBusy(true);
    setError("");
    try {
      const done = await api.uploadImport(form);
      setText("");
      qc.invalidateQueries({ queryKey: ["imports"] });
      qc.invalidateQueries({ queryKey: ["portal-requests"] });
      onDone(done);
    } catch (e) { setError(errorText(e)); } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };
  const upload = (files: FileList | null) => {
    if (files?.length) send((f) => { Array.from(files).forEach((x) => f.append("files", x)); if (kind) f.append("kind", kind); });
  };

  return (
    <div className="stack">
      <div className={`dropzone${over ? " over" : ""}`}
           onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
           onDrop={(e) => { e.preventDefault(); setOver(false); if (!busy) upload(e.dataTransfer.files); }}>
        <button className="btn primary" disabled={busy} onClick={() => fileRef.current?.click()}>{busy ? "Reading…" : label}</button>
        <input ref={fileRef} type="file" aria-label={label} accept={kind === "FORM16" ? "application/pdf" : ".pdf,.txt,.csv,.json,.zip"} multiple={multiple} hidden onChange={(e) => upload(e.target.files)} />
        {hint && <p className="small" style={{ margin: "8px 0 0" }}>{hint}</p>}
      </div>
      {paste && (
        <details>
          <summary className="small">Or paste the text or a copied table</summary>
          <div className="stack" style={{ marginTop: 8 }}>
            <textarea className="input" rows={5} aria-label="Pasted text" value={text} onChange={(e) => setText(e.target.value)} placeholder="1^DEDUCTOR NAME^BLRA12345B^1500000.00^110000.00^110000.00" />
            <div className="row">
              <select className="select" aria-label="What the pasted text is" value={textKind} onChange={(e) => setTextKind(e.target.value)}>{paste.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
              <button className="btn" disabled={busy || !text.trim()} onClick={() => send((f) => { f.append("text", text); f.append("kind", textKind); })}>Read it</button>
            </div>
          </div>
        </details>
      )}
      {error && <div className="alert err" role="alert">{error}</div>}
    </div>
  );
}
