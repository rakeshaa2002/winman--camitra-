// Who was paid: the person, the amounts, and the tax the server works out while they are typed.
import { useEffect, useRef, useState } from "react";
import { errorText, inr } from "../format";
import { byPan } from "../tdsByPanApi";
import type { PanForm, PanRow, PanValues } from "../tdsByPanApi";
import { SidePanel } from "./GstForms";
import { Boxes } from "./PanBox";
import { Masked } from "./TdsBits";

const ABOUT = ["name", "pan", "phone", "email", "address", "country", "tin"] as const;
const WAIT = 500; // milliseconds after the last key, before the server is asked

export const payeeWord = (purpose: string) => (purpose === "RENT" ? "Landlord" : purpose === "CONTRACT" ? "Payee" : "Seller");

export default function PanPayee({ d, row, onSaved, onClose }: { d: PanForm; row: PanRow | null; onSaved: (f: PanForm) => void; onClose: () => void }) {
  const [who, setWho] = useState(row ? String(row.deductee) : ""), [about, setAbout] = useState<PanValues>(row ? Object.fromEntries(ABOUT.map((k) => [k, String(row.payee[k] ?? "")])) : {});
  const [v, setV] = useState<PanValues>(row?.values ?? d.fresh), [shown, setShown] = useState<PanRow | null>(row), [why, setWhy] = useState(""), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const turn = useRef(0), can = d.can.CHANGE, old = d.payees.filter((p) => !d.rows.some((r) => r.deductee === p.id));
  // Only what was changed about a person is sent: they are the same person in other forms too.
  const data = (): PanValues => {
    const was = row ? Object.fromEntries(ABOUT.map((k) => [k, String(row.payee[k] ?? "")])) : {} as PanValues;
    const said = Object.fromEntries(Object.entries(about).filter(([k, x]) => x !== (was[k] ?? "")));
    return { ...Object.fromEntries(Object.entries(v).filter(([k, x]) => !row || x !== (row.values[k] ?? ""))), ...(who ? { deductee: who } : {}), ...said };
  };
  const enough = who || (about.name ?? "").trim();
  useEffect(() => {
    if (!can || !enough) return;
    const mine = ++turn.current, t = setTimeout(async () => {
      try { const got = await byPan.tryRow(d.id, data(), row?.id); if (mine === turn.current) { setShown(got); setWhy(""); } } catch (x) { if (mine === turn.current) { setShown(null); setWhy(errorText(x)); } }
    }, WAIT);
    return () => clearTimeout(t);
  }, [v, about, who]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError(""); turn.current++;
    try { onSaved(await byPan.saveRow(d.id, data(), row?.id)); } catch (x) { setError(errorText(x)); setBusy(false); }
  };
  const person = (k: typeof ABOUT[number], label: string, more: React.InputHTMLAttributes<HTMLInputElement> = {}) => <label className="field"><span>{label}{(k === "name" || (d.abroad && (k === "phone" || k === "email" || k === "address"))) && <i className="must">*</i>}</span><input className="input" name={k} disabled={!can} value={about[k] ?? ""} onChange={(e) => setAbout({ ...about, [k]: e.target.value })} {...more} /></label>;
  const word = payeeWord(d.purpose), values = { ...d.data, ...v };
  return (
    <SidePanel title={row ? row.payee.name : `Add ${word.toLowerCase()}`} note={`Form ${d.form}, ${d.month_label}`} wide onClose={onClose}>
      <form className="stack" data-panel="payee" onSubmit={save}>
        {!row && old.length > 0 && <label className="field"><span>Known from before</span><select className="select" name="known" value={who} onChange={(e) => { setWho(e.target.value); setAbout({}); }}><option value="">Somebody new</option>{old.map((p) => <option key={p.id} value={p.id}>{p.name}, {p.pan}</option>)}</select></label>}
        {(!who || row) && <div className="boxes">
          {person("name", "Name", { required: true, maxLength: 75, autoFocus: !row })}
          <label className="field"><span>PAN</span><span className="row with-show"><input className="input" name="pan" disabled={!can} maxLength={10} style={{ textTransform: "uppercase" }} value={about.pan ?? ""} onChange={(e) => setAbout({ ...about, pan: e.target.value })} />{row?.payee.pan && about.pan === row.payee.pan && <Masked number=" " what="payee" id={row.deductee} can={d.can.PAN} />}</span><em className="small">blank: the higher rate is used</em></label>
          {person("phone", "Contact number", { maxLength: 15, inputMode: "tel" })}{person("email", "E-mail", { type: "email", maxLength: 75 })}{person("address", d.abroad ? "Address outside India" : "Address", { maxLength: 250 })}
          {d.abroad && <label className="field"><span>Country</span><select className="select" name="country" disabled={!can} value={about.country ?? ""} onChange={(e) => setAbout({ ...about, country: e.target.value })}><option value="" />{d.countries.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></label>}
          {d.abroad && person("tin", "Tax number there", { maxLength: 25 })}
        </div>}
        <h3>The payment</h3>
        <div className="boxes"><Boxes boxes={d.payee_boxes} values={values} own={v} disabled={!can} onChange={(k, x) => setV({ ...v, [k]: x })} /></div>
        <div className="sum-strip" data-tried={shown ? shown.total : ""}>{shown ? <><span>Tax on <b>{inr(shown.taxed_on) || "0"}</b></span><span>at <b>{Number(shown.rate)}%</b></span><span>Tax <b data-tax>{inr(shown.total) || "0"}</b></span><span className="small muted">{shown.why}</span></> : <span className="muted small">{why || "The tax is shown here as soon as there is a name and an amount."}</span>}</div>
        {error && <div className="alert err" role="alert">{error}</div>}
        {can && <div className="row"><span className="grow" /><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy}>Save</button></div>}
      </form>
    </SidePanel>
  );
}
