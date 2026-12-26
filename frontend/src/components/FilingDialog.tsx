// From an approved computation to a filed return, in the order things are needed: first how it will be verified (each way needs
// something else from the client), then the file for the portal, then what came back from it.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, saveText } from "../api";
import { Link } from "react-router-dom";
import { dmy, errorText, inr, today } from "../format";
import type { FilingState, SheetPayload } from "../types";
import { heldBackBy } from "./Checks";

const AT_ONCE = ["AADHAAR_OTP", "DSC"]; // verified in the same sitting

export default function FilingDialog({ payload, onClose, onFiled }: { payload: SheetPayload; onClose: () => void; onFiled: () => void }) {
  const c = payload.computation;
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["filing", c.id], queryFn: () => api.filing(c.id), gcTime: 0 });
  const [method, setMethod] = useState("");
  const [aadhaar, setAadhaar] = useState("");
  const [made, setMade] = useState("");
  const [data, setData] = useState({ filed_on: today(), ack_no: "", verified_on: "" });
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<{ at: "file" | "record"; text: string } | null>(null);
  const [otherDay, setOtherDay] = useState(false); // the day of filing changes the interest or the fee
  const [asItStands, setAsItStands] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const f: FilingState | undefined = q.data;
  const usual = f?.default_verification; // a setting of the client or the firm; what was chosen for this return comes first
  useEffect(() => { const m = f?.verification || usual?.value; if (m) setMethod(m); }, [f?.verification, usual?.value]);
  useEffect(() => { const t = setTimeout(() => ref.current?.focus(), 0); return () => clearTimeout(t); }, []);

  const makes = c.form_choice.options.find((o) => o.code === c.itr_form)?.makes_ereturn;
  const held = heldBackBy(payload);
  const make = async () => {
    setBusy(true); setError(null);
    try {
      const e = await api.makeEreturn(c.id, method, aadhaar);
      saveText(e.file_name, e.content);
      setAadhaar("");
      setMade(e.file_name);
    } catch (e) { setError({ at: "file", text: errorText(e) }); } finally { setBusy(false); }
  };
  const record = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    const form = new FormData();
    form.append("verification", method);
    Object.entries(data).forEach(([k, v]) => v && form.append(k, v));
    if (file) form.append("file", file);
    if (otherDay && asItStands) form.append("as_it_stands", "true");
    try { qc.setQueryData(["filing", c.id], await api.fileReturn(c.id, form)); onFiled(); } catch (x) { setOtherDay(x instanceof ApiError && x.code === "filing_date"); setError({ at: "record", text: errorText(x) }); setBusy(false); }
  };
  const chosen = f?.verification_options.find((o) => o.code === method);

  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="drawer" ref={ref} tabIndex={-1} role="dialog" aria-label="File the return" onMouseDown={(e) => e.stopPropagation()}
           onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
        <div className="drawer-head"><h2 className="grow">File the return · {c.itr_form} · u/s {c.filing_section}</h2><button className="btn ghost" onClick={onClose} aria-label="Close">✕</button></div>
        <div className="drawer-body stack" style={{ gap: 14 }}>
          {q.error && <div className="alert err">{errorText(q.error)}</div>}
          {held > 0 && <div className="alert err">Held back by {held}: correct the errors, or record the reason, in the lists beside the sheet first.</div>}
          {f?.item_sheet && (f.item_sheet.differs || f.item_sheet.errors > 0 || f.item_sheet.pending.length > 0) && <div className={`alert ${f.item_sheet.differs ? "err" : "warn"} stack`}>
            {f.item_sheet.differs && <span><b>The two sheets do not agree.</b> The return file is made from the earlier sheet: total income {inr(f.item_sheet.earlier_ti)}, tax {inr(f.item_sheet.earlier_tax)}. The new sheet has total income {inr(f.item_sheet.ti)}, tax {inr(f.item_sheet.tax)}.</span>}
            {f.item_sheet.errors > 0 && <span>{f.item_sheet.errors} to correct in the new sheet.</span>}
            {f.item_sheet.pending.length > 0 && <span>{f.item_sheet.pending.length} documents are still pending: {f.item_sheet.pending.join("; ")}.</span>}
            <span><Link to={`/computations/${c.id}/items`}>Open the new sheet</Link></span></div>}
          {f && <>
            <section className="card stack">
              <h3>1. How will it be verified?{!f.verification && usual && method === usual.value && <span className="badge indigo scope-chip">{usual.scope_label}</span>}</h3>
              {f.verification_options.map((o) => (
                <label key={o.code} className={`choice${method === o.code ? " on" : ""}`}>
                  <input type="radio" name="verification" checked={method === o.code} onChange={() => setMethod(o.code)} />
                  <span><b>{o.label}</b><span className="muted small">{o.needs}</span></span>
                </label>
              ))}
            </section>
            <section className="card stack">
              <h3>2. The file for the portal</h3>
              {!makes ? <div>The e-return of {c.itr_form} is not made here. Prepare it on the portal with the figures of this sheet, then record it below.</div> : <>
                {!f.software_id_set && <div className="alert warn">Every e-return carries the number the department gives to a software maker (SW and 8 digits). It is not set on this installation, so no file can be made yet. File on the portal and record it below.</div>}
                {f.aadhaar_masked && f.software_id_set && <label className="field" style={{ maxWidth: 320 }}><span>Aadhaar number (on file: {f.aadhaar_masked})</span>
                  <input className="input" inputMode="numeric" autoComplete="off" value={aadhaar} onChange={(e) => setAadhaar(e.target.value)} /><em className="small">Goes into the file only; it is not stored.</em></label>}
                <div className="row"><button className="btn primary" disabled={busy || !method || !f.software_id_set || held > 0} onClick={make}>Make the {c.itr_form} e-return</button>
                  {!method && <span className="muted small">Choose first how it will be verified.</span>}
                  {made && <span className="badge ok">{made} saved</span>}</div>
                {f.ereturns.length > 0 && <div className="muted small">Last made on {dmy(f.ereturns[0].made_on)}: {f.ereturns[0].file_name}</div>}
              </>}
              {error?.at === "file" && <div className="alert err" role="alert">{error.text}</div>}
            </section>
            <form className="card stack" onSubmit={record}>
              <h3>3. Filed on the portal: record it</h3>
              <div className="grid-3">
                <label className="field"><span>Date of filing</span><input className="input" type="date" required max={today()} value={data.filed_on} onChange={(e) => { setData({ ...data, filed_on: e.target.value }); setOtherDay(false); setAsItStands(false); }} /></label>
                <label className="field"><span>Acknowledgement no.</span><input className="input" inputMode="numeric" value={data.ack_no} onChange={(e) => setData({ ...data, ack_no: e.target.value })} /><em className="small">Can be added later.</em></label>
                <label className="field"><span>Verified on</span><input className="input" type="date" max={today()} value={data.verified_on} onChange={(e) => setData({ ...data, verified_on: e.target.value })} />
                  <em className="small">{AT_ONCE.includes(method) ? "Blank: verified on the date of filing." : "Blank: not verified yet."}</em></label>
              </div>
              <label className="field"><span>Acknowledgement (PDF)</span><input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
              <div className="row"><button className="btn primary" disabled={busy || !method || held > 0}>Record as filed</button>
                <span className="muted small">{!method ? "Choose first how it is verified." : `${chosen?.label}. After this the figures cannot be changed; a correction is a new return.`}</span></div>
              {error?.at === "record" && <div className="alert err" role="alert">{error.text}</div>}
              {otherDay && <label className="row small"><input type="checkbox" checked={asItStands} onChange={(e) => setAsItStands(e.target.checked)} />It was filed with the figures of this computation all the same</label>}
            </form>
          </>}
        </div>
      </div>
    </div>
  );
}
