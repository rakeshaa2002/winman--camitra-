// Which window an entry of a menu or a button opens.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { errorText } from "../format";
import { work, type Place, type WorkError } from "../tdsWorkApi";
import { Btn, Frame, Wrong, useTry, type WinProps } from "./TdsWorkFrame";
import { Ask, ChallansIn, ExcelWindow, NewWindow, OpenWindow, PasteWindow, ReturnsIn, SalaryIn, SalaryOut, SaveWindow, YearWindow } from "./TdsWorkFiles";
import { Blank, Csi, Help, Keys, Lock, Login, Merge, OptionsWindow, SettingsWindow, UserLists } from "./TdsWorkOnline";
import Reports from "./TdsWorkReports";
import { ChallanCheck, CheckWindow, CodesWindow, EReturn, NilWindow, PanCheck, Panel, PayeeWindow, Revised, Warnings } from "./TdsWorkReturn";
import SalaryWindows, { SALARY_KINDS } from "./TdsWorkSalary";

export type { Win } from "./TdsWorkFrame";
export { readOptions } from "./TdsWorkOnline";

export default function TdsWorkWindows(p: WinProps) {
  const k = p.win.kind;
  if (SALARY_KINDS.includes(k)) return <SalaryWindows {...p} />;
  switch (k) {
    case "new": return <NewWindow {...p} />;
    case "save": case "saveAs": return <SaveWindow {...p} />;
    case "open": case "importYear": return <OpenWindow {...p} />;
    case "year": return <YearWindow {...p} />;
    case "demo": return <DemoWindow {...p} />;
    case "importReturn": return <ReturnsIn {...p} title="Import from e-return file" said="Choose a .txt, .fvu or .tds file. CA Mitra reads the TAN, form, year and quarter from it, shows every row, and fills all screens when you save." />;
    case "importSalary": return <SalaryIn {...p} />;
    case "exportSalary": return <SalaryOut {...p} />;
    case "excel": case "wizard": return <ExcelWindow {...p} />;
    case "paste": return <PasteWindow {...p} />;
    case "dlChallan": return <ChallansIn {...p} />;
    case "ereturn": return <EReturn {...p} />;
    case "nil": return <NilWindow {...p} />;
    case "revised": return <Revised {...p} />;
    case "paper": case "cert": case "changes": case "defaults": case "filing": case "upload": case "receipt": return <Panel {...p} kind={k} />;
    case "panName": case "panNameAll": case "panOne": case "panAll": return <PanCheck {...p} />;
    case "verifyOne": case "verifyAll": return <ChallanCheck {...p} />;
    case "findings": return <Warnings {...p} />;
    case "check": return <CheckWindow {...p} />;
    case "payee": return <PayeeWindow {...p} />;
    case "codes": return <CodesWindow {...p} />;
    case "traces": case "portal": return <Login {...p} />;
    case "csi": return <Csi {...p} />;
    case "form141": return <Form141 {...p} />;
    case "help": case "cellHelp": case "revChallan": case "excelHelp": case "ask": case "video": return <Help {...p} />;
    case "keys": return <Keys {...p} />;
    case "lock": return <Lock {...p} />;
    case "options": return <OptionsWindow {...p} />;
    case "settings": return <SettingsWindow {...p} />;
    case "userList": return <UserLists {...p} />;
    case "blank": return <Blank {...p} />;
    case "merge": return <Merge {...p} />;
    case "delete": return <DeleteWindow {...p} />;
    case "copyAddr": return <CopyAddress {...p} />;
    case "cd3": if (/manual/i.test(p.win.trail?.[p.win.trail.length - 1] ?? "") && p.win.text !== "report") return <ReturnsIn {...p} title="Select conso files" said="Choose the consolidated files (.tds, or the ZIP as it comes) of the quarters that were not filed from here. Check and save each one, then show the report." after={<Btn main onClick={() => p.onOpen({ kind: "cd3", text: "report" })}>Show the report</Btn>} />; return <Reports {...p} />;
    default: return <Reports {...p} />;
  }
}

