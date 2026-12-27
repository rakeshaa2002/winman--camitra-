// The returns of one GSTIN for one period. Which forms there are, how they are called and what can be done with them comes
// from the server: it depends on what the taxpayer was in that period. A return is made when something in it is opened.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { FiledDialog, NotFiledDialog, SchedulePicker } from "../components/GstDialogs";
import GstAnnual, { NextForms, Yearly } from "../components/GstAnnual";
import { ChallanBook } from "../components/GstChallans";
import type { VoluntaryStart } from "../components/GstChallans";
import GstDrift from "../components/GstDrift";
import GstExcel from "../components/GstExcel";
import GstFiling from "../components/GstFiling";
import GstForms, { GstGuide } from "../components/GstForms";
import GstForm, { YesNo } from "../components/GstForm";
import GstImportDialog, { SignInDialog } from "../components/GstImportDialog";
import GstInward, { ImportList } from "../components/GstInward";
import GstKept from "../components/GstKept";
import { GstinDetails } from "../components/GstinDialogs";
import GstPaper from "../components/GstPaper";
import GstPayment from "../components/GstPayment";
import GstRemarks from "../components/GstRemarks";
import GstSchedule from "../components/GstSchedule";
import GstSettings from "../components/GstSettings";
import GstTasks from "../components/GstTasks";
import GstYearData from "../components/GstYearData";
import useLostKeys from "../components/useLostKeys";
import { dmy, dmyTime, errorText, inr, today } from "../format";
import { gst } from "../gstApi";
import type { Action, ChainStep, FormLine, Go, GstScreen as Screen, Offer, ScheduleLine, SignIn, YearlyLines } from "../gstApi";

type Open = { kind: "grid" | "form"; ret: number; key: string; form: string; on: string; month?: string; back: string } | { kind: "import"; title: string; offers: Offer[]; notConnected: string; first?: "PORTAL" } | { kind: "drift"; ret: number; form: FormLine } | { kind: "inward"; source: string; on: string } | { kind: "imports" } | { kind: "payment"; back: string } | { kind: "filed" | "unfiled" | "settings"; form: FormLine } | { kind: "choice"; form: FormLine; part: "amend" | "items"; back: string } | { kind: "remarks"; back: string } | { kind: "details" }
  | { kind: "filing"; ret: number; auto?: string } | { kind: "challans"; start?: VoluntaryStart } | { kind: "view"; ret: number; key: string; back: string }
  | { kind: "menu" | "guide" } | { kind: "paper"; paper: string; on: string; type: string } | { kind: "tasks"; form: string } | { kind: "year"; back?: string } | { kind: "yearly"; key: string; part: string; back: string } | { kind: "signIn"; ask: SignIn };
const lineKey = (f: FormLine, s?: ScheduleLine) => `${f.form}|${f.on}|${s?.key ?? ""}`;

