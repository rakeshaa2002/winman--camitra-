// The home page of a GSTIN: who the taxpayer is, the year, monthly or quarterly returns, which forms there are, and the lists the
// returns are entered from. What is changed here is changed where it belongs: the client, or the type and scheme of the GSTIN.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { CellPick } from "../components/CellList";
import { GstGuide } from "../components/GstForms";
import { GstinDetails } from "../components/GstinDialogs";
import { KEYS, Small } from "../components/GstSmall";
import { useAsk } from "../components/GstWindow";
import PageHead from "../components/PageHead";
import useLostKeys from "../components/useLostKeys";
import { dmy, errorText } from "../format";
import { gst } from "../gstApi";
import type { GstHome as Home, Values } from "../gstApi";

const OTHER = "Other info";

export default function GstHome() {
  const id = Number(useParams().id);
  const [at, setAt] = useSearchParams();
  const fy = at.get("fy") ?? "";
  const nav = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["gst-home", id, fy], queryFn: () => gst.home(id, fy), staleTime: 0, placeholderData: (old) => (old?.registration.id === id ? old : undefined) });
  const h = q.data;
  const [mobile, setMobile] = useState("");
  const [error, setError] = useState(""), [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<"details" | "guide" | "monthly" | { type: string } | null>(null);
  const [wanted, setWanted] = useState(false); // the tick is set, the quarter is not chosen yet
  const { ask, asking } = useAsk();
  const year = useRef<HTMLDivElement>(null);
  useLostKeys("F12", "Escape");
  useEffect(() => { setMobile(h?.client.mobile ?? ""); }, [h?.client.id, h?.client.mobile]);
  useEffect(() => { setError(""); setSaid(""); setWanted(false); }, [id, fy]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.querySelector(".overlay") || !KEYS.some(([k]) => k === e.key) || e.key === "F2" || e.key === "F4") return;
      e.preventDefault();
      if (e.key === "F1") setOpen("guide");
      if (e.key === "F5") qc.invalidateQueries({ queryKey: ["gst-home"] });
      if (e.key === "F6") year.current?.querySelector("input")?.focus();
      if (e.key === "F9" || e.key === "F11") next();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  });
  const next = () => h && nav(`/gst/${h.registration.id}?on=${h.on}`);
  if (!h) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const r = h.registration, m = h.quarterly, ticked = wanted || !!m?.on;
  const run = async (call: () => Promise<unknown>, done: string) => {
    setBusy(true); setError(""); setSaid("");
    try { await call(); await qc.invalidateQueries({ queryKey: ["gst-home"] }); qc.removeQueries({ queryKey: ["gst-screen"] }); qc.invalidateQueries({ queryKey: ["gst-registrations"] }); setSaid(done); return true; } catch (e) { setError(errorText(e)); return false; } finally { setBusy(false); }
  };
  const saveMobile = () => { if (mobile.trim() !== h.client.mobile) run(async () => { await api.updateClient(h.client.id, { mobile: mobile.trim() }); qc.invalidateQueries({ queryKey: ["client"] }); qc.invalidateQueries({ queryKey: ["clients"] }); }, "Mobile number saved."); };
  const pickYear = async (value: string) => {
    const y = h.all_years.find((x) => x.value === value)!;
    if (value === h.fy) return;
    if (y.off) { setError(`${r.gstin} has no returns for ${y.label}: the GSTIN was not registered in that year.`); return; }
    if (await ask(`Change the year to ${y.label}?`, `The file for ${h.all_years.find((x) => x.value === h.fy)?.label ?? h.fy} is closed and opened again with ${y.label}. Everything entered is saved.`)) setAt({ fy: value }, { replace: true });
  };
  const pickSpan = async (value: string) => {
    const x = m!.spans.find((o) => o.value === value)!;
    if (m!.on && value === m!.span) return;
    if (!x.from) { setError(`${x.label}: the choice for that quarter was made already, or the GSTIN has no returns in it.`); return; }
    if (await ask(`Quarterly GSTR-1 and GSTR-3B, with a payment every month, from ${dmy(x.from)}?`, m!.why) && await run(() => gst.setHeld(r.id, { scheme: m!.values.yes, valid_from: x.from }), `Quarterly returns from ${dmy(x.from)}.`)) setWanted(false);
  };
  const tick = (on: boolean) => {
    setError(""); setSaid("");
    if (on) { if (m!.allowed === false) setError(m!.why); else setWanted(true); } else if (wanted) setWanted(false); else setOpen("monthly");
  };
  const Dots = ({ name, label, go, count }: { name: string; label: string; go: () => void; count?: number }) => <div className="home-list"><span>{label}{count ? <span className="muted small"> {count}</span> : null}</span><button type="button" className="dots" data-list={name} aria-label={`Open ${label}`} onClick={go}>…</button></div>;
  return (
    <div className="stack gst-home">
      <PageHead title="GST" way={<><Link to="/gst" className="muted">GST</Link><span>/</span><Link to={`/clients/${h.client.id}`} className="muted">{h.client.name}</Link></>} />
      {error && <div className="alert err" role="alert">{error}</div>}
      {said && <div className="alert info" role="status">{said}</div>}
      <section className="card home-card" aria-label="Taxpayer">
        <div className="home-top">
          <div className="home-row" data-field="type"><span>Tax-Payer Type</span><span className="pick-box"><CellPick name="tax_payer_type" label="Tax-Payer Type" options={h.types} value={h.type} blank={h.kind || "Not a taxpayer in this year"} disabled={busy} onPick={(v) => { if (v !== h.type) setOpen({ type: String(v) }); }} /></span></div>
          <div className="home-row" ref={year} data-field="fy"><span>Financial Year</span><span className="pick-box"><CellPick name="fy" label="Financial Year" options={h.all_years.map((y) => ({ value: y.value, label: y.label, note: y.off ? "not registered" : "" }))} value={h.fy} onPick={(v) => pickYear(String(v))} /></span></div>
        </div>
        <div className="home-left">
          <div className="home-row" data-field="gstin"><span>GSTIN</span>{r.others.length ? <span className="pick-box"><CellPick name="gstin" label="GSTIN" options={[{ value: String(r.id), label: r.gstin }, ...r.others.map((o) => ({ value: String(o.id), label: o.gstin }))]} value={String(r.id)} onPick={(v) => nav(`/gst/${v}/home?fy=${h.fy}`)} /></span> : <b>{r.gstin}</b>}</div>
          <div className="home-row" data-field="name"><span>Legal name</span><b>{h.client.name}</b></div>
          <label className="home-row"><span>Mobile No.</span><input className="input" name="mobile" inputMode="tel" autoComplete="off" maxLength={15} value={mobile} onChange={(e) => setMobile(e.target.value)} onBlur={saveMobile} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); else if (e.key === "Escape") { e.preventDefault(); setMobile(h.client.mobile); } }} /></label>
          {m && <div className="home-quarterly">
            <label className="group-switch"><input type="checkbox" name="quarterly" checked={ticked} disabled={busy} title={[m.since && `As it is now since ${dmy(m.since)}.`, m.why].filter(Boolean).join(" ")} onChange={(e) => tick(e.target.checked)} /><span>{m.label}</span></label>
            {ticked && <span className="pick-box short"><CellPick name="span" label="Quarterly return period" options={m.spans} value={wanted ? "" : m.span} blank="Choose…" disabled={busy} onPick={(v) => pickSpan(String(v))} /></span>}</div>}
        </div>
        <div className="home-right">
          <div className="home-forms muted" aria-label="Forms"><span>Forms</span><span>{h.forms.map((f) => <span key={f.form} data-form={f.form} title={[f.note, f.due || f.filed ? `${f.filed} of ${Math.max(f.due, f.filed)} due so far filed` : ""].filter(Boolean).join(". ")}>{f.name}</span>)}</span></div>
          {(["items", "customers", OTHER, "suppliers"] as const).map((k) => { const l = h.lists.find((x) => x.kind === k); return k === OTHER ? <Dots key={k} name="details" label={OTHER} go={() => setOpen("details")} /> : l && <Dots key={k} name={k} label={l.label} count={l.count} go={() => nav(`/gst/masters/${h.client.id}?kind=${k}`)} />; })}
          <div className="row home-next"><span className="grow" /><button type="button" className="btn primary" name="next" onClick={next}>Next</button></div>
        </div>
      </section>
      <div className="key-line" aria-label="Keys">{KEYS.map(([k, l]) => <span key={k}><span className="kbd">{k}</span> {l}</span>)}</div>
      {open === "details" && <GstinDetails id={r.id} onClose={() => { setOpen(null); qc.invalidateQueries({ queryKey: ["gst-home"] }); }} />}
      {open === "guide" && <GstGuide reg={r.id} on={h.on} type="" onClose={() => setOpen(null)} />}
      {open === "monthly" && m && <From title="Monthly returns again" name="monthly" text="GSTR-1 and GSTR-3B every month, from the quarter that starts on:" options={m.from} first={m.current ?? ""} why={m.from.length ? "" : "No quarter of this year can still be changed. Open the year it is to count from."} busy={busy} error={error} onClose={() => { setOpen(null); setError(""); }} onSave={async (day) => { if (await run(() => gst.setHeld(r.id, { scheme: m.values.no, valid_from: day }), `Monthly returns from ${dmy(day)}.`)) setOpen(null); }} />}
      {open && typeof open === "object" && <NewType h={h} type={open.type} busy={busy} error={error} onClose={() => { setOpen(null); setError(""); }} onSave={async (data, words) => { if (await run(() => gst.setHeld(r.id, data), words)) setOpen(null); }} />}
      {asking}
    </div>
  );
}

