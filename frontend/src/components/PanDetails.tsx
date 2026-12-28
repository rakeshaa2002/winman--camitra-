// The details of a form by PAN: the property, the joint payers, and who was paid.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { dmy, errorText, inr } from "../format";
import { byPan } from "../tdsByPanApi";
import type { Buyer, PanForm, PanRow, PanValues } from "../tdsByPanApi";
import { Boxes } from "./PanBox";
import PanPayee, { payeeWord } from "./PanPayee";
import { Masked } from "./TdsBits";

const ABOUT: Record<string, string> = { RENT: "The rent", VDA: "The transfer" };

export default function PanDetails({ d, onForm }: { d: PanForm; onForm: (f: PanForm) => void }) {
  const [open, setOpen] = useState<PanRow | "new" | null>(null), [error, setError] = useState("");
  const can = d.can.CHANGE, word = payeeWord(d.purpose);
  const run = async (step: () => Promise<PanForm>) => { setError(""); try { onForm(await step()); } catch (x) { setError(errorText(x)); } };
  return (
    <div className="stack tds-form">
      {d.boxes.length > 0 && <Details key={`${d.id}${JSON.stringify(d.data)}`} d={d} onForm={onForm} />}
      {d.shared && <Joint key={`j${d.id}${d.share}${JSON.stringify(d.buyers)}`} d={d} onForm={onForm} />}
      <section className="card stack" data-part="payees">
        <div className="row"><h2 className="grow">{word}s</h2>{can && <button className="btn sm" onClick={() => setOpen("new")}>Add {word.toLowerCase()}</button>}</div>
        {error && <div className="alert err" role="alert">{error}</div>}
        <div className="grid-scroll"><table className="list tight"><thead><tr><th>Name</th><th>PAN</th>{d.shared && <th className="num">Share</th>}<th>Paid on</th><th className="num">Paid now</th><th className="num">Tax on</th><th className="num">Rate</th><th className="num">Tax</th><th>How it was worked out</th><th /></tr></thead>
          <tbody>{d.rows.map((r) => <tr key={r.id} data-payee={r.payee.name}><td><button className="link-btn" onClick={() => setOpen(r)}>{r.payee.name}</button></td><td className="nowrap">{r.payee.pan ? <Masked number={r.payee.pan} what="payee" id={r.deductee} can={d.can.PAN} /> : r.payee.pan_state_label}</td>{d.shared && <td className="num">{r.share && `${Number(r.share)}%`}</td>}
            <td className="nowrap">{dmy(r.paid_on)}</td><td className="num">{inr(r.amount)}</td><td className="num">{inr(r.taxed_on)}</td><td className="num">{Number(r.rate)}%</td><td className="num"><b>{inr(r.total)}</b></td><td className="small why">{r.why}</td>
            <td className="acts">{can && <button className="del" aria-label={`Take out ${r.payee.name}`} title="Take out" onClick={() => window.confirm(`Take ${r.payee.name} out of this form?`) && run(() => byPan.removeRow(d.id, r.id))}>×</button>}</td></tr>)}
            {!d.rows.length && <tr><td colSpan={10} className="muted">Nobody yet.{can && " Add who was paid."}</td></tr>}</tbody></table></div>
      </section>
      {open && <PanPayee key={open === "new" ? "new" : open.id} d={d} row={open === "new" ? null : open} onClose={() => setOpen(null)} onSaved={(f) => { onForm(f); setOpen(null); }} />}
    </div>
  );
}

function Details({ d, onForm }: { d: PanForm; onForm: (f: PanForm) => void }) {
  const [v, setV] = useState<PanValues>(d.data), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const changed = Object.keys(v).filter((k) => (v[k] ?? "") !== (d.data[k] ?? "")), can = d.can.CHANGE;
  const save = async (e?: React.FormEvent) => {
    e?.preventDefault(); if (!changed.length) return; setBusy(true); setError("");
    try { onForm(await byPan.change(d.id, { data: Object.fromEntries(changed.map((k) => [k, v[k]])) })); } catch (x) { setError(errorText(x)); } finally { setBusy(false); }
  };
  return (
    <form className="card stack" data-part="details" onSubmit={save} onKeyDown={(e) => { if (e.key === "s" && e.ctrlKey) { e.preventDefault(); save(); } }}>
      <h2>{ABOUT[d.purpose] ?? "The property"}</h2>
      <div className="boxes"><Boxes boxes={d.boxes} values={v} own={v} disabled={!can} onChange={(k, x) => setV({ ...v, [k]: x })} /></div>
      {error && <div className="alert err" role="alert">{error}</div>}
      {can && <div className="row"><span className="grow muted small">{changed.length ? "Not saved yet." : ""}</span><button className="btn primary" disabled={busy || !changed.length}>Save</button></div>}
    </form>
  );
}