export default function GstScreen() {
  const id = Number(useParams().id);
  const [at, setAt] = useSearchParams();
  const on = at.get("on") ?? "", type = at.get("type") ?? "";
  const qc = useQueryClient();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["gst-screen", id, on, type], queryFn: () => gst.screen(id, on, type), placeholderData: (old) => (old?.registration.id === id ? old : undefined) });
  const s = q.data;
  const [open, setOpen] = useState<Open | null>(null);
  const [error, setError] = useState("");
  const [said, setSaid] = useState<string[]>([]);
  const [kept, setKept] = useState<number | null>(null); // a kept record, shown over whatever is open
  const shown = useRef(new Set<number>());
  const busy = useRef(false);
  const table = useRef<HTMLTableElement>(null);
  useLostKeys("F12", "Escape");
  useEffect(() => { setError(""); setSaid([]); }, [id, on, type]);

  const refresh = () => qc.invalidateQueries({ queryKey: ["gst-screen"] });
  /** One thing at a time: a second click while a return is being made would make it twice. */
  const run = async (fn: () => Promise<unknown>) => {
    if (busy.current) return;
    busy.current = true; setError(""); setSaid([]);
    try { await fn(); } catch (e) { setError(errorText(e)); } finally { busy.current = false; }
  };
  const made = async (f: FormLine) => f.return ?? (await gst.open(id, f.form, f.on)).id;
  const close = () => {
    const back = open && "back" in open ? open.back : "";
    setOpen(null); refresh();
    if (back) setTimeout(() => table.current?.querySelector<HTMLElement>(`[data-line="${CSS.escape(back)}"]`)?.focus(), 0);
  };
  const goTo = (day: string, of = "") => setAt({ ...(day ? { on: day } : {}), ...(of ? { type: of } : {}) });
  /** The month that is looked at, when the return is that of the whole quarter. */
  const month = s?.payment?.on;
  const openLine = (f: FormLine, line: ScheduleLine) => {
    if (line.kind === "purchases") return nav(`/gst/${id}/reconcile?${new URLSearchParams({ on: f.on, only: line.key })}`);
    run(async () => {
      const ret = await made(f);
      if (!f.return) refresh();
      if (line.kind === "view") return setOpen({ kind: "view", ret, key: line.key, back: lineKey(f, line) });
      setOpen({ kind: line.kind as "grid" | "form", ret, key: line.key, form: f.form, on: f.on, month: f.on !== s?.on ? month : undefined, back: lineKey(f, line) });
    });
  };
  /** The tables beside the open one, as this screen shows them. */
  const around = (at: { form: string; on: string; key: string }) => {
    const f = s?.forms.find((x) => x.form === at.form && x.on === at.on), all = (f?.schedules ?? []).filter((l) => l.shown && (l.kind === "grid" || l.kind === "form")), i = all.findIndex((l) => l.key === at.key);
    if (!f || i < 0) return undefined;
    return { prev: all[i - 1], next: all[i + 1], go: (key: string) => { refresh(); openLine(f, all.find((l) => l.key === key)!); } };
  };
  /** The steps of a return on its way to the portal. `auto`: the step the button asked for. */
  const steps = (f: FormLine, auto?: string) => run(async () => { const ret = await made(f); if (!f.return) refresh(); setOpen({ kind: "filing", ret, auto }); });
  const act = (f: FormLine, a: Action) => {
    if (a.code === "step") steps(f, a.step);
    else if (a.code === "file") run(async () => { const ret = await made(f); setOpen({ kind: "filed", form: { ...f, return: ret } }); });
    else if (a.code === "unfile") setOpen({ kind: "unfiled", form: f });
    else if (a.code === "move" && confirm(`${a.label}?`)) run(async () => {
      const r = await gst.move(f.return!, f.form === "IFF" ? undefined : month);
      setSaid([`${r.moved} document${r.moved === 1 ? "" : "s"} moved to ${r.to}.`, ...(r.stayed.length ? [`Not moved, because they are there already: ${r.stayed.join(", ")}.`] : [])]);
      refresh();
    });
  };
  /** After an annual return: GSTR-9C is begun, or a DRC-03 with the amounts that are still to be paid. */
  const follow = (f: FormLine, step: ChainStep) => {
    if (step.code === "DRC03") setOpen({ kind: "challans", start: step.breakup && !step.challan ? { cause: "ANNUAL_RETURN", span: "YEAR", on: step.on ?? f.on, breakup: step.breakup } : undefined });
    else run(async () => { if (!step.return) await gst.open(id, step.code, f.on); setOpen(null); refresh(); setTimeout(() => table.current?.querySelector<HTMLElement>(`[data-form="${step.code}"]`)?.scrollIntoView({ block: "center" }), 400); });
  };
  const takeIn = (f: FormLine, first?: "PORTAL") => setOpen({ kind: "import", title: `Import into ${f.name}, ${f.period}`, offers: f.imports, notConnected: f.not_connected, first });
  /** An item of the menu Forms. */
  const fromMenu = (go: Go) => {
    const f = s?.forms.find((x) => x.form === go.form && (!go.on || x.on === go.on));
    setOpen(null);
    switch (go.to) {
      case "steps": return f && steps(f);
      case "import": return f && takeIn(f, "PORTAL");
      case "line": { const line = f?.schedules.find((l) => l.key === go.line); return f && line && openLine(f, line); }
      case "form": return setTimeout(() => table.current?.querySelector<HTMLElement>(`[data-form="${go.form}"]`)?.scrollIntoView({ block: "center" }), 100);
      case "paper": return setOpen({ kind: "paper", paper: go.kind!, on: go.on!, type: go.type ?? s?.type ?? "" });
      case "page": return nav(go.path!);
      case "period": return goTo(go.on!, go.type);
      case "year": return setOpen({ kind: "year" });
      case "tasks": return setOpen({ kind: "tasks", form: go.kind! });
      case "challans": return setOpen({ kind: "challans" });
      case "remarks": return setOpen({ kind: "remarks", back: "remarks" });
      case "guide": return setOpen({ kind: "guide" });
      case "fetch": return f && run(async () => {
        const got = await gst.askSaved(await made(f));
        if (got.waiting) setOpen({ kind: "signIn", ask: got.waiting }); else { setSaid([`${f.name}, ${f.period}: fetched. What the portal has saved is shown beside the figures here.`]); refresh(); }
      });
    }
  };
  // sent here to fetch what the portal holds, before sales are entered or imported
  const wanted = at.get("fetch");
  useEffect(() => {
    const f = wanted && s ? s.forms.find((x) => x.form === wanted && x.imports.length > 0) : undefined;
    if (!f) return;
    takeIn(f, "PORTAL");
    const rest = new URLSearchParams(at);
    rest.delete("fetch");
    setAt(rest, { replace: true });
  }, [wanted, !s]); // eslint-disable-line react-hooks/exhaustive-deps
  // what was kept while nobody looked (an error report that came in, rows the portal deleted) is opened by itself, once
  const unseen = (s?.forms ?? []).flatMap((f) => f.filing?.unseen ?? []).filter((k) => !shown.current.has(k.id));
  useEffect(() => {
    if (open !== null || kept !== null || !unseen.length) return;
    shown.current.add(unseen[0].id);
    setKept(unseen[0].id);
  }, [unseen.map((k) => k.id).join(), open === null, kept]); // eslint-disable-line react-hooks/exhaustive-deps
  // an upload the portal has not answered: a connection is asked by itself, nobody refreshes
  const asked = (s?.forms ?? []).filter((f) => f.filing?.waiting && f.filing.by_hand === false && f.filing.request);
  const next = asked.map((f) => `${f.filing!.request}${f.filing!.due}${f.filing!.poll_after}`).join();
  useEffect(() => {
    if (!asked.length || open !== null) return;
    const due = asked.find((f) => f.filing!.due);
    const at = Math.min(...asked.map((f) => (f.filing!.poll_after ? new Date(f.filing!.poll_after).getTime() - Date.now() + 1000 : 20000)));
    const t = setTimeout(() => { (due ? gst.check(due.filing!.request!).catch(() => {}) : Promise.resolve()).then(refresh); }, due ? 1500 : Math.max(5000, Math.min(60000, at)));
    return () => clearTimeout(t);
  }, [next, open === null]); // eslint-disable-line react-hooks/exhaustive-deps
  /** Arrows go through what can be opened; Enter and F11 open it. */
  const onKey = (e: React.KeyboardEvent) => {
    const el = e.target as HTMLElement;
    if (e.key === "F11") { e.preventDefault(); if (!e.repeat) el.closest<HTMLElement>("tr[data-line]")?.querySelector<HTMLElement>(".dots")?.click(); return; }
    if (e.key === "F12") { e.preventDefault(); return; }
    if (el.tagName !== "TR") return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (!e.repeat) el.querySelector<HTMLElement>(".dots")?.click(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const all = [...(table.current?.querySelectorAll<HTMLElement>("tr[data-line]") ?? [])];
      all[all.indexOf(el) + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
    }
  };

  if (!s) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const r = s.registration, cols = s.columns;
  const shared = { s, cols, nav, onOpen: openLine, onAct: act, onSteps: steps, onFollow: follow, run, made, refresh, setOpen, onImport: takeIn, onError: setError };
  const waiting = s.forms.filter((f) => f.filing?.waiting);
  const hidden = s.settings.filter((x) => x.value === "no");
  return (
    <div className={`gst-page${q.isPlaceholderData ? " stale" : ""}`}>
      <div className="gst-main">
        <header className="gst-head">
          <Link to="/gst" className="muted">GST</Link><span className="muted">/</span>
          <Link to={`/clients/${r.client}`} className="who">{r.client_name}</Link>
          {r.others.length ? <select className="select" aria-label="GSTIN" value={r.id} onChange={(e) => nav(`/gst/${e.target.value}${at.size ? `?${at}` : ""}`)}><option value={r.id}>{r.gstin}</option>{r.others.map((o) => <option key={o.id} value={o.id}>{o.gstin}</option>)}</select> : <b>{r.gstin}</b>}
          <span className="muted">{r.state}</span>{s.kind && <span className="badge indigo">{s.kind}</span>}{s.scheme && <span className="badge teal">{s.scheme}</span>}{r.status !== "Active" && <span className="badge warn">{r.status}</span>}
          <span className="grow" />
          {s.surface !== "NONE" && <button className="btn sm primary" data-forms onClick={() => setOpen({ kind: "menu" })}>Forms{s.tasks.open > 0 && <span className={`count-dot${s.tasks.late ? " late" : ""}`} title={`${s.tasks.open} to be filled in on the portal${s.tasks.late ? `, ${s.tasks.late} late` : ""}`}>{s.tasks.open}</span>}</button>}
          <Link className="btn sm" to={`/gst/${id}/home?fy=${s.fy}`}>Home page</Link><button className="btn sm" onClick={() => setOpen({ kind: "challans" })}>Challans</button><button className="btn sm" onClick={() => setOpen({ kind: "imports" })}>Imports</button><Link className="btn sm" to={`/gst/masters/${r.client}`}>Masters</Link><button className="btn sm" onClick={() => setOpen({ kind: "details" })}>GSTIN details</button>
        </header>
        <nav className="periods" aria-label="Period">
          <select className="select" aria-label="Financial year" value={s.fy} onChange={(e) => { const end = `${Number(e.target.value.slice(0, 4)) + 1}-03-31`; goTo(end > today() ? today() : end); }}>{!s.years.includes(s.fy) && <option>{s.fy}</option>}{s.years.map((y) => <option key={y}>{y}</option>)}</select>
          {s.nav.map((n) => <button key={`${n.on}${n.type}`} className={`period${n.selected ? " on" : ""}${n.return_here ? "" : " only-pay"}`} aria-current={n.selected ? "true" : undefined} title={n.return_here ? undefined : "No return for this month, only a payment"} onClick={() => goTo(n.on, n.type)}>{n.label}</button>)}
        </nav>
        {error && <div className="alert err" role="alert">{error}</div>}
        {said.map((x) => <div key={x} className="alert info" role="status">{x}</div>)}
        {waiting.map((f) => <div key={lineKey(f)} className="alert warn row unresolved" role="status" data-waiting={f.form}>
          <span className="grow"><b>{f.name}, {f.period}:</b> uploaded{f.filing!.since && ` on ${dmyTime(f.filing!.since)}`}, and the portal's answer is not here yet. Nothing in it can be changed until it is.</span>
          <button className="btn sm primary" onClick={() => steps(f, f.filing!.next.code)}>{f.filing!.by_hand ? f.filing!.next.label : "Check now"}</button></div>)}
        {s.message && <div className="alert info period-note">{s.message}{s.return_on && <button className="btn sm" onClick={() => goTo(s.return_on!)}>Go to the return of the quarter</button>}</div>}
        {s.season && <div className="alert info period-note" data-season>{s.season}</div>}
        {s.quarterly_note && <div className="muted small quarterly-note">Note: {s.quarterly_note} (<Link to={`/gst/${id}/home?fy=${s.fy}`}>home page</Link>).</div>}
        {s.surface !== "NONE" && (
          <div className="gst-scroll" onKeyDown={onKey}>
            <table className="gst-table" ref={table}>
              <colgroup><col /><col className="c-ref" /><col className="c-count" />{cols.map((c) => <col key={c.name} className="c-amt" />)}<col className="c-stage" /><col className="c-open" /></colgroup>
              <thead><tr><th>Particulars</th><th>Table</th><th className="num">Rows</th>{cols.map((c) => <th key={c.name} className="num">{c.label}</th>)}<th>Filing stage</th><th /></tr></thead>
              {s.yearly && <tbody data-form="YEARDATA"><tr className="line pick" data-line="yeardata" tabIndex={0} onDoubleClick={() => setOpen({ kind: "year", back: "yeardata" })}><th scope="row" colSpan={4 + cols.length}><b>Download GSTR-1 &amp; 3B Annual data</b> <span className="muted small">which returns and statements of the year are here</span></th>
                <td><Dots label="GSTR-1 & 3B annual data" onClick={() => setOpen({ kind: "year", back: "yeardata" })} /></td></tr></tbody>}
              {s.surface === "COMPOSITION" ? <Composition {...shared} /> : s.forms.map((f) => <FormRows key={lineKey(f)} f={f} {...shared} />)}
              {s.yearly?.map((y) => <YearlyRows key={y.key} y={y} cols={cols} setOpen={setOpen} />)}
              {s.payment && <tbody>
                <tr className="form"><th colSpan={4 + cols.length} scope="rowgroup"><div className="form-title"><b>{s.payment.label}</b>
                  <span className={`status${s.payment.due_date && !s.payment.paid_on && s.payment.due_date < today() ? " late" : ""}`}>{s.payment.paid_on ? `Paid on ${dmy(s.payment.paid_on)}: Rs ${inr(s.payment.amount)}, ${s.payment.method}` : s.payment.due_date ? `Due on ${dmy(s.payment.due_date)}` : ""}</span>
                  <span className="grow" /><button className="btn sm primary" onClick={() => setOpen({ kind: "payment", back: "payment" })}>e-Payment (PMT-06)</button></div></th><td /></tr>
                <tr data-line="payment" className="line" tabIndex={0} onDoubleClick={() => setOpen({ kind: "payment", back: "payment" })}><th scope="row">Tax for the month: Fixed Sum Method or Self-assessment</th><td /><td />{cols.map((c) => <td key={c.name} />)}<td className="stage">{s.payment.paid_on ? "Paid" : "Not paid"}</td><td><Dots label={s.payment.label} onClick={() => setOpen({ kind: "payment", back: "payment" })} /></td></tr>
              </tbody>}
              {s.remarks && <tbody data-form="REMARKS"><tr data-line="remarks" className="line remarks-line" tabIndex={0} onDoubleClick={() => setOpen({ kind: "remarks", back: "remarks" })}>
                <th scope="row"><b>Footnotes / Pending issues</b> <span className="muted small">{[s.remarks.footnotes && `${s.remarks.footnotes} footnote${s.remarks.footnotes === 1 ? "" : "s"}`, s.remarks.pending && `${s.remarks.pending} pending issue${s.remarks.pending === 1 ? "" : "s"}${s.remarks.pending - s.remarks.open ? `, ${s.remarks.pending - s.remarks.open} cleared` : ""}`].filter(Boolean).join(" · ") || "none written yet"}</span></th>
                <td /><td className="num">{s.remarks.footnotes + s.remarks.pending || ""}</td>{cols.map((c) => <td key={c.name} />)}<td className="stage" data-stage={s.remarks.open ? "OPEN" : ""}>{s.remarks.open ? `${s.remarks.open} open` : s.remarks.pending ? "All cleared" : ""}</td><td><Dots label="Footnotes / Pending issues" onClick={() => setOpen({ kind: "remarks", back: "remarks" })} /></td></tr></tbody>}
            </table>
          </div>
        )}
        <footer className="sheet-foot"><div className="help-keys"><span><span className="kbd">↑ ↓</span> move</span><span><span className="kbd">Enter</span> or <span className="kbd">F11</span> open a schedule</span><span><span className="kbd">F12</span> or <span className="kbd">Esc</span> close it</span></div></footer>
      </div>
      <aside className="side">
        <div className="card stack" style={{ padding: "10px 12px" }}>
          <h3>{s.surface === "COMPOSITION" ? "Pending issues" : "To look at"}</h3>
          {s.issues.map((i, n) => {
            const f = s.forms.find((x) => x.return === i.return && x.form === i.form), line = f?.schedules.find((x) => x.key === i.schedule);
            const inside = <><span className="code">{f?.name ?? i.form}</span>{i.text}</>;
            if (f && i.compare) return <button key={n} className={`issue go ${i.level}`} data-compare={i.compare} onClick={() => nav(`/gst/${id}/comparison?on=${f.on}`)}>{inside} <u>See the comparison</u></button>;
            if (f && i.drift && i.return) return <button key={n} className={`issue go ${i.level === "note" ? "info" : i.level}`} onClick={() => setOpen({ kind: "drift", ret: i.return!, form: f })}>{inside} <u>See what changed</u></button>;
            const level = i.level === "note" ? "info" : i.level;
            return f && line ? <button key={n} className={`issue go ${level}`} onClick={() => openLine(f, line)}>{inside}</button> : <div key={n} className={`issue ${level}`}>{inside}</div>;
          })}
          {!s.issues.length && <div className="muted small">Nothing open.</div>}
        </div>
        {s.waiting_imports.length > 0 && <div className="card stack" style={{ padding: "10px 12px" }}>
          <h3>Imports not finished</h3>
          {s.waiting_imports.map((i) => <Link key={i.id} className="issue go info" to={`/gst/imports/${i.id}`}><span className="code">{i.form_label}, {i.period}</span>{i.kind_label}: {i.status_label.toLowerCase()}</Link>)}
        </div>}
        {s.inward.map((w) => <div key={w.source} className="card stack" style={{ padding: "10px 12px" }}>
          <h3>{w.label}</h3>
          <div className="muted small">{w.period}: {w.count ? `${w.count} document${w.count === 1 ? "" : "s"}` : "nothing taken in yet"}</div>
          <div className="row" style={{ flexWrap: "wrap" }}>{w.count > 0 && <button className="btn sm" onClick={() => setOpen({ kind: "inward", source: w.source, on: w.on })}>Show</button>}{w.source === "GSTR2A" && <Link className="btn sm" to={`/gst/${id}/only-in-2a?on=${w.on}`}>Only in GSTR-2A</Link>}{w.imports.length > 0 && <button className="btn sm" onClick={() => setOpen({ kind: "import", title: `${w.label}, ${w.period}`, offers: w.imports, notConnected: s.forms.find((f) => f.not_connected)?.not_connected ?? NOT_CONNECTED })}>Import</button>}</div>
        </div>)}
        <div className="card stack" style={{ padding: "10px 12px" }}>
          <h3>Columns</h3>
          {s.settings.map((x) => <div key={x.key} className="small">{x.label} <b>{x.value_label}</b> <span className={`badge${x.differs ? " warn" : ""}`}>{x.scope_label}</span></div>)}
          {hidden.length > 0 && <div className="muted small">A column that is not applicable is left out, unless there is an amount in it.</div>}
          <Link className="small" to={`/clients/${r.client}#gst-settings`}>Change it for this client</Link>
        </div>
        {s.footnotes && <div className="card stack" style={{ padding: "10px 12px" }}><h3>Footnotes</h3>{s.footnotes.map((n) => <div key={n} className="muted small">{n}</div>)}</div>}
      </aside>
      {open?.kind === "grid" && <GstSchedule key={`${open.ret}${open.key}`} reg={id} form={open.form} on={open.on} ret={open.ret} scheduleKey={open.key} month={open.month} around={around(open)} onClose={close} onChanged={() => {}} onImported={(i) => nav(`/gst/imports/${i}`)}
        onFetch={() => { const f = s.forms.find((x) => x.form === open.form); if (f) takeIn(f, "PORTAL"); }} onKept={(k) => { shown.current.add(k); setKept(k); }}
        onFiling={s.forms.some((x) => x.return === open.ret && x.filing) ? () => { refresh(); setOpen({ kind: "filing", ret: open.ret }); } : undefined} />}
      {open?.kind === "filing" && <GstFiling key={open.ret} ret={open.ret} auto={open.auto} onNext={(step) => { const f = s.forms.find((x) => x.return === open.ret); if (f) follow(f, step); }} onClose={() => { setOpen(null); refresh(); }} />}
      {open?.kind === "view" && <GstAnnual ret={open.ret} view={open.key} onClose={close} />}
      {open?.kind === "menu" && <GstForms reg={id} on={s.on ?? on} type={s.type ?? type} onGo={fromMenu} onClose={() => setOpen(null)} />}
      {open?.kind === "guide" && <GstGuide reg={id} on={s.on ?? on} type={s.type ?? type} onClose={() => setOpen(null)} />}
      {open?.kind === "paper" && <GstPaper reg={id} kind={open.paper} on={open.on} type={open.type} onClose={() => setOpen(null)} />}
      {open?.kind === "tasks" && <GstTasks reg={id} on={s.on ?? on} type={s.type ?? type} first={open.form} onClose={() => { setOpen(null); refresh(); }} />}
      {open?.kind === "year" && <GstYearData reg={id} on={s.on ?? on} onGoTo={(day, of) => { setOpen(null); goTo(day, of); }} onClose={close} />}
      {open?.kind === "yearly" && <Yearly key={open.key + open.part} reg={id} which={open.key} on={s.on ?? on} part={open.part} onClose={close} />}
      {open?.kind === "signIn" && <SignInDialog ask={open.ask} onLater={() => { setOpen(null); refresh(); }} onDone={() => { setOpen(null); setSaid(["Fetched. What the portal has saved is shown beside the figures here."]); refresh(); }} />}
      {open?.kind === "challans" && <ChallanBook reg={id} start={open.start} onClose={() => { setOpen(null); refresh(); }} />}
      {kept !== null && <GstKept key={kept} id={kept} more={unseen.filter((k) => k.id !== kept).length} onClose={() => { setKept(null); refresh(); }} />}
      {open?.kind === "import" && <GstImportDialog reg={id} title={open.title} offers={open.offers} notConnected={open.notConnected} first={open.first} onClose={() => setOpen(null)} onDone={(i) => nav(`/gst/imports/${i.id}`)} />}
      {open?.kind === "drift" && <GstDrift ret={open.ret} onClose={() => setOpen(null)} onOpen={(key) => { const line = open.form.schedules.find((x) => x.key === key); if (line) openLine(open.form, line); }} />}
      {open?.kind === "inward" && <GstInward reg={id} source={open.source} on={open.on} onClose={() => setOpen(null)} />}
      {open?.kind === "imports" && <ImportList reg={id} onClose={() => setOpen(null)} onGo={(i) => nav(`/gst/imports/${i}`)} />}
      {open?.kind === "form" && <GstForm key={`${open.ret}${open.key}`} ret={open.ret} formKey={open.key} around={around(open)} onClose={close} onChanged={() => {}} onGo={(to) => { if (to === "reconcile") nav(`/gst/${id}/reconcile?on=${open.on}`); }} />}
      {open?.kind === "payment" && s.payment && <GstPayment reg={id} on={s.payment.on} title={s.payment.label} onClose={close} onChanged={() => {}} />}
      {open?.kind === "choice" && <SchedulePicker form={open.form} part={open.part} onClose={close} onSave={async (schedules) => { const now = await gst.options(await made(open.form), { schedules, part: open.part }); setSaid(now.notes); close(); }} />}
      {open?.kind === "remarks" && <GstRemarks reg={id} on={s.on ?? on} type={s.type ?? type} found={s.issues.map((i) => i.text)} onClose={close} />}
      {open?.kind === "filed" && <FiledDialog form={open.form} onClose={() => { setOpen(null); refresh(); }} onSave={async (day, arn) => { await gst.filed(open.form.return!, day, arn); setOpen(null); refresh(); }} />}
      {open?.kind === "unfiled" && <NotFiledDialog form={open.form} onClose={() => setOpen(null)} onSave={async (reason) => { await gst.notFiled(open.form.return!, reason); setOpen(null); refresh(); }} />}
      {open?.kind === "details" && <GstinDetails id={id} onClose={() => setOpen(null)} />}
      {open?.kind === "settings" && open.form.return && (
        <div className="overlay" onMouseDown={() => setOpen(null)}>
          <div className="drawer" role="dialog" aria-label="Settings of this return" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); setOpen(null); } }}>
            <div className="drawer-head"><h2 className="grow">{open.form.name} {open.form.period} <span className="muted small">columns of this return only</span></h2><button className="btn ghost" autoFocus aria-label="Close" onClick={() => setOpen(null)}>✕</button></div>
            <div className="drawer-body"><GstSettings scope="return" ret={open.form.return} locked={!!open.form.lock} /></div>
          </div>
        </div>
      )}
    </div>
  );
}

