// Windows that lead to a page of the government, and the small ones: help, options, settings, own lists, blank forms, joining PDFs.
// Nothing is sent from here. A page opens in a new tab, and the person types the password, the captcha and the OTP there.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { errorText } from "../format";
import { filing } from "../tdsFilingApi";
import { work } from "../tdsWorkApi";
import TdsRequests from "./TdsRequests";
import { useRun } from "./TdsFiling";
import type { Header } from "../tdsApi";
import { Btn, Frame, Lines, OfReturn, Said, Wrong, useTry, type WinProps } from "./TdsWorkFrame";
import { Ask } from "./TdsWorkFiles";

const last = (p: WinProps) => p.win.trail?.[p.win.trail.length - 1] ?? "";

/** The window before every page of the government: what is to be typed there, each with a Copy button. */
export function Login(p: WinProps) {
  const q = useQuery({ queryKey: ["tds-report", p.place.file, p.place.form, p.place.quarter, "login", {}], queryFn: () => work.report(p.place, "login"), staleTime: 0, gcTime: 0 }), d = q.data, trail = (p.win.trail ?? []).join(" ");
  const income = p.win.kind === "portal" ? /IT website|Income Tax|e-filing|e-Return acceptance/i.test(trail) && !/TRACES/i.test(last(p)) : /IT website|Income Tax/i.test(last(p)), traces = d?.links[0], portal = d?.links[1], link = income ? portal : traces, asks = p.win.kind === "traces";
  const [asked, setAsked] = useState(false);
  const title = asks || p.win.kind === "portal" ? (p.win.trail ?? []).slice(1).join(", ") || "Login" : "Login";
  return (
    <Frame title={title} name="login" width={asked ? 900 : 600} onClose={p.onClose} foot={<>{link && (p.page.file.demo ? <Btn main disabled title="Demo data is never taken to a government site">Continue</Btn> : <a className="tw-btn tw-main" href={link.url} target="_blank" rel="noopener noreferrer" onClick={() => asks && setAsked(true)}>Continue</a>)}{asks && !asked && <Btn onClick={() => setAsked(true)}>Note a request</Btn>}<Btn onClick={p.onClose}>Cancel</Btn></>}>
      <Wrong text={q.error ? errorText(q.error) : ""} />
      {d && <Lines tab={d.tabs[0]} onCopied={(v) => p.onSay(`${v} is copied.`)} />}
      {d?.notes.map((n) => <p key={n} className="tw-small" style={{ marginTop: 6 }}>{n}</p>)}
      <p>{link ? <>Continue opens {link.label} in a new tab.</> : null}{p.page.file.demo && " This is the demo client: its numbers are made up and are never taken to a government site."}</p>
      {asks && /download/i.test(last(p)) && <p>When the file is on your computer, bring it in: {/justif/i.test(trail) ? <Btn onClick={() => p.onOpen({ kind: "defaults" })}>View Justification report</Btn> : /fvu/i.test(trail) ? <Btn onClick={() => p.onOpen({ kind: "revised" })}>Revised Return</Btn> : <Btn onClick={() => p.onOpen({ kind: "cert" })}>Form {p.page.form.certificate}</Btn>}</p>}
      {asked && <OfReturn ret={p.page.ret}>{(head) => <Requests head={head} />}</OfReturn>}
    </Frame>
  );
}

function Requests({ head }: { head: Header }) {
  const q = useQuery({ queryKey: ["tds-return", head.id, "filing"], queryFn: () => filing.page(head.id), staleTime: 0 }), { busy, error, run } = useRun(head.id);
  return <>{error && <Wrong text={error.text} />}{q.data ? <TdsRequests d={q.data} head={head} busy={busy} run={run} /> : <p>{q.error ? errorText(q.error) : "Looking…"}</p>}</>;
}