/** The client's share, and the others who buy or rent with them. Each of them files a form of their own. */
function Joint({ d, onForm }: { d: PanForm; onForm: (f: PanForm) => void }) {
  const nav = useNavigate();
  const [share, setShare] = useState(String(Number(d.share))), [lines, setLines] = useState<Buyer[]>(d.buyers.map((b) => ({ ...b, share: String(Number(b.share)) }))), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const can = d.can.CHANGE, word = d.purpose === "RENT" ? "tenant" : "buyer", dirty = JSON.stringify([share, lines]) !== JSON.stringify([String(Number(d.share)), d.buyers.map((b) => ({ ...b, share: String(Number(b.share)) }))]);
  const set = (i: number, k: "name" | "pan" | "share", x: string) => setLines(lines.map((l, n) => (n === i ? { ...l, [k]: x } : l)));
  const save = async (e: React.FormEvent) => { e.preventDefault(); setBusy(true); setError(""); try { onForm(await byPan.buyers(d.id, share, lines)); } catch (x) { setError(errorText(x)); setBusy(false); } };
  const theirs = async (b: Buyer) => { setError(""); try { nav(`/tds/by-pan/${(await byPan.otherBuyer(d.id, b.id!)).id}`); } catch (x) { setError(errorText(x)); } };
  if (!can && !lines.length) return null;
  return (
    <form className="card stack" data-part="joint" onSubmit={save}>
      <div className="row"><h2 className="grow">All {word}s</h2>{can && <button type="button" className="btn sm" onClick={() => setLines([...lines, { name: "", pan: "", share: "" }])}>Add {word}</button>}</div>
      <div className="grid-scroll"><table className="list tight"><thead><tr><th>Name</th><th>PAN</th><th className="num">Share %</th><th /></tr></thead><tbody>
        <tr><td>{d.client_name}</td><td className="nowrap"><Masked number={d.pan} what="payer" id={d.id} can={d.can.PAN} /></td><td className="num"><input className="input num share" aria-label={`Share of ${d.client_name}`} inputMode="decimal" required disabled={!can} value={share} onChange={(e) => setShare(e.target.value)} /></td><td className="small muted">This form</td></tr>
        {lines.map((l, i) => <tr key={l.id ?? `n${i}`} data-joint={l.name}><td><input className="input" aria-label={`Name of ${word} ${i + 2}`} required maxLength={75} disabled={!can} value={l.name} onChange={(e) => set(i, "name", e.target.value)} /></td>
          <td><span className="row with-show"><input className="input" aria-label={`PAN of ${word} ${i + 2}`} maxLength={10} style={{ textTransform: "uppercase" }} disabled={!can} value={l.pan} onChange={(e) => set(i, "pan", e.target.value)} />{l.id && l.pan.includes("•") && <Masked number=" " what="buyer" id={l.id} can={d.can.PAN} />}</span></td>
          <td className="num"><input className="input num share" aria-label={`Share of ${word} ${i + 2}`} inputMode="decimal" required disabled={!can} value={l.share} onChange={(e) => set(i, "share", e.target.value)} /></td>
          <td className="acts">{l.id && !dirty && d.can.PREPARE && <button type="button" className="btn sm" disabled={!l.client} title={l.client ? "The same property and sellers, with their share" : "Not a client of the firm with this PAN"} onClick={() => theirs(l)}>Make their form</button>}{can && <button type="button" className="del" aria-label={`Take out ${word} ${i + 2}`} onClick={() => setLines(lines.filter((_, n) => n !== i))}>×</button>}</td></tr>)}
      </tbody></table></div>
      {lines.length > 0 && <p className="muted small" style={{ margin: 0 }}>Each of them files a form of their own, for their own share.</p>}
      {error && <div className="alert err" role="alert">{error}</div>}
      {can && dirty && <div className="row"><span className="grow muted small">Not saved yet.</span><button className="btn primary" disabled={busy}>Save</button></div>}
    </form>
  );
}