const NOT_CONNECTED = "";

interface Shared {
  s: Screen; cols: Screen["columns"]; nav: (to: string) => void; onOpen: (f: FormLine, line: ScheduleLine) => void; onAct: (f: FormLine, a: Action) => void; onSteps: (f: FormLine, auto?: string) => void; onFollow: (f: FormLine, step: ChainStep) => void; run: (fn: () => Promise<unknown>) => void; made: (f: FormLine) => Promise<number>; refresh: () => void; setOpen: (o: Open) => void; onImport: (f: FormLine) => void; onError: (text: string) => void;
}

const Dots = ({ label, onClick }: { label: string; onClick: () => void }) => <button className="dots" tabIndex={-1} title="Open (F11)" aria-label={`Open ${label}`} onClick={(e) => { e.stopPropagation(); onClick(); }}>…</button>;
const amount = (v: string | null | undefined) => (v === null || v === undefined ? "" : inr(v));

/** Due, late or filed. */
function Status({ f }: { f: FormLine }) {
  if (f.filed_on) return <span className="badge ok">Filed on {dmy(f.filed_on)}{f.arn && `, ${f.arn}`}</span>;
  if (f.form === "GSTR1A" && f.due_date) return <span className="muted small">Optional. Before GSTR-3B is filed (due on {dmy(f.due_date)})</span>; // it has no due date of its own
  if (!f.due_date) return f.optional ? <span className="muted small">Optional</span> : null;
  return <span className={`status${f.due_date < today() && !f.optional ? " late" : ""}`}>{f.optional && "Optional. "}{f.due_date < today() ? "Was due" : "Due"} on {dmy(f.due_date)}</span>;
}

