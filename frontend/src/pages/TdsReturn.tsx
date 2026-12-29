// The return of one form for one quarter: what stands above every screen, and its tabs. Alt with a number goes to a tab.
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Demo, Masked, Status } from "../components/TdsBits";
import type { Aim } from "../components/GstGrid";
import TdsCertificates from "../components/TdsCertificates";
import TdsChanges from "../components/TdsChanges";
import TdsCheck from "../components/TdsCheck";
import TdsDefaults from "../components/TdsDefaults";
import TdsDeductor from "../components/TdsDeductor";
import TdsFiling from "../components/TdsFiling";
import TdsMake from "../components/TdsMake";
import TdsFindings, { counted, useFindings } from "../components/TdsFindings";
import TdsSalary from "../components/TdsSalary";
import TdsTable from "../components/TdsTable";
import { dmy, errorText, today } from "../format";
import { tds, told } from "../tdsApi";
import type { Header, Screen, TableName } from "../tdsApi";

interface Tab { key: string; label: string; count?: number }
const tabsOf = (h: Header): Tab[] => [
  { key: "deductor", label: h.words.deductor }, { key: "payees", label: h.purpose === "SALARY" ? "Employees" : `${h.words.deductee}s` },
  { key: "challans", label: "Challans", count: h.totals.challans }, { key: "deductions", label: told(h, "Deductions"), count: h.totals.rows },
  ...(h.purpose === "SALARY" ? [{ key: "salary", label: "Salary" }] : []), ...(h.kind === "CORRECTION" ? [{ key: "changes", label: "Changes" }] : []), { key: "check", label: "Check" },
  { key: "file", label: h.nil ? "Declared nil" : "Return file" }, ...(h.nil ? [] : [{ key: "filing", label: "Filing" }]), ...(h.locked && !h.nil && h.status !== "REJECTED" ? [{ key: "defaults", label: "Defaults" }] : []),
  ...(h.locked && !h.nil && h.status !== "REJECTED" && (h.purpose !== "SALARY" || h.quarter === 4) ? [{ key: "certificates", label: "Certificates" }] : []),
];
const ALWAYS = ["deductor", "payees", "challans", "deductions", "check", "file", "filing", "defaults", "certificates"]; // can be opened by a link even while their tab is not shown
/** The month of the quarter to begin with: this one, or the last of a quarter that is over. */
const monthOf = (p: Header["period"]) => { const now = today(); return (now < p.start ? p.start : now > p.end ? p.end : now).slice(0, 7); };
const LIST_OPEN = "tds-list"; // whether the list of what is to correct is open, for as long as the browser tab lives

