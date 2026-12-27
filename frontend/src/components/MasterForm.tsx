// One entry of a master: goods or a service, a customer, a supplier. The server checks the GSTIN with its check character.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { errorText } from "../format";
import { gst, ratesOn } from "../gstApi";
import HsnPick from "./HsnPick";
import type { Entry, MasterKind, Values } from "../gstApi";

export const MASTER_NAMES: Record<MasterKind, { one: string; many: string }> = {
  items: { one: "goods or service", many: "Goods and services" }, customers: { one: "customer", many: "Customers" }, suppliers: { one: "supplier", many: "Suppliers" },
};

export default function MasterForm({ client, kind, entry, start, onSaved, onCancel }: {
  client: number; kind: MasterKind; entry?: Entry; start?: Values; onSaved: (e: Entry) => void; onCancel: () => void;
}) {
  const lists = useQuery({ queryKey: ["gst-master", client, kind], queryFn: () => gst.master(client, kind) }).data?.lists;
  const [data, setData] = useState<Record<string, string | boolean>>(() => ({
    ...(kind === "items" ? { description: "", is_service: false, hsn_code: "", uqc: "", gst_rate: "", cess_rate: "", cess_per_unit: "", state_cess_rate: "" } : { name: "", gstin: "", city: "", ...(kind === "customers" ? { kind: "" } : {}) }),
    ...Object.fromEntries(Object.entries({ ...start, ...entry }).filter(([k, v]) => k !== "id" && k !== "state_code" && k !== "warnings" && v !== undefined && v !== null).map(([k, v]) => [k, typeof v === "boolean" ? v : String(v)])),
  }));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (name: string, v: string | boolean) => setData((d) => ({ ...d, [name]: v }));
  const service = data.is_service === true;
  const state = typeof data.gstin === "string" && data.gstin.length >= 2 ? lists?.states?.find((s) => s.value === String(data.gstin).slice(0, 2))?.label : "";

  const save = async (e: React.FormEvent) => {
    e.preventDefault(); e.stopPropagation();
    setBusy(true); setError("");
    try {
      const { ...body } = data as Values;
      if (service) body.uqc = "";
      onSaved(entry ? await gst.changeEntry(client, kind, entry.id, body) : await gst.addEntry(client, kind, body));
    } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  const text = (name: string, label: string, more: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="field"><span>{label}</span><input className="input" name={name} value={String(data[name] ?? "")} onChange={(e) => set(name, e.target.value)} {...more} /></label>
  );
  return (
    <div className="overlay" onMouseDown={onCancel}>
      <form className="modal small-modal stack" style={{ gap: 12 }} role="dialog" aria-label={`${entry ? "Change" : "Add"} ${MASTER_NAMES[kind].one}`} onSubmit={save} onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onCancel(); } }}>
        <h2>{entry ? "Change" : "Add"} {MASTER_NAMES[kind].one}</h2>
        {kind === "items" ? <>
          <div className="row" role="radiogroup" aria-label="Goods or service" style={{ gap: 18 }}>
            {[["Goods", false], ["Service", true]].map(([label, v]) => (
              <label key={String(label)} className="group-switch"><input type="radio" name="is_service" checked={service === v} onChange={() => set("is_service", v as boolean)} />{label}</label>
            ))}
          </div>
          {text("description", "Description", { autoFocus: true, required: true })}
          <div className="grid-2">
            <label className="field"><span>{service ? "HSN Code (SAC)" : "HSN Code"}</span>
              <HsnPick className="input" label={service ? "HSN Code (SAC)" : "HSN Code"} service={service} text={String(data.hsn_code ?? "")} placeholder="Digits or words" onText={(t) => set("hsn_code", t)} onPick={(code) => set("hsn_code", code)} /></label>
            <label className="field"><span>Tax Rate (%)</span>
              <select className="select" name="gst_rate" required value={String(data.gst_rate)} onChange={(e) => set("gst_rate", e.target.value)}>
                <option value="" />{ratesOn(lists?.rates).map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
              </select></label>
            {!service && <label className="field"><span>Unit of measurement</span>
              <select className="select" name="uqc" required value={String(data.uqc)} onChange={(e) => set("uqc", e.target.value)}>
                <option value="" />{lists?.units?.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
              </select></label>}
          </div>
          <details open={["cess_rate", "cess_per_unit", "state_cess_rate"].some((n) => Number(data[n]) > 0)}><summary className="muted">Cess, if there is any</summary>
            <div className="grid-3" style={{ marginTop: 8 }}>{text("cess_rate", "Cess (%)")}{text("cess_per_unit", "Cess for each unit (Rs)")}{text("state_cess_rate", "State Cess (%)")}</div>
          </details>
        </> : <>
          {text("name", "Name", { autoFocus: true, required: true })}
          {text("gstin", "GSTIN", { required: true, maxLength: 15, style: { textTransform: "uppercase" } })}
          <div className="grid-2">{text("city", "City")}
            <div className="field-shown"><span>State, from the GSTIN</span><b>{state || "-"}</b></div></div>
          {kind === "customers" && <label className="field"><span>Registered as</span>
            <select className="select" name="kind" value={String(data.kind ?? "")} onChange={(e) => set("kind", e.target.value)}>
              <option value="">Regular taxpayer</option><option value="COMP">Composition taxpayer</option>{data.kind === "UIN" && <option value="UIN">UIN holder</option>}
            </select>
            <span className="muted small">GSTR-3B lists sales to composition taxpayers and UIN holders in other states apart. A UIN (embassies, UN bodies) is recognised by its number.</span></label>}
        </>}
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onCancel}>Cancel</button><button className="btn primary" disabled={busy}>Save</button></div>
      </form>
    </div>
  );
}