function Actions({ f, s, onAct }: { f: FormLine } & Pick<Shared, "s" | "onAct">) {
  return <>{f.actions.map((a) => {
    const barred = a.code === "unfile" && !s.can_undo_filed;
    // the one button of a return on its way to the portal: its label is the step it is at
    if (a.code === "step") return <span key={a.code} title={a.enabled ? a.hint || undefined : a.why}><button className="btn sm primary the-step" data-step={a.step} disabled={!a.enabled} onClick={() => onAct(f, a)}>{a.label}</button></span>;
    return <span key={a.code} title={barred ? "Only a reviewer or partner does this" : a.enabled ? undefined : a.why}><button className={`btn sm${a.code === "file" && a.enabled ? " primary" : ""}`} disabled={!a.enabled || barred} onClick={() => onAct(f, a)}>{a.label}</button></span>;
  })}</>;
}

/** Where the return stands on its way to the portal. It opens the steps, the uploads and what is kept. */
function Stands({ f, onSteps }: { f: FormLine } & Pick<Shared, "onSteps">) {
  const g = f.filing;
  if (!g) return null;
  const at = g.steps.find((x) => x.current);
  const tone = g.state === "COMPLETED" || g.state === "FILED" ? "ok" : g.state === "PROCESSED_WITH_ERROR" ? "err" : g.waiting ? "warn" : "indigo";
  return <button className={`badge state go ${tone}`} data-state={g.state} title="The steps, every upload and what is kept with this return" onClick={() => onSteps(f)}>{g.state_label}{at && ` · step ${at.no} of ${g.steps.length}`}</button>;
}