/** The CSI file: where it is, and where it is used. */
export function Csi(p: WinProps) {
  const d = useQuery({ queryKey: ["tds-report", p.place.file, p.place.form, p.place.quarter, "login", {}], queryFn: () => work.report(p.place, "login"), staleTime: 0, gcTime: 0 }).data, url = d?.links[1], tan = d?.tabs[0]?.rows.find((r) => r.cells[0] === "TAN");
  return (
    <Frame title="Download Challan Input File" name="csi" width={560} onClose={p.onClose} foot={<>{url && !p.page.file.demo && <a className="tw-btn tw-main" href={url.url} target="_blank" rel="noopener noreferrer">Open {url.label}</a>}<Btn onClick={() => p.onOpen({ kind: "ereturn" })}>Use the file in the e-Return</Btn><Btn onClick={p.onClose}>Close</Btn></>}>
      <p>1. Open the portal, e-Pay Tax, tab "Challan Status Inquiry". Enter the TAN {tan?.cells[1] ?? ""} and confirm with the OTP.</p><p>2. Take the period of the payments: from the first payment to the last one of this quarter. Download the challan file; its name ends with .csi.</p><p>3. Choose it in the window Generate / validate e-Return. It is kept there for the next time.</p>
      {p.page.file.demo && <p className="tw-small">Demo client: its numbers are never taken to a government site.</p>}
    </Frame>
  );
}

// ---------------------------------------------------------------- help

export function Help(p: WinProps) {
  const { win, place, field } = p, k = win.kind, cell = k === "cellHelp", trail = win.trail ?? [], topic = cell ? win.field ?? field?.key ?? "" : win.text ?? ({ revChallan: "how to add challans", excelHelp: "excel" } as Record<string, string>)[k] ?? trail.slice(1).reverse().join(" ");
  const q = useQuery({ queryKey: ["tds-help", place.form, place.quarter, place.screen, cell, topic], queryFn: () => work.help(place, topic || "faq", cell && !!topic), staleTime: 60_000 });
  return <Frame title={cell ? "Cell Help" : "Help"} name="help" width={560} onClose={p.onClose} foot={<Btn main onClick={p.onClose}>Close</Btn>}>{q.data ? <><p><b>{q.data.title}</b></p>{q.data.text.map((t, i) => <p key={i}>{t}</p>)}{cell && topic === "dept_name" && <Department {...p} />}</> : <p>{q.error ? errorText(q.error) : "Opening…"}</p>}</Frame>;
}

const KEYS: [string, string][] = [["Enter, Tab", "Take the value and go to the next field. After the last field: the first field of the next column"], ["Shift+Enter, Shift+Tab", "Back"], ["Arrow keys", "To the cell beside, above or below"], ["F1", "FAQ"], ["F2", "Edit: the cursor goes behind the text"], ["F3", "Add to List"], ["F4, Alt+Down", "Open the list or the window of the cell"], ["Esc", "Give up what was typed, close a list or a window"], ["F6", "Tax Year Change"], ["F7", "Options"], ["F8", "Deductor"], ["F9", "Cell Help"], ["F10", "Challan"], ["F11", "Deductee"], ["F12", "Deduction"], ["Ctrl+S", "Save"], ["Ctrl+O", "Open / Search files"], ["Ctrl+R", "e-Return"], ["Ctrl+E", "Excel Import/Export"], ["Ctrl+F", "Find"], ["Ctrl+N, Ctrl+W", "New and Exit. Chrome keeps these two for itself; in the installed app they work, in a browser tab use the File menu"]];
export const Keys = (p: WinProps) => <Frame title="Keyboard shortcuts" name="keys" width={620} onClose={p.onClose} foot={<Btn main onClick={p.onClose}>Close</Btn>}><table className="tw-tb" style={{ width: "100%" }}><tbody>{KEYS.map(([a, b]) => <tr key={a}><td className="tw-w"><b>{a}</b></td><td>{b}</td></tr>)}</tbody></table></Frame>;

export function Lock(p: WinProps) {
  return <Frame title={p.page.locked ? "This return is filed" : "This return is open"} name="lock" onClose={p.onClose} foot={<>{p.page.locked && <Btn onClick={() => p.onOpen({ kind: "revised" })}>Revised Return</Btn>}<Btn main onClick={p.onClose}>Close</Btn></>}><p>{p.page.locked ? "Nothing in it can be changed any more, by nobody. What was wrong is put right with a revised return." : "It can be changed until its token number is entered. From then on it is locked with what it contains."}</p></Frame>;
}

