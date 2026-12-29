// The returns of one GSTIN for one period: the menus, the month, and the returns as lines with three columns. Which lines there
// are, what they say and where each leads comes from the server; here is only what happens when something is clicked. A return is
// made when something in it is opened.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { FiledDialog, NotFiledDialog } from "../components/GstDialogs";
import GstAnnual from "../components/GstAnnual";
import { MenuBar, IconBar, MonthPicker } from "../components/GstBar";
import { ChallanBook } from "../components/GstChallans";
import type { VoluntaryStart } from "../components/GstChallans";
import GstDrift from "../components/GstDrift";
import GstFiling from "../components/GstFiling";
import { GstGuide } from "../components/GstForms";
import GstForm from "../components/GstForm";
import GstImportDialog, { SignInDialog } from "../components/GstImportDialog";
import GstInward, { ImportList } from "../components/GstInward";
import GstKept from "../components/GstKept";
import { GstinDetails } from "../components/GstinDialogs";
import GstPaper from "../components/GstPaper";
import GstPayment from "../components/GstPayment";
import GstPurchases from "../components/GstPurchases";
import GstRemarks from "../components/GstRemarks";
import GstRows, { AmendWindow } from "../components/GstRows";
import type { RowsHandle } from "../components/GstRows";
import GstSchedule from "../components/GstSchedule";
import GstSettings from "../components/GstSettings";
import { KeysWindow, ListsWindow, OptOutWindow, SettingsWindow, Small, WayWindow, WorkbookWindow } from "../components/GstSmall";
import GstTasks from "../components/GstTasks";
import { useAsk } from "../components/GstWindow";
import GstYearData from "../components/GstYearData";
import GstYearly from "../components/GstYearly";
import useLostKeys from "../components/useLostKeys";
import { dmyTime, errorText } from "../format";
import { gst } from "../gstApi";
import type { ChainStep, FormLine, Go, MainRow, Offer, SignIn, Way } from "../gstApi";

/** back: the line the cursor goes to when the window is closed */
type Open = { kind: "grid" | "form"; ret: number; key: string; form: string; on: string; month?: string; back: string } | { kind: "purchases"; on: string; table: string; view: string; pending: boolean; back: string } | { kind: "view"; ret: number; key: string; back: string }
  | { kind: "import"; title: string; offers: Offer[]; notConnected: string; first?: { kind?: string; origin?: string }; overwrite?: boolean } | { kind: "inward"; source: string; on: string } | { kind: "drift" | "filed" | "unfiled" | "columns" | "workbook"; form: FormLine; ret: number } | { kind: "filing"; ret: number; auto?: string }
  | { kind: "payment" | "remarks" | "year"; back: string } | { kind: "yearly"; key: string; part: string; back: string } | { kind: "amend"; row: MainRow; back: string } | { kind: "way"; way: Way } | { kind: "challans"; start?: VoluntaryStart } | { kind: "paper"; paper: string; on: string; type: string } | { kind: "tasks"; form: string }
  | { kind: "signIn"; ask: SignIn } | { kind: "guide" | "imports" | "details" | "settings" | "keys" | "lists" | "optout" };