/** GSTR-2B against the books. One button: what it does goes by what is there, so there is no wrong one to choose. */
function Reconcile({ f, s, nav, onImport }: { f: FormLine } & Pick<Shared, "s" | "nav"> & { onImport: (f: FormLine, first?: "PORTAL") => void }) {
  const r = f.reconcile!, id = s.registration.id;
  return <button className="btn sm primary" data-action={r.action} onClick={() => (r.action === "FETCH" ? onImport(f, "PORTAL") : nav(`/gst/${id}/reconcile?on=${f.on}`))}>{r.label}</button>;
}

/** Where the reconciliation stands, in one line. */
function Standing({ f }: { f: FormLine }) {
  const r = f.reconcile!, some = r.counts.filter((c) => c.count);
  return <div className="muted small">{[r.fetched_said || "Not fetched yet", `${r.books || "no"} purchase${r.books === 1 ? "" : "s"} in the books`, ...some.map((c) => `${c.label} ${c.count}`), r.waiting ? `${r.waiting} pending from before` : "", r.completed_at ? `completed: net ITC is in GSTR-3B` : r.begun ? `not completed${r.open ? `, ${r.open} without an answer` : ""}` : ""].filter(Boolean).join(" · ")}</div>;
}

/** How far the Invoice Management System is for this period. A GSTR-2B that is older than the last answer is no longer the right one. */
function Answers({ n }: { n: NonNullable<FormLine["ims"]> }) {
  const some = [[n.open, "without an answer"], [n.accept, "accepted"], [n.reject, "rejected"], [n.pending, "pending"], [n.unsent, "not on the portal yet"], [n.waiting, "pending from before"]].filter(([c]) => c);
  return <>{(n.count > 0 || n.waiting > 0) && <div className="muted small">Invoice Management System: {n.count} document{n.count === 1 ? "" : "s"}{some.map(([c, l]) => `, ${c} ${l}`)}</div>}{n.out_of_date && <div className="alert warn small" data-outdated>{n.out_of_date}</div>}</>;
}