function DemoWindow(p: WinProps) {
  const { error, run } = useTry(), qc = useQueryClient();
  useEffect(() => { void run(async () => { const got = await work.demo(); qc.invalidateQueries({ queryKey: ["tds-files"] }); qc.invalidateQueries({ queryKey: ["tds-menus"] }); p.onGo({ file: String(got.id), screen: "deductor" }); }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <Frame title="Demo client" onClose={p.onClose} foot={<Btn onClick={p.onClose}>Close</Btn>}>{error ? <Wrong text={error} /> : <p>Opening the demo client…</p>}</Frame>;
}

function Form141(p: WinProps) {
  const nav = useNavigate(), go = () => { p.onClose(); nav("/tds/by-pan"); };
  return <Frame title={p.win.trail?.[1] ?? "Forms by PAN"} name="form141" width={560} onClose={p.onClose} foot={<><Btn main onClick={go}>Prepare online</Btn><Btn onClick={p.onClose}>Close</Btn></>}><p>These forms are given with a PAN and need no TAN: one form for one buyer, tenant or payer. They stand under Firm view, Forms by PAN, with a sheet that shows every value to type on the portal and a Copy button.</p></Frame>;
}

function DeleteWindow({ win, page, place, column, onClose, onChanged, onSay }: WinProps) {
  const { busy, error, run } = useTry(), what = { deductee: "deductee", challan: "challan", deduction: "deduction", salary: "salary record", deductor: "" }[page.screen], name = column?.cells.name || column?.cells.party || column?.cells.date || "";
  return <Ask title="Delete" yes="Yes" busy={busy} error={error} onClose={onClose} onYes={() => run(async () => { onChanged(await work.remove(place, { column: win.column!, challan: page.challan })); onSay(`Column ${win.no} is deleted.`); onClose(); })}><p>Delete the {what} in column {win.no}{name && <>, <b>{name}</b></>}?</p></Ask>;
}

function CopyAddress({ place, onClose, onChanged, onSay }: WinProps) {
  const { busy, error, run } = useTry();
  return <Frame title="Copy address" name="copyAddr" width={460} onClose={onClose} foot={<><Btn main data-first disabled={busy} onClick={() => run(async () => { onChanged(await work.copyAddress(place)); onSay("The address is copied."); onClose(); })}>Yes</Btn><Btn onClick={onClose}>No</Btn></>}><p>Copy the address of the deductor to the responsible person? What stands there is replaced.</p><Wrong text={error} /></Frame>;
}

/** G11: it stays open while the cells are corrected, and moves aside when it covers the cell. */
export function ErrorWindow({ place, mark, onGo, onClose, onAccept }: { /** warnings are accepted in a window of their own */ onAccept: () => void; place: Place; /** changes with every correction */ mark: string; onGo: (e: WorkError) => void; onClose: () => void }) {
  const q = useQuery({ queryKey: ["tds-errors", place.file, place.form, place.quarter, mark], queryFn: () => work.errors(place), staleTime: 0, gcTime: 0, placeholderData: (old) => old }), d = q.data;
  const [where, setWhere] = useState("All"), [on, setOn] = useState("");
  const id = (e: WorkError) => `${e.screen}/${e.column}/${e.key}/${e.text}`, fits = (e: WorkError) => where === "All" || e.where === where, errors = d?.errors.filter(fits) ?? [], warnings = d?.warnings.filter(fits) ?? [], chosen = [...errors, ...warnings].find((e) => id(e) === on);
  const show = (e: WorkError) => {
    setOn(id(e)); onGo(e);
    // out of the way of the cell it leads to
    setTimeout(() => {
      const w = document.querySelector<HTMLElement>('[data-win="errors"]'), c = document.querySelector(".tw-now");
      if (!w || !c) return;
      const a = w.getBoundingClientRect(), b = c.getBoundingClientRect();
      if (a.left >= b.right || a.right <= b.left || a.top >= b.bottom || a.bottom <= b.top) return;
      const left = b.left - a.width - 24, right = b.right + 24, x = left > 4 ? left : right + a.width < window.innerWidth ? right : a.left, y = x !== a.left ? a.top : b.top > window.innerHeight / 2 ? b.top - a.height - 24 : b.bottom + 24;
      w.dispatchEvent(new CustomEvent("tw-move", { detail: { x, y } }));
    }, 350);
  };
  const part = (title: string, list: WorkError[]) => list.length > 0 && [<tr key={title} className="tw-tot"><td colSpan={4}>{title}</td></tr>, ...list.map((e) => <tr key={id(e)} className={`tw-err${id(e) === on ? " tw-on" : ""}${e.warning ? " tw-soft" : ""}`} aria-selected={id(e) === on} onClick={() => setOn(id(e))} onDoubleClick={() => show(e)}><td>{e.text}</td><td>{e.where}</td><td className="tw-n">{e.no}</td><td>{e.field}</td></tr>)];
  return (
    <Frame title="Error List" name="errors" width={560} shade={false} side onClose={onClose} foot={<><Btn main disabled={!chosen} onClick={() => chosen && show(chosen)}>Show</Btn>{warnings.length > 0 && <Btn onClick={onAccept}>Accept warnings</Btn>}<Btn onClick={onClose}>Close</Btn></>}>
      <div className="tw-line"><label htmlFor="tw-in">Search In</label><select id="tw-in" className="tw-fld" value={where} onChange={(e) => setWhere(e.target.value)}>{(d?.search_in ?? ["All"]).map((x) => <option key={x}>{x}</option>)}</select><Btn disabled={q.isFetching} onClick={() => q.refetch()}>Refresh</Btn></div>
      <Wrong text={q.error ? errorText(q.error) : ""} />
      {d && !errors.length && <p>No errors found.</p>}
      {(!d || errors.length > 0 || warnings.length > 0) && <div className="tw-scroll" style={{ maxHeight: 300 }}><table className="tw-tb" style={{ width: "100%" }}><thead><tr><th>Description</th><th>In</th><th className="tw-n">ID No.</th><th>Field</th></tr></thead><tbody>{part("Errors", errors)}{part("Warnings", warnings)}</tbody></table></div>}
    </Frame>
  );
}
