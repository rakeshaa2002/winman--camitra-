// The TDS workspace: one file (a TAN in a year) with its four forms and four quarters. A change is sent the moment a cell is left, one after the other,
// and the page goes on without waiting; the answer brings every cell that is different now, the totals and the number of errors.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { errorText } from "../format";
import { Combo } from "../components/TdsWorkList";
import { Bad, Bulb, Down, Find, Good, Pop, WorkIcon, type OnAct } from "../components/TdsWorkMenu";
import TdsWorkForm from "../components/TdsWorkForm";
import TdsWorkTable, { type Refused, type Spot, type Typing } from "../components/TdsWorkTable";
import TdsWorkWindows, { ErrorWindow, readOptions, type Win } from "../components/TdsWorkWindows";
import { pathOf, work, type MenuEntry, type Place, type WorkBody, type WorkError, type WorkPage, type WorkRow, type WorkScreen } from "../tdsWorkApi";

const TABS: [WorkScreen, string][] = [["deductor", "Deductor"], ["deductee", "Deductee"], ["challan", "Challan"], ["deduction", "Deduction"], ["salary", "Salary"]];
const KEYS: [string, string][] = [["F1", "FAQ"], ["F2", "Edit"], ["F3", "Add to List"], ["F4", "List"], ["F6", "Tax Year Change"], ["F8", "Deductor"], ["F9", "Cell Help"], ["F10", "Challan"], ["F11", "Deductee"], ["F12", "Deduction"]];
const TO: Record<string, WorkScreen> = { F8: "deductor", F10: "challan", F11: "deductee", F12: "deduction" };
const CTRL: Record<string, string> = { n: "new", o: "open", s: "save", r: "ereturn", e: "excel", f: "search" };

const QUARTERS: MenuEntry[] = [1, 2, 3, 4].map((n) => ({ label: `Q${n}`, act: `Q${n}` })), NONE: MenuEntry[] = [];