/** What can be brought into a form without typing, and how it gets out to Excel. */
function Transfer({ f, s, onImport, setOpen, onError }: { f: FormLine } & Pick<Shared, "s" | "onImport" | "setOpen" | "onError">) {
  return <>
    {f.documents && f.documents.count > 0 && <button className="btn sm" onClick={() => setOpen({ kind: "inward", source: f.documents!.source, on: f.documents!.on })}>Show {f.documents.count} document{f.documents.count === 1 ? "" : "s"}</button>}
    {f.imports.length > 0 && !f.reconcile && <button className="btn sm" onClick={() => onImport(f)}>Import…</button>}
    {f.excel && <GstExcel reg={s.registration.id} form={f.form} on={f.on} what={f.name} locked={!!f.lock} onError={onError} />}
  </>;
}

function Amounts({ of, cols }: { of: Partial<Record<string, unknown>> | null; cols: Screen["columns"] }) {
  return <>{cols.map((c) => <td key={c.name} className="num">{amount(of?.[c.name] as string | null | undefined)}</td>)}</>;
}

function Line({ f, line, cols, onOpen }: { f: FormLine; line: ScheduleLine } & Pick<Shared, "cols" | "onOpen">) {
  return (
    <tr className="line" data-line={lineKey(f, line)} tabIndex={0} onDoubleClick={() => onOpen(f, line)}>
      <th scope="row">{line.label}{line.note && <span className="muted small"> {line.note}</span>}</th><td className="ref">{line.ref}</td><td className="num">{line.count || ""}</td><Amounts of={line as unknown as Record<string, unknown>} cols={cols} />
      <td className="stage" data-stage={line.stage?.code ?? ""}>{line.stage?.label}</td><td><Dots label={line.label} onClick={() => onOpen(f, line)} /></td>
    </tr>
  );
}

