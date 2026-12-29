// The line above the returns: the menus, the icons, the month, the link to the year, back and close. What is in the menus and
// why something cannot be used comes from the server.
import { useEffect, useRef, useState } from "react";
import type { Go, MainRow, MenuEntry, Menus, Picker } from "../gstApi";
import { entriesOf } from "./GstRows";
import { CellPick } from "./CellList";
import { Icon, MenuList, Tool, ToolMenu } from "./GstWindow";
import type { Entry } from "./GstWindow";

/** File, View, Tools… A click opens one; with one open, the mouse or the arrows go to the next. */
export function MenuBar({ bar, onGo }: { bar: MenuEntry[]; onGo: (go: Go) => void }) {
  const [open, setOpen] = useState(-1);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (open < 0) return; const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(-1); }; document.addEventListener("mousedown", away); return () => document.removeEventListener("mousedown", away); }, [open]);
  const heads = () => [...box.current!.querySelectorAll<HTMLElement>(":scope > span > button")];
  const move = (e: React.KeyboardEvent, i: number) => {
    if (e.key === "Escape" && open >= 0) { e.preventDefault(); e.stopPropagation(); setOpen(-1); heads()[i].focus(); }
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const to = (i + (e.key === "ArrowRight" ? 1 : -1) + bar.length) % bar.length; heads()[to].focus(); if (open >= 0) setOpen(to); }
    if (e.key === "ArrowDown" && open < 0) { e.preventDefault(); setOpen(i); }
  };
  return (
    <div className="menu-bar" role="menubar" aria-label="Menus" ref={box}>
      {bar.map((m, i) => (
        <span key={m.key} onKeyDown={(e) => move(e, i)} onMouseEnter={() => { if (open >= 0 && open !== i) setOpen(i); }}>
          <button type="button" role="menuitem" data-menu={m.key} aria-haspopup="menu" aria-expanded={open === i} onClick={() => setOpen(open === i ? -1 : i)}>{m.label}{m.badge && <i className="count-dot" title={`${m.badge} open`}>{m.badge}</i>}</button>
          {open === i && m.sub && <MenuList entries={entriesOf(m.sub, onGo)} label={m.label} onDone={() => setOpen(-1)} />}
        </span>))}
    </div>
  );
}

/** One list for all the returns of the screen: each with its own entries. */
const perReturn = (rows: MainRow[], held: Record<string, MenuEntry[]>, go: (g: Go) => void): Entry[] => rows.filter((r) => r.kind === "section" && r.form && held[`${r.form}|${r.on}`]).map((r) => ({ label: r.code || r.label, sub: entriesOf(held[`${r.form}|${r.on}`], go) }));

export function IconBar({ rows, menus, onGo, warnings, panel, onPanel }: { rows: MainRow[]; menus: Menus; onGo: (go: Go, row?: MainRow) => void; warnings: number; /** is the panel with the warnings open */ panel: boolean; onPanel: () => void }) {
  const file = menus.bar.find((m) => m.key === "file")?.sub ?? [], of = (key: string) => file.find((e) => e.key === key);
  const excel = perReturn(rows, menus.excel, onGo), word: Entry[] = rows.filter((r) => r.kind === "section" && r.form).flatMap((r) => { const e = (menus.download[`${r.form}|${r.on}`] ?? []).find((x) => x.key === "word"); return e ? [{ ...entriesOf([e], onGo)[0], label: r.code || r.label }] : []; });
  const sends: Entry[] = rows.filter((r) => r.stage && r.form).map((r) => ({ label: `${(r.code || r.label).replace(/ -$/, "")}: ${r.stage!.label}`, said: r.stage!.title, go: () => onGo(r.stage!.go, r) }));
  const go = (key: string) => { const e = of(key); if (e?.go) onGo(e.go); };
  return (
    <div className="icon-bar" role="toolbar" aria-label="Icons">
      <Tool icon="new" label="New" title="New GSTIN" onClick={() => go("new")} /><Tool icon="open" label="Open" title="Open another client" onClick={() => go("open")} /><Tool icon="save" label="Save" title="Everything is saved as it is typed" onClick={() => go("save")} />
      <ToolMenu icon="excel" label="Excel" name="bar-excel" entries={excel} disabled={!excel.length} /><Tool icon="home" label="Home page" title="Home page (F6)" onClick={() => go("home")} /><ToolMenu icon="word" label="Word" name="bar-word" title="Download data as MS Word" entries={word} disabled={!word.length} />
      <ToolMenu icon="send" label="e-Return" name="bar-send" title="e-Return (F9: of the line you are on)" entries={sends} disabled={!sends.length} />
      <Tool icon="undo" label="Undo" disabled title="Undo is in the window of each table" onClick={() => {}} /><Tool icon="redo" label="Redo" disabled title="Redo is in the window of each table" onClick={() => {}} />
      <Tool icon="help" label="Help" title="GSTR Instructions (F1)" onClick={() => onGo({ to: "guide" })} /><ToolMenu icon="books" label="Books import" name="bar-books" title="Sales and purchases from the accounts" entries={entriesOf(menus.books, onGo)} disabled={!menus.books.length} />
      <Tool icon="warn" label={String(warnings)} name="warnings" pressed={panel} title={panel ? "Close the warnings" : warnings === 1 ? "1 thing to look at" : `${warnings} things to look at`} onClick={onPanel} />
    </div>
  );
}

/** The month, and beside it the return of the year. */
export function MonthPicker({ picker, onPeriod, onBack, onClose }: { picker: Picker; onPeriod: (on: string, type: string) => void; onBack: () => void; onClose: () => void }) {
  const at = picker.periods.find((p) => p.selected);
  return (
    <div className="month-pick">
      <span className={`pick-box${at ? "" : " wide"}`}><CellPick name="month" label={picker.title} options={picker.periods.map((p) => ({ value: p.on, label: p.label }))} value={at?.on ?? ""} blank={at ? "" : picker.title} onPick={(v) => { const p = picker.periods.find((x) => x.on === v); if (p) onPeriod(p.on, p.type); }} /></span>
      {picker.year && <button type="button" className={`year-link${picker.of_year ? " on" : ""}`} data-year title={picker.year.title} aria-current={picker.of_year || undefined} onClick={() => onPeriod(picker.year!.on, picker.year!.type)}>{picker.year.label}</button>}
      <button type="button" className="tool icon-only" aria-label="Back" title="Back" onClick={onBack}><Icon name="back" /></button><button type="button" className="tool icon-only" aria-label="Close this file" title="Close this file" onClick={onClose}><Icon name="close" /></button>
    </div>
  );
}