export default function TdsWork() {
  const at = useParams() as Record<"file" | "form" | "quarter" | "screen", string>;
  const place: Place = { file: at.file, form: at.form, quarter: at.quarter, screen: at.screen as WorkScreen };
  const [params, setParams] = useSearchParams(), challan = params.get("challan"), record = params.get("record");
  const nav = useNavigate(), qc = useQueryClient();
  const key = ["tds-work", place.file, place.form, place.quarter, place.screen, challan ?? ""];
  const q = useQuery({ queryKey: key, queryFn: () => work.page(place, challan, record), staleTime: 0, refetchOnWindowFocus: false, retry: false, placeholderData: (old: WorkPage | undefined) => old });
  const d = q.data, here = !!d && String(d.quarter) === place.quarter && d.screen === place.screen && !q.isPlaceholderData;
  const menus = useQuery({ queryKey: ["tds-menus", d?.form.purpose ?? "", d?.file.fy ?? ""], queryFn: () => work.menus(d!.form.number, d!.file.fy), enabled: !!d, staleTime: 60_000, placeholderData: (old) => old }).data;

  const [spot, setSpot] = useState<Spot>({ col: 0, row: 0 });
  const [waiting, setWaiting] = useState<Record<string, string>>({});
  const [refused, setRefused] = useState<Refused | null>(null);
  const [aim, setAim] = useState<{ key: string; n: number } | null>(null);
  const [plus, setPlus] = useState(false);
  const [said, setSaid] = useState("");
  const [menu, setMenu] = useState<{ name: string; x: number; y: number } | null>(null);
  const [win, setWin] = useState<Win | null>(null);
  const [errors, setErrors] = useState(false);
  const formRow = useRef<WorkRow | null>(null);
  const typing = useRef<Typing>(null), root = useRef<HTMLDivElement>(null), find = useRef<HTMLInputElement>(null);
  const queue = useRef<Promise<unknown>>(Promise.resolve()), names = useRef<Record<string, string>>({}), latest = useRef<WorkPage | undefined>(undefined);
  latest.current = d;
  const nowAt = useRef(""), spotOf = key.join("|"); // where the page is by now, when an answer comes
  nowAt.current = spotOf;

  const say = useCallback((text: string) => { setSaid(text); if (readOptions().sound) beep(); }, []);
  useEffect(() => { if (!said) return; const t = setTimeout(() => setSaid(""), 4200); return () => clearTimeout(t); }, [said]);
  const commit = () => typing.current?.commit() ?? true;
  const go = (to: Partial<Place>, also: { challan?: number | string | null; spot?: Spot; aim?: string; record?: number } = {}) => {
    if (!commit()) return;
    setMenu(null); setRefused(null); setSpot(also.spot ?? { col: 0, row: 0 }); if (also.aim) setAim({ key: also.aim, n: Date.now() });
    nav(`${pathOf({ ...place, ...to })}${also.record ? `?record=${also.record}` : also.challan ? `?challan=${also.challan}` : ""}`);
  };
  const rows = useMemo(() => (d?.rows ?? []).filter((r) => !r.flags.sub || plus), [d?.rows, plus]);
  const columns = d?.columns ?? [];

  /** A change goes behind those that are still on their way, so that a new column gets one record and not two. */
  const change = (id: string, field: string, text: string, col: number) => {
    const tag = `${id}|${field}`, to = place, chosen = d?.challan;
    setWaiting((w) => ({ ...w, [tag]: text }));
    const real = (x: string): string => { let n = 0; while (names.current[x] && n++ < 20) x = names.current[x]; return x.startsWith("new") ? "" : x; };
    queue.current = queue.current.then(async () => {
      try {
        const sent = real(id), got = await work.cell(to, { column: sent, key: field, text, challan: chosen });
        if (got.now && got.now !== sent) {
          const old = [`${id}|`, `${sent}|`], now = got.now;
          names.current[sent || id] = now;
          setWaiting((w) => Object.fromEntries(Object.entries(w).map(([k, v]) => { const o = old.find((x) => x !== "|" && k.startsWith(x)); return [o ? `${now}|${k.slice(o.length)}` : k, v]; }))); // what was typed meanwhile stays in sight in the column that has its number now
        }
        if (nowAt.current === spotOf) merge(got);
        else { qc.removeQueries({ queryKey: key }); await qc.invalidateQueries({ queryKey: ["tds-work"] }); } // the next screen was opened before this answer came
      } catch (x) {
        say(errorText(x));
        if (nowAt.current !== spotOf) return;
        setSpot((s) => (place.screen === "deductor" ? s : { col, row: Math.max(0, rows.findIndex((r) => r.key === field)) }));
        setAim({ key: field, n: Date.now() });
        setRefused({ col, key: field, text, n: Date.now() });
      } finally { setWaiting((w) => { const rest = { ...w }; for (const t of [tag, `${real(id)}|${field}`]) if (rest[t] === text) delete rest[t]; return rest; }); }
    });
  };
  const merge = (got: WorkBody) => {
    const old = latest.current;
    if (!old) return;
    const next = old.screen === "deductor" ? { ...old, ...got } : (() => {
      const known = Object.fromEntries([...old.columns, ...(got.columns ?? [])].map((c) => [c.id, c]));
      return { ...old, ...got, columns: got.order.map((id) => known[id]).filter(Boolean) };
    })();
    latest.current = next as WorkPage;
    qc.setQueryData(key, next);
    if (place.file === "new" || old.screen === "deductor") qc.invalidateQueries({ queryKey: ["tds-files"] });
  };
  const reload = async () => { names.current = {}; await qc.invalidateQueries({ queryKey: ["tds-work"] }); await qc.invalidateQueries({ queryKey: ["tds-menus"] }); };
  // a new screen starts with its own numbers of columns
  useEffect(() => { names.current = {}; setWaiting({}); root.current?.focus({ preventScroll: true }); }, [place.file, place.form, place.quarter, place.screen, challan]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { document.title = d ? `${d.file.name} · ${d.form.number} Q${d.quarter}` : "TDS"; return () => { document.title = "CA Mitra"; }; }, [d?.file.name, d?.form.number, d?.quarter]); // eslint-disable-line react-hooks/exhaustive-deps

  // the address can ask for a window and for a record, as the pages of the Firm view do; then it is a plain one again
  useEffect(() => {
    if (!here || !d) return;
    const asked = params.get("win"), rest = new URLSearchParams(params), i = record ? d.columns.findIndex((c) => c.id === record) : -1;
    if (i >= 0) setSpot({ col: i, row: 0 });
    if (asked) setWin({ kind: asked, text: params.get("part") ?? undefined, side: asked === "excel" ? "in" : undefined });
    ["win", "record", "part"].forEach((k) => rest.delete(k));
    if (record && d.challan) rest.set("challan", String(d.challan));
    if (d.form.number !== place.form) nav(`${pathOf({ ...place, form: d.form.number })}${rest.size ? `?${rest}` : ""}`, { replace: true });
    else if (rest.toString() !== params.toString()) setParams(rest, { replace: true });
  }, [here, params, d?.form.number]); // eslint-disable-line react-hooks/exhaustive-deps

  const column = d && d.screen !== "deductor" ? columns[spot.col] : undefined;
  const row = d?.screen === "deductor" ? formRow.current : rows[Math.min(spot.row, rows.length - 1)];
  const open = (w: Win) => { setMenu(null); setWin(w); };
  const act: OnAct = (name, entry, trail) => {
    setMenu(null);
    if (!d || !commit()) return;
    switch (name) {
      case "new": return open({ kind: "new" });
      case "openFile": return go({ file: String(entry.file) , screen: place.screen === "salary" ? "deductor" : place.screen });
      case "exit": return nav("/tds/firm");
      case "window": window.open(window.location.href, "_blank", "noopener"); return;
      case "search": { find.current?.focus(); if (!find.current) say("The search box stands above the table of the other screens."); return; }
      case "errors": return setErrors(true);
      case "copy": return copyColumn();
      case "pasteCell": return void pasteCopied();
      case "paste": return open({ kind: "paste", text: "" });
      default: return open({ kind: name, trail, entry });
    }
  };
  const small = (name: string) => act(name, { label: "" }, []);

  const copied = useRef("");
  const copyColumn = () => {
    if (!column) return say("Select a filled column first.");
    copied.current = (d?.rows ?? []).filter((r) => !r.flags.plus && !r.flags.lock && !r.flags.head).map((r) => column.cells[r.key] ?? "").join("\t");
    navigator.clipboard?.writeText(copied.current).catch(() => undefined);
    say(`Column ${spot.col + 1} is copied.`);
  };
  const pasteCopied = async () => {
    let text = "";
    try { text = await navigator.clipboard.readText(); } catch { text = copied.current; }
    if (!text.trim()) return say("Nothing was copied yet.");
    open({ kind: "paste", text });
  };
  const addToList = async () => {
    const list = row?.list ?? "", box = document.activeElement as HTMLInputElement | null, text = box?.matches("[data-cell]") ? box.value : "";
    if (!d?.own_text.includes(list)) return say("Nothing can be added to this list.");
    try { const x = await work.addToList(list, text); say(`${x.label} is in the list now.`); await qc.invalidateQueries({ queryKey: key }); } catch (x) { say(errorText(x)); }
  };
  const press = (name: string) => {
    if (TO[name]) return go({ screen: TO[name] });
    if (name === "F1") return small("help");
    if (name === "F2") return typing.current?.edit();
    if (name === "F3") return void addToList();
    if (name === "F4") return typing.current?.openList();
    if (name === "F6") return small("year");
    if (name === "F7") return small("options");
    if (name === "F9") return small("cellHelp");
  };
  // Keys work while nothing outside the workspace has the focus, and no window of it is open.
  const handler = useRef<(e: KeyboardEvent) => void>(() => undefined);
  handler.current = (e) => {
    const inside = root.current?.contains(document.activeElement) || document.activeElement === document.body;
    if (!inside || win) return;
    const name = e.ctrlKey && !e.shiftKey && !e.altKey ? CTRL[e.key.toLowerCase()] : undefined;
    if (name) { e.preventDefault(); small(name); return; }
    if (/^F([1-46-9]|1[0-2])$/.test(e.key) && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.defaultPrevented) { e.preventDefault(); press(e.key); }
  };
  useEffect(() => { const on = (e: KeyboardEvent) => handler.current(e); window.addEventListener("keydown", on); return () => window.removeEventListener("keydown", on); }, []);
  useEffect(() => { const on = () => { typing.current?.commit(); }; window.addEventListener("blur", on); return () => window.removeEventListener("blur", on); }, []);
  // after a move the active cell has the focus again
  useEffect(() => { if (!win && !menu && here) typing.current?.focus(); }, [spot.col, spot.row, here, d?.screen, win === null]); // eslint-disable-line react-hooks/exhaustive-deps

  if (q.error && !d) return <div className="tw-root tw-page"><div className="tw-stop"><b>{errorText(q.error)}</b><div><button className="tw-btn tw-main" onClick={() => nav("/tds")}>Open TDS</button> <button className="tw-btn" onClick={() => q.refetch()}>Try again</button></div></div></div>;
  if (!d) return <div className="tw-root tw-page"><div className="tw-stop">Opening the file…</div></div>;

  const show = (name: string, el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    setMenu({ name, x: r.left, y: r.bottom });
  };
  const entries: MenuEntry[] = !menu ? NONE : menu.name === "right" ? (d.screen !== "deductor" && menus?.right[d.screen]) || NONE : d.forms.some((f) => f.number === menu.name) ? QUARTERS : menus?.menus[menu.name] ?? NONE;
  const top = (name: string, words: React.ReactNode, title?: string) => (
    <button key={name} type="button" title={title} aria-haspopup="menu" aria-expanded={menu?.name === name} className={menu?.name === name ? "tw-on" : d.form.number === name ? "tw-cur" : ""}
      onMouseDown={(e) => { e.preventDefault(); if (menu?.name === name) setMenu(null); else if (commit()) show(name, e.currentTarget); }} onMouseEnter={(e) => { if (menu && menu.name !== name && menu.name !== "right") show(name, e.currentTarget); }}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === "ArrowDown") { e.preventDefault(); show(name, e.currentTarget); } }}>{words}</button>);
  const icon = (name: string, title: string, inner: React.ReactNode) => <button key={title} type="button" className="tw-icon" title={title} aria-label={title} onClick={() => small(name)}>{inner}</button>;
  const cert = d.form.certificate, grid = d.screen !== "deductor", count = columns.length;
  const lookUp = (r: WorkPage["columns"][number], i: number) => {
    const c = r.cells, first = d.screen === "challan" ? [c.date, c.total, c.serial] : d.screen === "deduction" ? [c.party, c.amount, c.paid] : [c.name, c.pan];
    return `${i + 1}   ${first.filter(Boolean).join("   ")}`;
  };
  const looks = columns.map(lookUp);
  const picked = d.challans?.map((c) => [c.no, c.date, c.total, c.section].filter((x) => x !== "").join("   ")) ?? [];
  const goError = (e: WorkError) => {
    const same = e.screen === place.screen && (e.screen !== "deduction" || !e.challan || e.challan === d.challan);
    const col = Math.max(0, Number(e.no || 1) - 1);
    if (same) { if (!commit()) return; if (e.screen === "deductor") setAim({ key: e.key, n: Date.now() }); else setSpot({ col, row: Math.max(0, rows.findIndex((r) => r.key === e.key)) }); }
    else go({ screen: e.screen }, { challan: e.screen === "deduction" ? e.challan : null, aim: e.key, spot: { col, row: -1 } });
  };

  return (
    <div className="tw-root tw-page" ref={root} tabIndex={-1} data-file={d.file.id} data-form={d.form.number} data-quarter={d.quarter} data-screen={d.screen} data-busy={Object.keys(waiting).length ? "1" : ""} data-here={here ? "1" : ""}
      onPaste={(e) => { const t = e.clipboardData.getData("text/plain"); if (grid && !win && /[\t\n].*\S/s.test(t.replace(/\r?\n$/, ""))) { e.preventDefault(); open({ kind: "paste", text: t }); } }}>
      <div className="tw-menu" role="menubar">
        {top("File", "File")}
        {d.forms.map((f) => top(f.number, <>{f.number}{f.tag && f.tag !== f.number ? <small>({f.tag})</small> : null}</>, f.what))}
        {["Tools", "Forms", "Online", "Help"].map((m) => top(m, m))}
        <span className="tw-sep" />
        {icon("new", "New", <WorkIcon name="new" />)}{icon("open", "Open / Search files", <WorkIcon name="open" />)}{icon("save", "Save", <WorkIcon name="save" />)}
        {icon("ereturn", "Generate / validate e-Return", "e-R")}{icon("cert", `Form ${cert}`, cert)}{icon("excel", "Excel Import/Export", <WorkIcon name="excel" />)}
        {icon("lock", d.locked ? "Filed: nothing can be changed" : "Open: the return can be changed", <WorkIcon name={d.locked ? "lockShut" : "lockOpen"} />)}
        {icon("ask", "Ask for help", <WorkIcon name="ask" />)}{icon("video", "Video help", <WorkIcon name="video" />)}{icon("cd3", "TDS report for 3CD", "3CD")}{icon("echallan", "e-Challan", "C+")}
        <span className="tw-grow" />
        <button type="button" className="tw-firm" onClick={() => { if (commit()) nav("/tds/firm"); }}>Firm view</button>
        <button type="button" className="tw-rev" onClick={() => small("revised")}>Revised Return</button>
        <button type="button" className="tw-state" data-errors={d.errors} title={d.errors ? `${d.errors} ${d.errors === 1 ? "error" : "errors"}. Click to see them.` : "No errors in this form and quarter"} onClick={() => small("errors")}>{d.errors ? <Bad /> : <Good />}</button>
      </div>
      <div className="tw-info">
        <div>Form : <b>{d.form.title}</b></div><div>Quarter : <b>{d.quarter}</b></div>
        <h1>{d.title}{d.screen === "challan" && <button type="button" title="Download Challans" aria-label="Download Challans" onClick={() => small("dlChallan")}><Down /></button>}</h1>
        <div>{d.year_word} : <b>{d.file.fy}</b><button type="button" className="tw-yr" title="Change Tax Year (F6)" aria-label="Change Tax Year" onClick={() => small("year")}>▼</button>{d.revised && <em className="tw-revd" data-revised>{d.revised}</em>}</div>
        <div title={d.file.name || "New File"}>File : <b>{d.file.name || "New File"}</b>{d.file.demo && <i className="tw-demo" title="Made-up data, never sent to a government site">Demo</i>}</div>
      </div>
      {grid && <div className="tw-pick">
        {d.screen === "deduction" ? <><label>Select Challan</label><Combo width={446} label="Select Challan" value={picked[d.challans?.findIndex((c) => c.chosen) ?? -1] ?? ""} items={picked} onPick={(_, i) => { const c = d.challans?.[i]; if (c && commit()) { setSpot({ col: 0, row: 0 }); setParams({ challan: String(c.id) }); } }} /></> : <span style={{ width: 326 }} className="tw-gap" />}
        <Combo width={d.screen === "deduction" ? 336 : 322} inputRef={find} label={d.screen === "challan" ? "Search Challan Date" : "Search"} placeholder={d.screen === "challan" ? "Search Challan Date" : "Search name, PAN or amount"} value="" items={looks} onPick={(_, i) => { if (i >= 0 && commit()) setSpot((s) => ({ ...s, col: i })); }} />
        {d.locked && <span className="tw-filed">Filed. Open a revised return to change it.</span>}{!d.locked && d.ready && <span className="tw-filed">Ready to file</span>}{d.nil && <span className="tw-filed">'NIL' return</span>}
      </div>}
      {grid ? <TdsWorkTable screen={d.screen} rows={rows} columns={columns} wrong={d.wrong} least={d.least} lists={d.lists} free={d.free} spot={spot.row < 0 && aim ? { col: spot.col, row: Math.max(0, rows.findIndex((r) => r.key === aim.key)) } : spot} onSpot={(s) => { setRefused(null); setSpot(s); }}
        waiting={waiting} refused={refused} locked={d.locked || !d.can.PREPARE} plus={plus} onPlus={() => setPlus(!plus)} typing={typing} onSay={say} onHelp={(k) => open({ kind: "cellHelp", field: k })}
        onCell={(col, k, text) => { setRefused(null); change(columns[col]?.id ?? `new${col}`, k, text, col); }} onOpen={(r, col) => { const c = columns[col]; if (!c) { say(d.screen === "salary" ? "Choose an employee in the row Name first." : "Fill this column first."); return; } setSpot({ col, row: rows.indexOf(r) }); open({ kind: r.key === "section" ? "codes" : r.flags.o ?? "", column: c.id }); }}
        onContext={(x, y) => setMenu({ name: "right", x, y })} />
        : <TdsWorkForm left={d.left} right={d.right} govt={d.govt} wrong={d.wrong} lists={d.lists} free={d.free} waiting={waiting} refused={refused} locked={d.locked || !d.can.PREPARE} aim={aim} typing={typing} onSay={say} onHelp={(k) => open({ kind: "cellHelp", field: k })}
          onCell={(k, text) => { setRefused(null); change("", k, text, 0); }} onCopy={() => open({ kind: "copyAddr" })} onAt={(r) => { formRow.current = r; }} />}
      <div className="tw-act">
        <div className="tw-left">{grid && <><button type="button" title="Search" aria-label="Search" onClick={() => small("search")}><Find /></button>
          <button type="button" className="tw-del" title="Delete the selected column" disabled={d.locked} onClick={() => { if (!commit()) return; if (!column) return say("Select a filled column first."); open({ kind: "delete", column: column.id, no: spot.col + 1 }); }}><b>×</b>Delete</button></>}
          {d.screen === "deduction" && <button type="button" title="Hints for this column" aria-label="Hints for this column" onClick={() => (column ? open({ kind: "hint", column: column.id }) : say("Select a filled column first."))}><Bulb /></button>}
          {d.screen === "deductee" && <button type="button" className="tw-bk" title="Lower-rate certificates, declarations, address, and joining two entries of one person" onClick={() => (column && /^\d+$/.test(column.id) ? open({ kind: "payee", column: column.id }) : say("Select a filled column first."))}>More</button>}
          {d.screen === "challan" && <button type="button" className="tw-bk" onClick={() => small("bank")}>Bank Codes</button>}</div>
        <div className="tw-tabs" role="tablist">{TABS.filter(([k]) => k !== "salary" || d.salary).map(([k, words]) => <button key={k} type="button" role="tab" aria-selected={k === d.screen} className={k === d.screen ? "tw-on" : ""} onClick={() => { if (k !== d.screen) go({ screen: k }); }}>{words}</button>)}</div>
        <div className="tw-right">{grid && <><button type="button" title="First column" aria-label="First column" onClick={() => { if (commit()) setSpot((s) => ({ ...s, col: 0 })); }}>|&lt;</button><button type="button" title="Last column" aria-label="Last column" onClick={() => { if (commit()) setSpot((s) => ({ ...s, col: Math.max(0, count - 1) })); }}>&gt;|</button></>}</div>
      </div>
      <div className="tw-sum">
        {(d.screen === "deductor" || d.screen === "deduction") && <button type="button" className="tw-lnk" onClick={() => small("due")}>Due dates</button>}
        {d.screen === "challan" && <button type="button" className="tw-lnk" onClick={() => small("revChallan")}>How to add Challans in Revised return?</button>}
        {d.screen === "deduction" && <><button type="button" className="tw-lnk" onClick={() => small("excelHelp")}>How to import data from Excel?</button>
          <span data-total="amount">Challan Amount :<b>{d.totals?.amount ?? "0"}</b></span><span data-total="used">Amount Utilised :<b>{d.totals?.used ?? "0"}</b></span>
          <span data-total="balance">Balance :<b className={d.totals?.balance?.startsWith("-") ? "tw-minus" : ""}>{d.totals?.balance ?? "0"}</b><button type="button" className="tw-open" title="Challan Utilisation details" aria-label="Challan Utilisation details" onClick={() => (d.challan ? small("util") : say("Select a challan first."))}>...</button></span></>}
        {grid && <span className="tw-r" data-total="count">{{ deductee: "Number of Deductees", challan: "Number of Challans", deduction: "Number of Deductions :", salary: "Number of Salary Records", deductor: "" }[d.screen]}<b>{d.count}</b></span>}
      </div>
      <div className="tw-fkeys">{KEYS.map(([k, words]) => <button key={k} type="button" tabIndex={-1} onMouseDown={(e) => e.preventDefault()} onClick={() => press(k)}><b>{k}</b>{words}</button>)}</div>
      {menu && entries.length > 0 && <><div className="tw-under" style={menu.name === "right" ? { top: 0 } : undefined} onMouseDown={() => setMenu(null)} onContextMenu={(e) => { e.preventDefault(); setMenu(null); }} />
        <Pop key={`${menu.name}${menu.x}`} entries={entries} x={menu.x} y={menu.y} trail={[menu.name]} onClose={() => { setMenu(null); typing.current?.focus(); }} onAct={(name, e, trail) => (/^Q[1-4]$/.test(name) ? go({ form: menu.name, quarter: name[1], screen: "deduction" }) : act(name, e, trail))} /></>}
      {errors && <ErrorWindow place={place} mark={`${d.errors}/${Object.keys(waiting).length}`} onGo={goError} onAccept={() => open({ kind: "findings" })} onClose={() => { setErrors(false); typing.current?.focus(); }} />}
      {win && <TdsWorkWindows win={win} page={d} place={place} field={row ?? null} column={column ?? null} col={spot.col} onClose={() => setWin(null)} onOpen={setWin} onSay={say} onGo={(to, also) => { setWin(null); go(to, also); }} onChanged={(got) => { if (got) merge(got); else void reload(); }} onErrors={() => { setWin(null); setErrors(true); }} />}
      {said && <div className="tw-toast" role="status">{said}</div>}
    </div>
  );
}

/** A short sound for a refused value, if the user asked for it under Options. */
function beep() {
  try { const c = new AudioContext(), o = c.createOscillator(), g = c.createGain(); o.frequency.value = 440; g.gain.value = 0.05; o.connect(g).connect(c.destination); o.start(); o.stop(c.currentTime + 0.12); } catch { /* no sound on this computer */ }
}