function From({ title, name, text, options, first, why, busy, error, onClose, onSave }: { title: string; name: string; text: string; options: { value: string; label: string }[]; first: string; why: string; busy: boolean; error: string; onClose: () => void; onSave: (day: string) => void }) {
  const [day, setDay] = useState(first);
  return (
    <Small title={title} name={name} onClose={onClose} foot={<><button type="button" className="btn primary" disabled={busy || !day || !options.length} onClick={() => onSave(day)}>Save</button><button type="button" className="btn" onClick={onClose}>Cancel</button></>}>
      <div>{why || text}</div>
      {options.length > 0 && <span className="pick-box short"><CellPick name="quarter" label="From the quarter" options={options} value={day} onPick={(v) => setDay(String(v))} /></span>}
      {error && <div className="alert err" role="alert">{error}</div>}
    </Small>
  );
}

/** Another type of taxpayer counts from a day. A composition taxpayer is of one of three kinds. */
function NewType({ h, type, busy, error, onClose, onSave }: { h: Home; type: string; busy: boolean; error: string; onClose: () => void; onSave: (data: Values, words: string) => void }) {
  const [to, own = ""] = type.split(":"), said = h.types.find((t) => t.value === type)?.label ?? to, choose = to === "COMPOSITION" && !own;
  const [day, setDay] = useState(""), [kind, setKind] = useState(own);
  return (
    <Small title={`Tax-Payer Type: ${said}`} name="type" onClose={onClose} foot={<><button type="button" className="btn primary" disabled={busy || !day || (choose && !kind)} onClick={() => onSave({ tax_payer_type: to, composition_category: kind, valid_from: day }, `${said} from ${dmy(day)}.`)}>Save</button><button type="button" className="btn" onClick={onClose}>Cancel</button></>}>
      <div>Now: {h.kind || "not a taxpayer in this year"}. The returns up to the day before stay as they are.</div>
      <label className="row"><span>{said} from</span><input className="input" type="date" name="type_from" autoFocus value={day} onChange={(e) => setDay(e.target.value)} /></label>
      {choose && <div className="row"><span>Which kind</span><span className="pick-box"><CellPick name="category" label="Which kind" options={h.categories} value={kind} blank="Choose…" onPick={(v) => setKind(String(v))} /></span></div>}
      {error && <div className="alert err" role="alert">{error}</div>}
    </Small>
  );
}