// ---------------------------------------------------------------- options and settings

export interface Options { sound: boolean }
const PLACE = "tds-work-options";
export function readOptions(): Options { try { return { sound: false, ...JSON.parse(localStorage.getItem(PLACE) ?? "{}") }; } catch { return { sound: false }; } }

export function OptionsWindow(p: WinProps) {
  const [o, setO] = useState(readOptions);
  return <Frame title="Options" name="options" width={440} onClose={p.onClose} foot={<><Btn main onClick={() => { try { localStorage.setItem(PLACE, JSON.stringify(o)); } catch { /* the browser keeps nothing */ } p.onSay("The options are saved on this computer."); p.onClose(); }}>OK</Btn><Btn onClick={p.onClose}>Close</Btn></>}>
    <label className="tw-op"><input type="checkbox" checked={o.sound} onChange={(e) => setO({ ...o, sound: e.target.checked })} />A short sound when a message comes</label><p className="tw-small">These options are for you, on this computer.</p></Frame>;
}

/** The name the portal shows for this TAN, noted by the person who looked it up. */
function Department(p: WinProps) {
  const now = p.page.left?.find((r) => r.key === "dept_name")?.value ?? "", [name, setName] = useState(now), { busy, error, run } = useTry(), qc = useQueryClient();
  const keep = () => run(async () => { await work.noteDepartment(p.place, name); await qc.invalidateQueries({ queryKey: ["tds-work"] }); p.onSay("The name is noted."); p.onClose(); });
  return <><p style={{ display: "flex", gap: 8 }}><input aria-label="Name as per department records" style={{ flex: 1 }} value={name} onChange={(e) => setName(e.target.value)} disabled={!p.page.can.PREPARE || p.page.locked} /><Btn disabled={busy || name === now || !p.page.can.PREPARE || p.page.locked} onClick={keep}>Note the name</Btn></p><Wrong text={error} /></>;
}

export function SettingsWindow(p: WinProps) {
  const nav = useNavigate(), qc = useQueryClient(), [asking, setAsking] = useState(false), { busy, error, run } = useTry(), where = useQuery({ queryKey: ["tds-where"], queryFn: work.where, staleTime: 0 }).data;
  const go = (to: string) => { p.onClose(); nav(to); };
  return <>
    <Frame title="Settings" name="settings" width={520} onClose={p.onClose} foot={<Btn main onClick={p.onClose}>Close</Btn>}>
      <table className="tw-tb" style={{ width: "100%" }}><tbody>
        <tr><td>Rates, limits and due dates, and who confirmed them</td><td><Btn onClick={() => go(`/tds/rates?fy=${p.page.file.fy}`)}>Open</Btn></td></tr>
        <tr><td>Who may see, prepare, file and change rates</td><td><Btn onClick={() => go("/tds/rates")}>Open</Btn></td></tr>
        <tr><td>Letterhead and settings of the firm</td><td><Btn onClick={() => go("/settings")}>Open</Btn></td></tr>
        <tr><td>Entries that were added to a list with F3</td><td><Btn onClick={() => p.onOpen({ kind: "userList" })}>Open</Btn></td></tr>
        <tr><td>Demo data: a made-up client to try everything with</td><td>{where?.has_demo ? <Btn disabled={busy || !p.page.can.PREPARE} onClick={() => setAsking(true)}>Remove the demo data</Btn> : <Btn disabled={busy || !p.page.can.PREPARE} onClick={() => p.onOpen({ kind: "demo" })}>Open demo client</Btn>}</td></tr></tbody></table>
      <Wrong text={asking ? "" : error} />
    </Frame>
    {asking && <Ask title="Remove the demo data" yes="Yes, remove it" busy={busy} error={error} onClose={() => setAsking(false)} onYes={() => run(async () => { await work.removeDemo(); qc.clear(); p.onSay("The demo data is removed."); nav("/tds"); })}><p>The demo client goes away with everything that was typed in it. Your own clients are not touched.</p></Ask>}
  </>;
}