function FormRows({ f, ...x }: { f: FormLine } & Shared) {
  const { cols, run, made, refresh, setOpen } = x;
  const left = f.schedules.filter((l) => !l.shown).length, asked = f.form === "GSTR1A"; // a tick-box: the form is there when it is needed only
  const ticks = f.choice?.filter((c) => c.group) ?? [], choice = f.choice && f.choice.length > 0 && !f.lock;
  const steps = f.filing || f.actions.some((a) => a.code === "step"), whole = f.reconcile ? () => x.nav(`/gst/${x.s.registration.id}/reconcile?on=${f.on}`) : steps ? () => x.onSteps(f) : undefined;
  const pick = (part: "amend" | "items", label: React.ReactNode, note: string, count: number) => { const back = `${lineKey(f)}*${part}`, go = () => setOpen({ kind: "choice", form: f, part, back }); return (
    <tr className="line pick" data-line={back} data-pick={part} tabIndex={0} onDoubleClick={go}><th scope="row" colSpan={4 + cols.length}>{label} <span className="muted small">{note}{count > 0 && ` · ${count} amended here`}</span></th><td><Dots label={part === "amend" ? ticks[0].group! : "the list of items"} onClick={go} /></td></tr>); };
  const { start } = f; // GSTR-1A is there when it is needed only: it has to be started
  return (
    <tbody data-form={f.form}>
      <tr className="form"><th colSpan={4 + cols.length} scope="rowgroup"><div className="form-title">
        {asked ? <label className="form-tick" title={start ? start.why || undefined : f.removable ? undefined : "There is something in it, so it stays"}><input type="checkbox" name="GSTR1A" checked={!start} disabled={start ? !start.can : !f.removable} onChange={() => run(async () => { if (start) await made(f); else await gst.close(f.return!); refresh(); })} /><b>{f.label}</b></label> : <b>{f.label}</b>}
        <Status f={f} /><Stands f={f} {...x} /><span className="grow" />
        {f.return && f.schedules.length > 0 && <button className="btn sm" onClick={() => setOpen({ kind: "settings", form: f })}>Columns</button>}
        {start && !asked && <button className="btn sm" disabled={!start.can} title={start.why} onClick={() => run(async () => { await made(f); refresh(); })}>Start {f.name}</button>}
        {f.removable && f.return && !asked && <button className="btn sm danger" onClick={() => run(async () => { await gst.close(f.return!); refresh(); })}>Take {f.name} away</button>}
        <Transfer f={f} {...x} />
        {f.reconcile && <Reconcile f={f} {...x} />}
        {f.ims && <button className="btn sm" data-ims title="Accept, reject or keep pending what the suppliers declared, before GSTR-2B is made of it" onClick={() => x.nav(`/gst/${x.s.registration.id}/ims?on=${f.on}`)}>Invoice Management System</button>}
        {f.form === "GSTR3B" && <button className="btn sm" title="What the department compares by itself, before anything is filed" onClick={() => x.nav(`/gst/${x.s.registration.id}/comparison?on=${f.on}`)}>GSTR-1, 2B &amp; 3B comparison</button>}
        <Actions f={f} {...x} />
      </div>{f.reconcile && <Standing f={f} />}{f.ims && <Answers n={f.ims} />}{[...new Set([f.note, ...f.notes, start?.why])].filter(Boolean).map((n) => <div key={n} className="muted small">{n}</div>)}
        {f.next_forms && f.next_forms.length > 0 && <NextForms steps={f.next_forms} onGo={(step) => x.onFollow(f, step)} />}</th><td>{whole && <Dots label={f.label} onClick={whole} />}</td></tr>
      {f.autofill && <tr className="ask"><td colSpan={4 + cols.length}><YesNo label={f.autofill.label} on={f.autofill.on} disabled={!!f.lock || (!f.autofill.available && !f.autofill.on)} why={f.autofill.why}
        onChange={(on) => { if (!on || confirm("Take the outward supplies from the filed GSTR-1? What was typed in those rows is replaced.")) run(async () => { await gst.options(await made(f), { autofill: on }); refresh(); }); }} /></td><td /></tr>}
      {!start && f.optional_items && (f.optional_items.schedules.length > 0 || f.optional_items.rows.length > 0) && <tr className="ask"><td colSpan={4 + cols.length}><YesNo label={f.optional_items.label} on={f.optional_items.on} disabled={!!f.lock}
        why={`Optional for FY ${x.s.fy}: ${[...f.optional_items.schedules, ...(f.optional_items.rows.length ? [`${f.optional_items.rows.length} row${f.optional_items.rows.length === 1 ? "" : "s"} (${f.optional_items.rows.slice(0, 12).join(", ")}${f.optional_items.rows.length > 12 ? "…" : ""})`] : [])].join(", ")}`}
        onChange={(on) => run(async () => { await gst.options(await made(f), { optional_items: on }); refresh(); })} /></td><td /></tr>}
      {!start && f.with_9c !== undefined && <tr className="ask"><td colSpan={4 + cols.length}><div className="yes-no"><span>Does GSTR-9C have to be furnished?</span>
        <select className="select" aria-label="Does GSTR-9C have to be furnished?" value={f.with_9c === null ? "" : f.with_9c ? "yes" : "no"} disabled={!!f.lock} onChange={(e) => { const v = e.target.value; run(async () => { await gst.options(await made(f), { with_9c: v === "" ? null : v === "yes" }); refresh(); }); }}><option value="">Not said yet</option><option value="no">No</option><option value="yes">Yes</option></select>
        <span className="muted small">The aggregate turnover of the year is not known here, so it has to be said.</span></div></td><td /></tr>}
      {choice && ticks.length > 0 && pick("amend", ticks[0].group, ticks.some((t) => t.on) ? ticks.filter((t) => t.on).map((t) => t.label).join(", ") : "none ticked", ticks.reduce((n, t) => n + (t.count ?? 0), 0))}
      {choice && pick("items", "{Click here to select items}", left ? `${left} more table${left === 1 ? "" : "s"}` : "every table is shown", 0)}
      {!start && f.schedules.filter((l) => l.shown).map((l) => <Line key={l.key} f={f} line={l} {...x} />)}
      {f.total && <tr className="total"><th scope="row">Total</th><td /><td /><Amounts of={f.total} cols={cols} /><td /><td /></tr>}
    </tbody>
  );
}