const idOf = (form: string, on: string, key = "") => [form, on, ...(key ? [key] : [])].join("|");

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
  const { ask, asking } = useAsk();
  const shown = useRef(new Set<number>());
  const busy = useRef(false);
  const lines = useRef<RowsHandle>(null);
  useLostKeys("F12", "Escape", "F11");
  useEffect(() => { setError(""); setSaid([]); }, [id, on, type]);

  const refresh = () => qc.invalidateQueries({ queryKey: ["gst-screen"] });
  /** One thing at a time: a second click while a return is being made would make it twice. */
  const run = async (fn: () => Promise<unknown>): Promise<boolean> => {
    if (busy.current) return false;
    busy.current = true; setError(""); setSaid([]);
    try { await fn(); return true; } catch (e) { setError(errorText(e)); return false; } finally { busy.current = false; }
  };
  const find = (form = "", day = "") => s?.forms.find((x) => x.form === form && (!day || x.on === day)) ?? s?.forms.find((x) => x.form === form);
  const made = async (f: FormLine) => f.return ?? (await gst.open(id, f.form, f.on)).id;
  const close = () => {
    const back = open && "back" in open ? open.back : "";
    setOpen(null); refresh();
    if (back) setTimeout(() => lines.current?.to(back), 0);
  };
  const goTo = (day: string, of = "") => { setOpen(null); setAt({ ...(day ? { on: day } : {}), ...(of ? { type: of } : {}) }); };
  /** The month that is looked at, when the return is that of the whole quarter. */
  const month = s?.payment?.on;

  const openLine = (f: FormLine, key: string) => {
    const line = f.schedules.find((x) => x.key === key), back = idOf(f.form, f.on, key);
    if (line?.kind === "purchases") { setOpen({ kind: "purchases", on: f.on, table: key, view: "", pending: false, back }); return; }
    run(async () => {
      const ret = await made(f);
      if (!f.return) refresh();
      setOpen(line?.kind === "view" ? { kind: "view", ret, key, back } : { kind: line?.kind === "form" ? "form" : "grid", ret, key, form: f.form, on: f.on, month: f.on !== s?.on ? month : undefined, back });
    });
  };
  /** The tables beside the open one, in the order of the lines. */
  const around = (form: string, day: string, key: string) => {
    const f = s?.forms.find((x) => x.form === form && x.on === day), all = (s?.rows ?? []).filter((r) => r.go?.to === "line" && r.go.form === form && r.go.on === day && !r.off).map((r) => ({ key: r.go!.line!, label: r.label })), i = all.findIndex((l) => l.key === key);
    return !f || i < 0 ? undefined : { prev: all[i - 1], next: all[i + 1], go: (to: string) => { refresh(); openLine(f, to); } };
  };
  const beside = (which: string, part: string) => {
    const all = (s?.rows ?? []).filter((r) => r.go?.to === "yearly").map((r) => ({ key: r.id, label: r.label })), i = all.findIndex((l) => l.key === `${which}|${part}`);
    return i < 0 ? undefined : { prev: all[i - 1], next: all[i + 1], go: (to: string) => { const r = s!.rows.find((x) => x.id === to); if (r?.go) onGo(r.go, r); } };
  };
  /** The steps of a return on its way to the portal. `auto`: the step that was asked for. */
  const steps = (f: FormLine, auto?: string) => run(async () => { const ret = await made(f); if (!f.return) refresh(); setOpen({ kind: "filing", ret, auto }); });
  /** After an annual return: GSTR-9C is begun, or a DRC-03 with the amounts that are still to be paid. */
  const follow = (f: FormLine, step: ChainStep) => {
    if (step.code === "DRC03") setOpen({ kind: "challans", start: step.breakup && !step.challan ? { cause: "ANNUAL_RETURN", span: "YEAR", on: step.on ?? f.on, breakup: step.breakup } : undefined });
    else run(async () => { if (!step.return) await gst.open(id, step.code, f.on); setOpen(null); await refresh(); lines.current?.to(idOf(step.code, f.on)); });
  };
  const offersOf = (go: Go) => (go.form === "BOOKS" ? find("GSTR2B", go.on)?.books : go.form === "GSTR2A" ? s?.inward.find((w) => w.source === "GSTR2A")?.imports : find(go.form, go.on)?.imports) ?? [];
  const takeIn = (go: Go) => {
    const f = find(go.form === "BOOKS" || go.form === "GSTR2A" ? "GSTR2B" : go.form, go.on), offers = offersOf(go), files = go.form === "BOOKS" ? offers.filter((o) => !o.typed) : offers;
    if (!files.length) return setError("There is nothing to take in here.");
    setOpen({ kind: "import", title: go.form === "BOOKS" ? `Purchases in the books, ${f?.period ?? s?.period}` : go.form === "GSTR2A" ? "GSTR-2A of the year" : `Import into ${f?.name}, ${f?.period}`, offers: files, notConnected: go.form === "BOOKS" ? "" : f?.not_connected ?? "", first: { kind: go.kind, origin: go.origin }, overwrite: go.overwrite });
  };

  /** What a line, a stage, an icon or an entry of a menu leads to. */
  const onGo = (go: Go, row?: MainRow): unknown => {
    const f = go.form ? find(go.form, go.on) : undefined, back = row?.id ?? "", client = s?.registration.client;
    setError("");
    switch (go.to) {
      case "line": return f && openLine(f, go.line!);
      case "steps": { const first = f?.actions.find((a) => a.code === "step"); return f && steps(f, row?.stage?.go === go && first?.enabled ? first.step : undefined); }
      case "reset": return f && steps(f, "reset");
      case "fetch2b": return takeIn({ ...go, to: "import", form: "GSTR2B", origin: "PORTAL" });
      case "yearexcel": return run(() => gst.yearExcel(id, go.key!, s?.on ?? on, "", ""));
      case "import2a": return takeIn({ ...go, form: "GSTR2A", origin: "PORTAL" });
      case "import": return takeIn(go);
      case "excel": return run(() => gst.excel(id, go.form!, go.on!, "", go.data ? "filled" : "empty"));
      case "workbook": return f && run(async () => { const ret = await made(f); if (!f.return) refresh(); await gst.workbook(ret, !!go.data); });
      case "pasteback": return f && run(async () => { const ret = await made(f); if (!f.return) refresh(); setOpen({ kind: "workbook", form: f, ret }); });
      case "paper": return setOpen({ kind: "paper", paper: go.kind!, on: go.on!, type: go.type ?? s?.type ?? "" });
      case "file": return run(() => gst.paperFile(id, go.kind!, go.on!, go.type ?? s?.type ?? "", go.as!));
      case "fetch": return f && run(async () => {
        const got = await gst.askSaved(await made(f));
        if (got.waiting) setOpen({ kind: "signIn", ask: got.waiting }); else { setSaid([`${f.name}, ${f.period}: fetched. What the portal has saved is shown beside the figures here.`]); refresh(); }
      });
      case "filed": return f && run(async () => { setOpen({ kind: "filed", form: f, ret: await made(f) }); });
      case "unfile": return f?.return && setOpen({ kind: "unfiled", form: f, ret: f.return });
      case "drift": return f?.return && setOpen({ kind: "drift", form: f, ret: f.return });
      case "columns": return f?.return && setOpen({ kind: "columns", form: f, ret: f.return });
      case "away": return f?.return && ask(`Take ${f.name}, ${f.period} away?`, "There is nothing in it.").then((yes) => { if (yes) run(async () => { await gst.close(f.return!); refresh(); }); });
      case "move": return f?.return && ask(`${f.actions.find((a) => a.code === "move")?.label}?`).then((yes) => { if (yes) run(async () => {
        const r = await gst.move(f.return!, f.form === "IFF" ? undefined : month);
        setSaid([`${r.moved} document${r.moved === 1 ? "" : "s"} moved to ${r.to}.`, ...(r.stayed.length ? [`Not moved, because they are there already: ${r.stayed.join(", ")}.`] : [])]);
        refresh();
      }); });
      case "online": { // done on the portal: the first step of the return in the menu Forms
        const own = s?.menus?.bar.find((m) => m.key === "forms")?.sub?.find((m) => m.key === (go.form === "CMP08" ? `CMP08|${go.on}` : go.form))?.sub?.find((e) => e.go && ["prepare", "upload"].includes(e.key));
        return own?.go && onGo(own.go);
      }
      case "window": return setOpen({ kind: "way", way: go.window! });
      case "site": return void window.open(go.url, "_blank", "noopener,noreferrer");
      case "page": return /\/reconcile\?/.test(go.path!) ? toPurchases(new URLSearchParams(go.path!.split("?")[1])) : nav(go.path!);
      case "period": return goTo(go.on!, go.type);
      case "year": return setOpen({ kind: "year", back });
      case "yearly": return setOpen({ kind: "yearly", key: go.key!, part: go.part!, back });
      case "choice": return row && setOpen({ kind: "amend", row, back });
      case "payment": case "remarks": return setOpen({ kind: go.to, back });
      case "tasks": return setOpen({ kind: "tasks", form: go.kind! });
      case "inward": return setOpen({ kind: "inward", source: go.source!, on: go.on! });
      case "challans": case "imports": case "details": case "guide": case "settings": case "keys": case "lists": return setOpen({ kind: go.to });
      case "save": return setSaid(["Everything is saved as it is typed."]);
      case "view": return look(go.show!);
      default: return client;
    }
  };
  const look = (key: string) => run(async () => { await gst.look(key, !s?.view[key as "view_goods"]); await refresh(); });
  const toPurchases = (p: URLSearchParams) => {
    const f = find("GSTR2B", p.get("on") ?? ""), table = p.get("only") || (p.get("view") === "notes" ? "P_NOTES" : "P_B2B");
    if (f) setOpen({ kind: "purchases", on: f.on, table, view: p.get("view") ?? "", pending: p.has("pending"), back: idOf("GSTR2B", f.on, table) });
  };
  const onTick = (row: MainRow, want: boolean) => {
    const go = row.go!, f = find(go.form, go.on);
    if (!f || row.off) return;
    if (go.to === "options") return void run(async () => { await gst.options(await made(f), { with_9c: want }); await refresh(); });
    const change = () => run(async () => { if (want && !f.return) await gst.open(id, f.form, f.on); else if (!want && f.removable) await gst.close(f.return!); else await gst.options(f.return!, { hidden: !want }); await refresh(); });
    if (!want && row.tick?.ask) ask(row.tick.ask).then((yes) => { if (yes) change(); }); else change();
  };
  const onAnswer = async (row: MainRow, value: string) => {
    const go = row.go!, yes = value === "yes", f = find(go.form, go.on);
    if (go.to === "optout") {
      if (yes) return setOpen({ kind: "optout" });
      if (s?.opt_out?.from && await ask("Back in the composition scheme, as if it had not been left?")) run(async () => { await gst.backIn(id, s.opt_out!.from!); await refresh(); });
      return;
    }
    if (!f) return;
    if (go.option === "autofill" && yes && !await ask("Take the outward supplies from the filed GSTR-1?", "What was typed in those rows is replaced.")) return;
    run(async () => { await gst.options(await made(f), (go.to === "question" ? { answers: { [go.option!]: value } } : { [go.option!]: yes }) as Parameters<typeof gst.options>[1]); await refresh(); });
  };
  const choose = async (row: MainRow, part: "amend" | "items", keys: string[]) => {
    const f = find(row.choice!.form, row.choice!.on)!;
    let notes: string[] = [];
    const ok = await run(async () => { notes = (await gst.options(await made(f), { schedules: keys, part })).notes; await refresh(); });
    if (ok) setSaid(notes);
    return ok;
  };

  // sent here to fetch what the portal holds before sales are entered, or to the purchases of a period
  const wanted = at.get("fetch"), table = at.get("table");
  useEffect(() => {
    if (!s || q.isPlaceholderData || !(wanted || table)) return;
    if (wanted) { const f = s.forms.find((x) => x.form === wanted && x.imports.length > 0); if (f) takeIn({ to: "import", form: f.form, on: f.on, origin: "PORTAL" }); } else toPurchases(new URLSearchParams({ on, only: table!, view: at.get("view") ?? "", ...(at.has("pending") ? { pending: "1" } : {}) }));
    const rest = new URLSearchParams(at);
    ["fetch", "table", "view", "pending"].forEach((k) => rest.delete(k));
    setAt(rest, { replace: true });
  }, [wanted, table, !s, q.isPlaceholderData]); // eslint-disable-line react-hooks/exhaustive-deps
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
    const when = Math.min(...asked.map((f) => (f.filing!.poll_after ? new Date(f.filing!.poll_after).getTime() - Date.now() + 1000 : 20000)));
    const t = setTimeout(() => { (due ? gst.check(due.filing!.request!).catch(() => {}) : Promise.resolve()).then(refresh); }, due ? 1500 : Math.max(5000, Math.min(60000, when)));
    return () => clearTimeout(t);
  }, [next, open === null]); // eslint-disable-line react-hooks/exhaustive-deps
  // the keys of the main screen. A window has its own, and nothing here takes them from it
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.querySelector(".overlay") || !["F1", "F3", "F5", "F6", "F9", "F11", "F12"].includes(e.key)) return;
      e.preventDefault();
      if (e.repeat) return;
      if (e.key === "F1") setOpen({ kind: "guide" });
      if (e.key === "F5") refresh();
      if (e.key === "F6") nav(`/gst/${id}/home${s ? `?fy=${s.fy}` : ""}`);
      if (e.key === "F9") lines.current?.stage();
      if (e.key === "F11") lines.current?.open();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  });
  // the cursor is on a line from the start, so that nothing needs the mouse
  useEffect(() => { if (s?.rows.length && document.activeElement === document.body) { const first = s.rows.find((r) => r.go && r.kind !== "note") ?? s.rows[0]; lines.current?.to(first.id); } }, [!s, id, s?.on, s?.type]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!s) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const r = s.registration, waiting = s.forms.filter((f) => f.filing?.waiting), panel = s.view.view_warnings, warnings = s.issues.length + s.waiting_imports.length;
  const own = open && "form" in open && typeof open.form === "object" ? open.form : null;
  return (
    <div className={`gst-page three${panel ? "" : " alone"}${q.isPlaceholderData ? " stale" : ""}`}>
      <div className="gst-main">
        <header className="gst-head">
          <Link to="/gst" className="muted">GST</Link><span className="muted">/</span>
          <Link to={`/clients/${r.client}`} className="who">{r.client_name}</Link>
          {r.others.length ? <select className="select" aria-label="GSTIN" value={r.id} onChange={(e) => nav(`/gst/${e.target.value}${at.size ? `?${at}` : ""}`)}><option value={r.id}>{r.gstin}</option>{r.others.map((o) => <option key={o.id} value={o.id}>{o.gstin}</option>)}</select> : <b>{r.gstin}</b>}
          <span className="muted">{r.state}</span>{s.kind && <span className="badge indigo">{s.kind}</span>}{s.scheme && <span className="badge teal">{s.scheme}</span>}{r.status !== "Active" && <span className="badge warn">{r.status}</span>}
          <span className="grow" /><span className="muted small" data-year={s.fy}>FY {s.fy}</span>
        </header>
        {s.menus && s.picker && <div className="gst-bar">
          <MenuBar bar={s.menus.bar} onGo={onGo} />
          <IconBar rows={s.rows} menus={s.menus} onGo={onGo} warnings={warnings} panel={panel} onPanel={() => look("view_warnings")} />
          <MonthPicker picker={s.picker} onPeriod={goTo} onBack={() => nav(-1)} onClose={() => nav("/gst")} />
        </div>}
        {error && <div className="alert err row" role="alert"><span className="grow">{error}</span><button className="btn ghost sm" aria-label="Close this message" onClick={() => setError("")}>✕</button></div>}
        {said.map((x) => <div key={x} className="alert info row" role="status"><span className="grow">{x}</span><button className="btn ghost sm" aria-label="Close this message" onClick={() => setSaid((t) => t.filter((y) => y !== x))}>✕</button></div>)}
        {waiting.map((f) => <div key={idOf(f.form, f.on)} className="alert warn row unresolved" role="status" data-waiting={f.form}>
          <span className="grow"><b>{f.name}, {f.period}:</b> uploaded{f.filing!.since && ` on ${dmyTime(f.filing!.since)}`}, and the portal's answer is not here yet. Nothing in it can be changed until it is.</span>
          <button className="btn sm primary" onClick={() => steps(f, f.filing!.next.code)}>{f.filing!.by_hand ? f.filing!.next.label : "Check now"}</button></div>)}
        {s.message && <div className="alert info period-note">{s.message}{s.return_on && <button className="btn sm" onClick={() => goTo(s.return_on!)}>Go to the return of the quarter</button>}</div>}
        {!s.picker && <div className="row"><Link className="btn sm" to={`/gst/${id}/home?fy=${s.fy}`}>Home page</Link><button className="btn sm" onClick={() => setOpen({ kind: "details" })}>Other info</button></div>}
        {s.rows.length > 0 && <div className="gst-scroll"><GstRows rows={s.rows} menus={s.menus} extra={s.view.view_tax_columns ? s.columns : null} handle={lines} onGo={onGo} onTick={onTick} onAnswer={onAnswer} onChoose={(row, keys) => choose(row, "items", keys)}
          onAmount={async (row, v) => { const f = find(row.go!.form, row.go!.on)!; return run(async () => { await gst.figure(await made(f), "OUT4", "turnover.value", v || null); await refresh(); }); }} /></div>}
      </div>
      {panel && <aside className="side" aria-label="Warnings">
        <div className="card stack" style={{ padding: "10px 12px" }}>
          <h3 className="row"><span className="grow">{s.surface === "COMPOSITION" ? "Pending issues" : "To look at"}</span><button className="btn ghost sm" aria-label="Close the warnings" onClick={() => look("view_warnings")}>✕</button></h3>
          {s.issues.map((i, n) => {
            const f = s.forms.find((x) => x.return === i.return && x.form === i.form), line = f?.schedules.find((x) => x.key === i.schedule), level = i.level === "note" ? "info" : i.level;
            const inside = <><span className="code">{f?.name ?? i.form}</span>{i.text}</>;
            if (f && i.compare) return <button key={n} className={`issue go ${i.level}`} data-compare={i.compare} onClick={() => nav(`/gst/${id}/comparison?on=${f.on}`)}>{inside} <u>See the comparison</u></button>;
            if (f && i.drift && i.return) return <button key={n} className={`issue go ${level}`} onClick={() => setOpen({ kind: "drift", ret: i.return!, form: f })}>{inside} <u>See what changed</u></button>;
            return f && line ? <button key={n} className={`issue go ${level}`} onClick={() => openLine(f, line.key)}>{inside}</button> : <div key={n} className={`issue ${level}`}>{inside}</div>;
          })}
          {!s.issues.length && <div className="muted small">Nothing open.</div>}
        </div>
        {s.waiting_imports.length > 0 && <div className="card stack" style={{ padding: "10px 12px" }}>
          <h3>Imports not finished</h3>
          {s.waiting_imports.map((i) => <Link key={i.id} className="issue go info" to={`/gst/imports/${i.id}`}><span className="code">{i.form_label}, {i.period}</span>{i.kind_label}: {i.status_label.toLowerCase()}</Link>)}
        </div>}
        {s.footnotes && s.footnotes.length > 0 && <div className="card stack" style={{ padding: "10px 12px" }}><h3>Footnotes</h3>{s.footnotes.map((n) => <div key={n} className="muted small">{n}</div>)}</div>}
      </aside>}
      {open?.kind === "grid" && <GstSchedule key={`${open.ret}${open.key}`} reg={id} form={open.form} on={open.on} ret={open.ret} scheduleKey={open.key} month={open.month} around={around(open.form, open.on, open.key)} onClose={close} onChanged={() => {}} onImported={(i) => nav(`/gst/imports/${i}`)}
        onFetch={() => takeIn({ to: "import", form: open.form, on: open.on, origin: "PORTAL" })} onKept={(k) => { shown.current.add(k); setKept(k); }}
        onFiling={s.forms.some((x) => x.return === open.ret && x.filing) ? () => { refresh(); setOpen({ kind: "filing", ret: open.ret }); } : undefined} />}
      {open?.kind === "form" && <GstForm key={`${open.ret}${open.key}`} ret={open.ret} formKey={open.key} around={around(open.form, open.on, open.key)} onClose={close} onChanged={() => {}} onGo={(to) => { if (to === "reconcile") toPurchases(new URLSearchParams({ on: find("GSTR2B")?.on ?? "", view: "available" })); }} />}
      {open?.kind === "purchases" && <GstPurchases key={open.on} reg={id} on={open.on} table={open.table} start={open.view} pending={open.pending} around={around("GSTR2B", open.on, open.table)} onFetch={() => takeIn({ to: "import", form: "GSTR2B", on: open.on, origin: "PORTAL" })}
        onBooks={() => takeIn({ to: "import", form: "BOOKS", on: open.on })} onClose={close} />}
      {open?.kind === "filing" && <GstFiling key={open.ret} ret={open.ret} auto={open.auto} onNext={(step) => { const f = s.forms.find((x) => x.return === open.ret); if (f) follow(f, step); }} onClose={() => { setOpen(null); refresh(); }} />}
      {open?.kind === "view" && <GstAnnual ret={open.ret} view={open.key} onClose={close} />}
      {open?.kind === "guide" && <GstGuide reg={id} on={s.on ?? on} type={s.type ?? type} onClose={() => setOpen(null)} />}
      {open?.kind === "paper" && <GstPaper reg={id} kind={open.paper} on={open.on} type={open.type} onClose={() => setOpen(null)} />}
      {open?.kind === "tasks" && <GstTasks reg={id} on={s.on ?? on} type={s.type ?? type} first={open.form} onClose={() => { setOpen(null); refresh(); }} />}
      {open?.kind === "year" && <GstYearData reg={id} on={s.on ?? on} onGoTo={goTo} onClose={close} />}
      {open?.kind === "yearly" && <GstYearly key={open.key + open.part} reg={id} which={open.key} on={s.on ?? on} part={open.part} around={beside(open.key, open.part)} onFetch={() => { const stage = s.rows.find((r) => r.id === open.key)?.stage?.go; if (stage) onGo(stage); }}
        onMonth={(day, table) => { setOpen(null); setAt({ on: day, type: "MONTH", table }); }} onClose={close} />}
      {open?.kind === "signIn" && <SignInDialog ask={open.ask} onLater={() => { setOpen(null); refresh(); }} onDone={() => { setOpen(null); setSaid(["Fetched. What the portal has saved is shown beside the figures here."]); refresh(); }} />}
      {open?.kind === "challans" && <ChallanBook reg={id} start={open.start} onClose={() => { setOpen(null); refresh(); }} />}
      {kept !== null && <GstKept key={kept} id={kept} more={unseen.filter((k) => k.id !== kept).length} onClose={() => { setKept(null); refresh(); }} />}
      {open?.kind === "import" && <GstImportDialog reg={id} title={open.title} offers={open.offers} notConnected={open.notConnected} first={open.first} onClose={() => setOpen(null)} onDone={(i) => nav(`/gst/imports/${i.id}${open.overwrite ? "?overwrite=1" : ""}`)} />}
      {open?.kind === "drift" && own && <GstDrift ret={open.ret} onClose={() => setOpen(null)} onOpen={(key) => openLine(own, key)} />}
      {open?.kind === "inward" && <GstInward reg={id} source={open.source} on={open.on} onClose={() => setOpen(null)} />}
      {open?.kind === "imports" && <ImportList reg={id} onClose={() => setOpen(null)} onGo={(i) => nav(`/gst/imports/${i}`)} />}
      {open?.kind === "payment" && s.payment && <GstPayment reg={id} on={s.payment.on} title={s.payment.label} onClose={close} onChanged={() => {}} />}
      {open?.kind === "amend" && <AmendWindow r={open.row} onClose={close} onSave={async (keys) => { const ok = await choose(open.row, "amend", keys); if (ok) { setOpen(null); setTimeout(() => lines.current?.to(open.back), 0); } return ok; }} />}
      {open?.kind === "remarks" && <GstRemarks reg={id} on={s.on ?? on} type={s.type ?? type} found={s.issues.map((i) => i.text)} onClose={close} />}
      {open?.kind === "filed" && own && <FiledDialog form={{ ...own, return: open.ret }} onClose={() => { setOpen(null); refresh(); }} onSave={async (day, arn) => { await gst.filed(open.ret, day, arn); setOpen(null); refresh(); }} />}
      {open?.kind === "unfiled" && own && <NotFiledDialog form={own} onClose={() => setOpen(null)} onSave={async (reason) => { await gst.notFiled(open.ret, reason); setOpen(null); refresh(); }} />}
      {open?.kind === "details" && <GstinDetails id={id} onClose={() => { setOpen(null); refresh(); }} />}
      {open?.kind === "settings" && <SettingsWindow client={r.client} onClose={() => setOpen(null)} onSaved={() => { setOpen(null); refresh(); }} />}
      {open?.kind === "keys" && <KeysWindow onClose={() => setOpen(null)} />}
      {open?.kind === "lists" && <ListsWindow onClose={() => setOpen(null)} />}
      {open?.kind === "way" && <WayWindow way={open.way} onGo={onGo} onClose={() => setOpen(null)} />}
      {open?.kind === "optout" && s.opt_out && <OptOutWindow out={s.opt_out} onClose={close} onSave={async (from) => { await gst.optOut(id, from); setOpen(null); refresh(); }} />}
      {open?.kind === "workbook" && own && <WorkbookWindow name={own.name} ret={open.ret} onClose={() => setOpen(null)} onDone={(x) => { setOpen(null); setSaid(x); refresh(); }} />}
      {open?.kind === "columns" && own && <Small title={`${own.name} ${own.period}`} sub="columns of this return only" name="columns" onClose={() => { setOpen(null); refresh(); }}><GstSettings scope="return" ret={open.ret} locked={!!own.lock} /></Small>}
      {asking}
    </div>
  );
}