export default function TdsReturn() {
  const id = Number(useParams().id), nav = useNavigate(), here = useLocation();
  const [at, setAt] = useSearchParams();
  const q = useQuery({ queryKey: ["tds-return", id], queryFn: () => tds.header(id), staleTime: 0 });
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [aim, setAim] = useState<Aim | null>(null);
  const [list, setList] = useState(() => sessionStorage.getItem(LIST_OPEN) === "1");
  const show = (on: boolean) => { setList(on); sessionStorage.setItem(LIST_OPEN, on ? "1" : ""); };
  const found = useFindings(id, !!q.data && !q.data.locked);
  const h = q.data?.id === id ? q.data : undefined, asked = at.get("tab") ?? "", tab = ALWAYS.includes(asked) || (h && tabsOf(h).some((t) => t.key === asked)) ? asked : "deductions";
  const leave = () => !dirty || window.confirm("What you typed is not saved. Leave it?");
  const go = (key: string) => { if (key !== tab && leave()) { setAim(null); setAt({ tab: key }); } };
  /** To the row and the field that something is about. */
  const goTo = (screen: Screen, row: number | null, field: string) => {
    if (screen !== tab && !leave()) return;
    setAt(screen === "check" ? { tab: screen, part: field } : { tab: screen });
    setAim(screen === "deductor" ? { row: 0, field, n: Date.now() } : row === null || screen === "check" ? null : { row, field, n: Date.now() });
  };
  const screens = useMemo(() => Object.fromEntries((h ? tabsOf(h) : []).map((t) => [t.key, t.label])), [h?.purpose, h?.law]); // eslint-disable-line react-hooks/exhaustive-deps
  // Another page can name the row it is about: the defaults of a return, in its correction.
  useEffect(() => { const to = (here.state as { aim?: { row: number; field: string } } | null)?.aim; if (to) setAim({ ...to, n: Date.now() }); }, [here.key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { const t = h && e.altKey && !e.ctrlKey && /^[1-9]$/.test(e.key) ? tabsOf(h)[Number(e.key) - 1] : undefined; if (t) { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur(); go(t.key); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  if (q.error) return <div className="alert err">{errorText(q.error)}</div>;
  if (!h) return <div className="muted">Loading…</div>;
  const move = async (to: { tan?: number; purpose?: string; fy?: string; quarter?: number }) => {
    if (!leave()) return;
    setError("");
    try { nav(`/tds/returns/${(await tds.open(to.tan ?? h.tan_id, { purpose: to.purpose ?? h.purpose, fy: to.fy ?? h.fy, quarter: to.quarter ?? h.quarter })).id}?tab=${tab}`); } catch (x) { setError(errorText(x)); }
  };
  return (
    <div className={`stack tds-page${list && !h.locked ? " with-list" : ""}`}>
      <header className="tds-top">
        <div className="who"><div className="crumb-line"><Link to="/tds">TDS and TCS</Link><span>/</span><Link to={`/tds/${h.tan_id}?fy=${h.fy}`}>All forms of {h.fy}</Link></div>
          <h1>{h.client_name} {h.demo && <Demo />}</h1></div>
        <label className="field"><span>TAN</span>{h.tans.length > 1 ? <select className="select" aria-label="TAN" value={h.tan_id} onChange={(e) => move({ tan: Number(e.target.value) })}>{h.tans.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</select> : <b className="as-text"><Masked number={h.tan} what="tan" id={h.tan_id} can={h.can.PAN} /></b>}</label>
        <label className="field"><span>Year</span><select className="select" aria-label="Year" value={h.fy} onChange={(e) => move({ fy: e.target.value })}>{h.years.map((y) => <option key={y.fy} value={y.fy}>{y.label}</option>)}</select></label>
        <label className="field"><span>Form</span><select className="select" aria-label="Form" value={h.purpose} onChange={(e) => move({ purpose: e.target.value })}>{h.forms.map((f) => <option key={f.purpose} value={f.purpose} title={f.title}>{f.form}{f.earlier && ` (${f.earlier})`}</option>)}</select></label>
        <label className="field"><span>Quarter</span><select className="select" aria-label="Quarter" value={h.quarter} onChange={(e) => move({ quarter: Number(e.target.value) })}>{[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
        <Link className="btn sm" to={`/tds/returns/${h.id}/import`} title="Excel, old return files and challans of the bank" onClick={(e) => { if (!leave()) e.preventDefault(); }}>Import and export</Link>
        <Link className="btn sm" to={`/tds/${h.tan_id}/payments?month=${monthOf(h.period)}`} title="What has to be paid at the portal, month by month" onClick={(e) => { if (!leave()) e.preventDefault(); }}>Payment sheet</Link>
        <div className="stands"><Status code={h.status} label={h.status_label} />{h.due_date && <span className={`small${h.late ? " minus" : " muted"}`}>Due {dmy(h.due_date)}</span>}</div>
      </header>
      <div className="muted small">Form {h.form}{h.earlier && ` (${h.earlier})`}: {h.title}. {h.period.label}. {h.act}.{h.chain.length > 1 && <> {h.chain.map((c) => (c.id === h.id ? <b key={c.id}> {c.label}</b> : <Link key={c.id} to={`/tds/returns/${c.id}`}> {c.label}</Link>))}</>}</div>
      {error && <div className="alert err" role="alert">{error}</div>}
      <div className="tabs" role="tablist">{tabsOf(h).map((t, i) => <button key={t.key} role="tab" aria-selected={t.key === tab} className={`tab${t.key === tab ? " on" : ""}`} title={`Alt+${i + 1}`} onClick={() => go(t.key)}>{t.label}{t.count ? <span className="count">{t.count}</span> : null}</button>)}
        {!h.locked && <button className={`btn sm list-btn${found.data?.count.errors ? " bad" : ""}`} aria-expanded={list} data-findings={found.data ? `${found.data.count.errors}/${found.data.count.warnings}` : ""} title="Everything that is to be corrected before the file is made" onClick={() => show(!list)}>{found.data ? counted(found.data.count) : "Looking…"}</button>}</div>
      {tab === "deductor" ? <TdsDeductor key={h.id} head={h} aim={aim} onDirty={setDirty} /> : tab === "check" ? <TdsCheck key={h.id} head={h} part={at.get("part") ?? "deductions"} onPart={(part) => setAt({ tab, part }, { replace: true })} onGo={goTo} /> : tab === "file" ? <TdsMake key={h.id} head={h} onGo={goTo} onList={() => show(true)} />
        : tab === "filing" ? <TdsFiling key={h.id} head={h} onTab={go} /> : tab === "defaults" ? <TdsDefaults key={h.id} head={h} onTab={go} /> : tab === "certificates" ? <TdsCertificates key={h.id} head={h} /> : tab === "changes" && h.kind === "CORRECTION" ? <TdsChanges key={h.id} head={h} onGo={goTo} />
        : tab === "salary" && h.purpose === "SALARY" ? <TdsSalary key={h.id} head={h} aim={aim} /> : <TdsTable key={`${h.id}${tab}`} head={h} aim={aim} what={(tab === "salary" ? "deductions" : tab) as TableName} />}
      {list && !h.locked && <TdsFindings key={`list${h.id}`} head={h} screens={screens} onGo={goTo} onClose={() => show(false)} />}
    </div>
  );
}