/** The books of the year against GSTR-2A or GSTR-2B: B2B, B2B with reverse charge, and the notes. */
function YearlyRows({ y, cols, setOpen }: { y: YearlyLines } & Pick<Shared, "cols" | "setOpen">) {
  return (
    <tbody data-form={y.key}>
      <tr className="form"><th colSpan={4 + cols.length} scope="rowgroup"><div className="form-title"><b>{y.label}</b><span className="muted small">{y.fetched ? "" : "Not fetched yet"}</span></div>
        {y.missing.length > 0 && <div className="muted small">{y.missing.join(" ")}</div>}</th><td /></tr>
      {y.rows.map((r) => { const back = `${y.key}|${r.part}`, go = () => setOpen({ kind: "yearly", key: y.key, part: r.part, back }); return (
        <tr key={r.part} className="line" data-line={back} tabIndex={0} onDoubleClick={go}><th scope="row">{r.label}{r.note && <span className="muted small"> {r.note}</span>}</th><td /><td className="num">{r.count || ""}</td><Amounts of={r as unknown as Record<string, unknown>} cols={cols} /><td className="stage" /><td><Dots label={`${y.label}: ${r.label}`} onClick={go} /></td></tr>); })}
    </tbody>
  );
}

/** A composition taxpayer has four rows, not a short GSTR-1: opting out, the statement, its four quarters, what is pending. */
function Composition(x: Shared) {
  const { s, cols, run, made, refresh, onOpen, onAct } = x;
  const out = s.opt_out!;
  const [asking, setAsking] = useState(false);
  const [from, setFrom] = useState("");
  const nil = (f: FormLine) => f.schedules[0]?.note === "Nil statement";
  const span = 4 + cols.length;
  return (
    <tbody data-form="CMP08">
      <tr className="ask"><td colSpan={span}>
        <YesNo label={out.label} on={out.on || asking} onChange={(on) => {
          if (on) { setAsking(true); setFrom(out.earliest); } else if (asking) setAsking(false);
          else if (confirm("Back in the composition scheme, as if it had not been left?")) run(async () => { await gst.backIn(s.registration.id, out.from!); refresh(); });
        }} why={out.on ? `A regular taxpayer from ${dmy(out.from)}: the returns from then on are GSTR-1 and GSTR-3B.` : asking ? undefined : `For ${out.period}`}>
          {asking && !out.on && <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => { await gst.optOut(s.registration.id, from); setAsking(false); refresh(); }); }}>
            <label className="row">Regular taxpayer from <input className="input" type="date" name="opt_out_from" required min={out.earliest} max={out.latest} value={from} onChange={(e) => setFrom(e.target.value)} /></label><button className="btn sm primary">Opt out</button><button type="button" className="btn sm" onClick={() => setAsking(false)}>Cancel</button></form>}
        </YesNo></td><td /></tr>
      <tr className="form"><th colSpan={span} scope="rowgroup"><b>GST CMP-08 quarterly SA tax statement</b></th><td /></tr>
      {s.forms.map((f) => {
        const line = f.schedules[0];
        return line && (
          <tr key={f.on} className={`line quarter${f.selected ? " now" : ""}`} data-line={lineKey(f, line)} tabIndex={0} onDoubleClick={() => onOpen(f, line)}>
            <th scope="row"><div className="form-title">{f.label}<span className="muted small">{f.period}</span><Status f={f} /><span className="grow" />
              <label className="row small nil">Nil statement? <select className="select" aria-label={`File Nil statement for the quarter? ${f.label}`} value={nil(f) ? "yes" : "no"} disabled={!!f.lock} onDoubleClick={(e) => e.stopPropagation()}
                onChange={(e) => { const yes = e.target.value === "yes"; run(async () => { await gst.options(await made(f), { nil: yes }); refresh(); }); }}><option value="no">No</option><option value="yes">Yes</option></select></label>
              <Actions f={f} s={s} onAct={onAct} /></div></th>
            <td className="ref">{line.ref}</td><td /><Amounts of={line as unknown as Record<string, unknown>} cols={cols} /><td className="stage">{f.filed_on ? "Filed" : ""}</td><td><Dots label={f.label} onClick={() => onOpen(f, line)} /></td>
          </tr>
        );
      })}
    </tbody>
  );
}