export function UserLists(p: WinProps) {
  const q = useQuery({ queryKey: ["tds-own-lists"], queryFn: work.userLists, staleTime: 0 }), qc = useQueryClient(), { busy, error, run } = useTry(), can = p.page.can.PREPARE;
  const drop = (id: number) => run(async () => { await work.dropFromList(id); await q.refetch(); await qc.invalidateQueries({ queryKey: ["tds-work"] }); });
  return (
    <Frame title="User Generated List" name="userList" width={520} onClose={p.onClose} foot={<Btn main onClick={p.onClose}>Close</Btn>}>
      <p>F3 in a cell adds its text to the list of that cell. Here they can be taken out again; what was typed in a return stays.</p>
      <div className="tw-scroll" style={{ maxHeight: 340 }}><table className="tw-tb" style={{ width: "100%" }}><tbody>{q.data?.lists.flatMap((l) => [<tr key={l.list} className="tw-tot"><td colSpan={2}>{l.name}</td></tr>, ...(l.items.length ? l.items.map((x) => <tr key={x.id}><td>{x.label}</td><td style={{ width: 90 }}><Btn disabled={busy || !can} onClick={() => drop(x.id)}>Delete</Btn></td></tr>) : [<tr key={`${l.list}-`}><td colSpan={2}>Nothing was added.</td></tr>])])}</tbody></table></div><Wrong text={error || (q.error ? errorText(q.error) : "")} />
    </Frame>
  );
}

export function Blank(p: WinProps) {
  const { busy, error, run } = useTry();
  return <Frame title="Blank Forms" name="blank" width={560} onClose={p.onClose} foot={<Btn main onClick={p.onClose}>Close</Btn>}><p>An empty form of {p.page.file.fy} as PDF, to print and fill by hand.</p><table className="tw-tb" style={{ width: "100%" }}><tbody>{p.page.forms.map((f) => <tr key={f.purpose}><td><b>Form {f.number}</b></td><td>{f.what}</td><td><Btn disabled={busy} onClick={() => run(() => work.blank({ ...p.place, form: f.number }))}>PDF</Btn></td></tr>)}</tbody></table><Wrong text={error} /></Frame>;
}

export function Merge(p: WinProps) {
  const [files, setFiles] = useState<File[]>([]), { busy, error, run } = useTry(), [said, setSaid] = useState("");
  const move = (i: number, by: number) => setFiles((all) => { const to = [...all], x = to.splice(i, 1)[0]; to.splice(i + by, 0, x); return to; });
  return (
    <Frame title="PDF Merge Utility" name="merge" width={560} onClose={p.onClose} foot={<><Btn main disabled={busy || files.length < 2} onClick={() => run(async () => { await work.merge(files); setSaid("The joined file is saved on your computer. Nothing of it is kept here."); })}>{busy ? "Joining…" : "Merge"}</Btn><Btn onClick={p.onClose}>Close</Btn></>}>
      <p>Choose two or more PDF files. They are joined in this order.</p><input type="file" multiple accept="application/pdf,.pdf" aria-label="PDF files" onChange={(e) => { setFiles((all) => [...all, ...(e.target.files ?? [])]); e.target.value = ""; setSaid(""); }} />
      {files.length > 0 && <table className="tw-tb" style={{ width: "100%", marginTop: 10 }}><tbody>{files.map((f, i) => <tr key={`${i}${f.name}`}><td>{i + 1}</td><td>{f.name}</td><td className="tw-w"><Btn disabled={!i} aria-label={`${f.name}: up`} onClick={() => move(i, -1)}>↑</Btn> <Btn disabled={i === files.length - 1} aria-label={`${f.name}: down`} onClick={() => move(i, 1)}>↓</Btn> <Btn aria-label={`${f.name}: take out`} onClick={() => setFiles((all) => all.filter((_, j) => j !== i))}>×</Btn></td></tr>)}</tbody></table>}
      <Said text={said} /><Wrong text={error} />
    </Frame>
  );
}
