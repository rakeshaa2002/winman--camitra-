// What happens after a button: the server answers with what to do next, and this does it (address, window, question, file, paper).
import { useEffect, useRef, useState, type ReactNode } from "react";
import { openFile, openForm } from "../api";
import { token, useHere, type Answer, type Cheque, type Here, type Picks, type WinField, type WinSpec } from "./api";
import { closeWin, DateIn, openWin, Pick, say, St, TextIn, toast, why, type Opt } from "./ui";

type Values = Record<string, unknown>;
export type Send = (v: Values | null, ok: string[], token: string) => Promise<Answer>;
export interface After { tab?: (t: string) => void; clear?: () => void; done?: () => void }

/** Sends, and answers every question the server has before it does it. */
export async function perform(here: Here, send: Send, after: After = {}, v: Values | null = null, ok: string[] = [], tk = token()): Promise<void> {
  let a: Answer;
  try { a = await send(v, ok, tk); } catch (e) { toast(why(e), true); return; }
  const again = (nv: Values | null, nok: string[]) => perform(here, send, after, nv, nok, tk);
  if (a.ask) return question(here, a.ask, (code) => again(v, [...ok, code]), (text) => again({ ...v, why: text }, ok));
  if (a.win) { const id = openWin(a.win.title, <WinForm spec={a.win} send={(x) => { closeWin(id); return again(x, ok); }} cancel={() => closeWin(id)} />, { w: a.win.wide ?? 520 }); if (a.cheque) printCheques([a.cheque]); return; }
  let changed = true;
  if (a.say) say(a.say.title, a.say.text);
  if (a.menu) { const id = openWin("Choose", <div className="pop" style={{ position: "static", border: 0, boxShadow: "none", padding: 0 }}>{a.menu.map(([t, to]) => <button key={t} type="button" onClick={() => { closeWin(id); to.startsWith("do:") ? again({ ...v, key: to.slice(3) }, ok) : here.go(to); }}>{t}</button>)}</div>, { w: 360 }); changed = false; }
  if (a.link) { const url = location.origin + a.link.path; openWin(a.link.title, <><p style={{ marginTop: 0 }}>{a.link.text}</p><input className="in" readOnly value={url} onFocus={(e) => e.target.select()} /></>, { w: 560, foot: <button className="btn main" onClick={() => navigator.clipboard.writeText(url).then(() => toast("The link is copied"), () => toast("Copy it from the field", true))}>Copy Link</button> }); }
  if (a.attach) { attach(here, a.attach.page, a.attach.key); changed = false; }
  if (a.print) { printPapers(here, a.print, a.how, a.copies); changed = false; }
  if (a.cheque || a.cheques) printCheques(a.cheques ?? [a.cheque!]);
  if (a.download) (a.download.startsWith("backup/") ? openForm(`/accounting/${here.client}/${a.download}`, new FormData()) : openFile(`/accounting/${here.client}/${/^(einvoice|ewaybill)/.test(a.download) ? "json/" : ""}${a.download}`, undefined, true)).catch((e) => toast(why(e), true));
  if (a.mailto) location.href = a.mailto;
  if (a.open) window.open(a.open, "_blank", "noopener");
  if (a.toast) toast(a.toast);
  if (a.clear) after.clear?.();
  if (a.tab) { after.tab?.(a.tab); changed = false; }
  if (changed && !a.go) here.fresh();
  if (a.go) { here.fresh(); here.go(a.go); }
  after.done?.();
}

export function question(here: Here, q: NonNullable<Answer["ask"]>, yes: (code: string) => void, reason: (why: string) => void) {
  if (q.ask === "why") {
    const Why = () => { const [t, setT] = useState(""); return <form onSubmit={(e) => { e.preventDefault(); if (!t.trim()) { toast("Write the reason", true); return; } closeWin(id); reason(t.trim()); }}><p style={{ marginTop: 0 }}>{q.text}</p><textarea className="in" autoFocus aria-label="Reason" value={t} onChange={(e) => setT(e.target.value)} /><div style={{ display: "flex", gap: 9, marginTop: 12 }}><button className="btn main">{q.yes ?? "Save"}</button><button type="button" className="btn" onClick={() => closeWin(id)}>Cancel</button></div></form>; };
    const id = openWin(q.title, <Why />, { w: 480 });
    return;
  }
  const id: number = openWin(q.title, <p style={{ margin: 0, whiteSpace: "pre-line" }}>{q.text}</p>, { w: 480, foot: <><button className="btn main" autoFocus onClick={() => { closeWin(id); q.ask === "go" ? here.go(q.go!) : yes(q.code!); }}>{q.yes ?? "Yes"}</button><button className="btn" onClick={() => closeWin(id)}>Cancel</button></> });
}

/** The list behind a field; the server knows what belongs into it. */
export const source = (here: Here, kind: string, of: string, more: Record<string, string> = {}) => () => here.api.pick(kind, of, more) as Promise<Picks>;
export const plainOpts = (x: string[] | undefined): Opt[] | undefined => x?.map((o) => [o, o]);
const LISTED = new Set(["list", "account", "party", "tax", "item", "user", "tags", "choice"]);

export function WinForm({ spec, send, cancel, extra }: { spec: WinSpec; send: (v: Values) => void; cancel: () => void; extra?: ReactNode }) {
  const here = useHere();
  const [v, setV] = useState<Values>(() => Object.fromEntries(spec.fields.map((f) => [f.key, f.v ?? ""]))), [text, setText] = useState<Record<string, string>>(() => Object.fromEntries(spec.fields.map((f) => [f.key, f.text ?? String(f.v ?? "")])));
  const [rows, setRows] = useState<Record<string, string>>(() => Object.fromEntries((spec.table?.rows ?? []).map((r) => [r.key, r.amt ?? ""]))), [ticks, setTicks] = useState<Record<string, boolean>>({}), [find, setFind] = useState("");
  const now = useRef(v);
  const set = (k: string, x: unknown, t?: string) => { now.current = { ...now.current, [k]: x }; setV(now.current); if (t !== undefined) setText((o) => ({ ...o, [k]: t })); };
  const go = () => {
    const empty = spec.fields.find((f) => f.must && f.k !== "ticks" && !String(now.current[f.key] ?? "").trim());
    if (empty) { toast(`${empty.l} must be filled`, true); return; }
    send({ ...now.current, ...(spec.table ? { rows, keys: Object.keys(ticks).filter((k) => ticks[k]), ticks } : {}) });
  };
  const shown = (spec.table?.rows ?? []).filter((r) => !find || r.v.join(" ").toLowerCase().includes(find.toLowerCase()));
  return (
    <form onSubmit={(e) => { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur(); setTimeout(go); }}>
      {spec.note && <p className="note" style={{ marginTop: 0, whiteSpace: "pre-line" }}>{spec.note}</p>}
      {spec.fields.filter((f) => f.k !== "hidden").map((f) => <div key={f.key} className={`f ${f.must ? "must" : ""}`}><label>{f.k === "tick" ? "" : f.l}{f.must ? "*" : ""}</label><div><WinControl f={f} v={v[f.key]} text={text[f.key]} set={(x, t) => set(f.key, x, t)} here={here} /></div></div>)}
      {spec.table && <>
        {!!spec.search && <input className="in" style={{ marginBottom: 8 }} placeholder="Search" aria-label="Search" value={find} onChange={(e) => setFind(e.target.value)} />}
        <div className="ofl" style={{ maxHeight: 340, overflow: "auto" }}><table className="t tight"><thead><tr>{shown.some((r) => r.tick !== undefined) && <th className="ck" />}{spec.table.cols.map(([c, r]) => <th key={c} className={r ? "r" : ""}>{c}</th>)}</tr></thead>
          <tbody>{shown.map((r) => <tr key={r.key}>{r.tick !== undefined && <td className="ck"><input type="checkbox" aria-label={r.v[0]} checked={ticks[r.key] ?? r.tick} onChange={(e) => setTicks({ ...ticks, [r.key]: e.target.checked })} /></td>}{r.v.map((c, n) => <td key={n} className={spec.table!.cols[n]?.[1] ? "r" : ""}>{c}</td>)}{r.amt !== undefined && <td className="r" style={{ width: 130 }}><TextIn num cls="r" label={`${spec.table!.cols.at(-1)![0]}, ${r.v[0]}`} v={rows[r.key] ?? ""} take={(x) => setRows((o) => ({ ...o, [r.key]: x }))} /></td>}</tr>)}</tbody></table></div>
      </>}
      {extra}
      <div style={{ display: "flex", gap: 9, marginTop: 14 }}><button className="btn main">{spec.yes || "Save"}</button><button type="button" className="btn" onClick={cancel}>Cancel</button></div>
    </form>
  );
}
export function WinControl({ f, v, text, set, here }: { f: WinField; v: unknown; text: string; set: (x: unknown, t?: string) => void; here: Here }) {
  const s = v == null ? "" : String(v), help = f.help && <small>{f.help}</small>;
  if (LISTED.has(f.k)) return <><Pick label={f.l} text={text} v={s} opts={plainOpts(f.opts)} load={f.opts ? undefined : source(here, f.k, f.a ?? "")} take={(x, o) => set(x, o[1])} />{help}</>;
  if (f.k === "seg") return <><div className="seg">{f.opts?.map((o) => <label key={o}><input type="radio" name={f.key} checked={o === s} onChange={() => set(o)} />{o}</label>)}</div>{help}</>;
  if (f.k === "tick") return <label className="tick"><input type="checkbox" checked={!!v} onChange={(e) => set(e.target.checked)} />{f.l}{help}</label>;
  if (f.k === "sw") return <div className="onoff"><Switch on={!!v} label={f.l} set={() => set(!v)} />{help}</div>;
  if (f.k === "ticks") return <div>{f.opts?.map((o) => { const have = (v as string[] | undefined) ?? []; return <label key={o} className="tick"><input type="checkbox" checked={have.includes(o)} onChange={(e) => set(e.target.checked ? [...have, o] : have.filter((x) => x !== o))} />{o}</label>; })}{help}</div>;
  if (f.k === "grey") return <><button type="button" className="btn sm" disabled title="Not available yet">Not available yet</button>{help}</>;
  if (f.k === "colour") return <><input type="color" aria-label={f.l} value={/^#[0-9a-f]{6}$/i.test(s) ? s : "#1E2A78"} style={{ width: 60, height: 30, padding: 2 }} onChange={(e) => set(e.target.value)} />{help}</>;
  if (f.k === "logo") return <Picture f={f} v={s} set={set} />;
  if (f.k === "grid") return <><Grid cols={(f.cols ?? []) as [string, string, string[]?][]} rows={((v as string[][] | undefined) ?? []).map((r, n) => ({ key: String(n), v: r }))} add={f.add} set={(r) => set(r.map((x) => x.v))} today={here.frame.today} />{help}</>;
  if (f.k === "date") return <><DateIn label={f.l} v={s} today={here.frame.today} take={set} />{help}</>;
  if (f.k === "show") return <div className="show" style={{ whiteSpace: "pre-line" }}>{f.text || s}{help}</div>;
  if (f.k === "area") return <><textarea className="in" style={{ height: s.length > 160 ? 190 : 66 }} aria-label={f.l} value={s} onChange={(e) => set(e.target.value)} />{help}</>;
  if (f.k === "num" || f.k === "money") return <><TextIn num label={f.l} v={s} take={set} soon={set} />{help}</>;
  return <><input className="in" aria-label={f.l} type={f.k === "secret" ? "password" : "text"} autoComplete={f.k === "secret" ? "new-password" : "off"} value={s} onChange={(e) => set(e.target.value)} />{help}</>;
}

export const Switch = ({ on, label, set, off }: { on: boolean; label: string; set: () => void; off?: boolean }) => <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={off} className={`sw ${on ? "on" : ""}`} onClick={set} />;

/** A picture that is kept with the settings: the logo, a signature. */
function Picture({ f, v, set }: { f: WinField; v: string; set: (x: unknown) => void }) {
  const take = (files: FileList) => {
    const file = files[0];
    if (!/^image\/(png|jpeg)$/.test(file.type)) { toast("Choose a PNG or JPG picture", true); return; }
    if (file.size > 1_048_576) { toast("The picture is larger than 1 MB", true); return; }
    const r = new FileReader(); r.onload = () => set(String(r.result)); r.readAsDataURL(file);
  };
  return <div className="pict">{v && <img src={v} alt={f.l} />}<button type="button" className="btn sm" onClick={() => choose(false, take, ".png,.jpg,.jpeg")}>{v ? "Another picture" : "Upload"}</button>{v && <button type="button" className="btn sm" onClick={() => set("")}>Remove</button>}{f.help && <small>{f.help}</small>}</div>;
}

export interface GridRow { key: string; v: string[]; fixed?: boolean; go?: string; bad?: boolean }
/** A table to type in. Enter and the arrows go down, Tab goes on. */
export function Grid({ cols, rows, set, add, today, foot, linktext, off }: { cols: [string, string, string[]?][]; rows: GridRow[]; set: (r: GridRow[]) => void; add?: boolean | number; today: string; foot?: string[][]; linktext?: string; off?: boolean }) {
  const here = useHere(), box = useRef<HTMLTableElement>(null), right = (k: string) => k === "num" || k === "money";
  const put = (r: number, c: number, x: string) => set(rows.map((y, n) => (n === r ? { ...y, v: y.v.map((z, i) => (i === c ? x : z)) } : y)));
  const move = (e: React.KeyboardEvent, r: number, c: number) => { const by = e.key === "ArrowDown" || e.key === "Enter" ? 1 : e.key === "ArrowUp" ? -1 : 0; if (!by || e.defaultPrevented) return; for (let n = r + by; n >= 0 && n < rows.length; n += by) { const i = box.current?.querySelector<HTMLElement>(`[data-at="${n}|${c}"] .in`); if (i) { e.preventDefault(); i.focus(); return; } } if (e.key === "Enter") e.preventDefault(); };
  return <><div className="ofl"><table className="t tight" ref={box}><thead><tr>{cols.map(([c, k]) => <th key={c} className={right(k) ? "r" : ""}>{c}</th>)}{!!add && !off && <th className="ck" />}</tr></thead>
    <tbody>{rows.map((r, n) => <tr key={r.key || `n${n}`}>{cols.map(([c, k, o], i) => { const v = r.v[i] ?? ""; return <td key={c} data-at={`${n}|${i}`} className={`${right(k) ? "r" : ""} ${r.bad && i === cols.length - 1 ? "red" : ""}`} onKeyDown={(e) => k !== "list" && k !== "date" && move(e, n, i)}>
      {r.fixed || off || k === "show" ? <>{v}{r.go && linktext && right(k) && (i === cols.length - 1) && <><br /><a role="link" tabIndex={0} onClick={() => here.go(r.go!)} onKeyDown={(e) => e.key === "Enter" && here.go(r.go!)}>{linktext}</a></>}</>
        : k === "list" ? <Pick label={c} text={v} v={v} opts={plainOpts(o)} take={(x) => put(n, i, x)} /> : k === "date" ? <DateIn label={c} v={v} today={today} take={(x) => put(n, i, x)} /> : <TextIn num={right(k)} label={`${c}, ${r.v[0] || "new"}`} v={v} take={(x) => x !== v && put(n, i, x)} />}</td>; })}
      {!!add && !off && <td className="ck"><button type="button" className="ib" aria-label="Take out this row" onClick={() => set(rows.filter((_, x) => x !== n))}>{"\u00d7"}</button></td>}</tr>)}
      {foot?.map((l, n) => <tr key={`f${n}`} className={n !== 1 ? "sum" : ""}>{l.map((x, i) => <td key={i} className={right(cols[i]?.[1]) ? "r" : ""}>{n !== 1 ? <b>{x}</b> : x}</td>)}</tr>)}</tbody></table></div>
    {!!add && !off && <button type="button" className="btn link" onClick={() => set([...rows, { key: "", v: cols.map(([, k, o]) => (k === "list" ? o?.[0] ?? "" : "")) }])}>+ New row</button>}</>;
}

// ------------------------------------------------ files
export async function sendFiles(here: Here, files: FileList | File[], page = "", key = "", folder = "") {
  const form = new FormData();
  if (page) form.append("page", page);
  if (key) form.append("key", key);
  if (folder) form.append("folder", folder);
  [...files].forEach((f) => form.append("file", f));
  const r = (await here.api.upload(form)) as unknown as { files?: { key: string; name: string; read?: boolean }[]; twice?: string[] };
  return { files: r.files ?? [], twice: r.twice ?? [] };
}
export function choose(many: boolean, take: (f: FileList) => void, accept = ".pdf,.png,.jpg,.jpeg,.xlsx,.xls,.docx,.csv,.txt") {
  const i = document.createElement("input");
  i.type = "file"; i.multiple = many; i.accept = accept;
  i.onchange = () => i.files?.length && take(i.files);
  i.click();
}
function attach(here: Here, page: string, key: string) {
  choose(true, (f) => sendFiles(here, f, page, key).then(({ files: x, twice }) => { if (x.length) toast(`${x.length} ${x.length === 1 ? "file" : "files"} added`); if (twice.length) say("The same file twice", twice.join("\n")); here.fresh(); }, (e) => toast(why(e), true)));
}

// ------------------------------------------------ paper: the browser prints, or saves as PDF
let PrintBlocks: ((p: { blocks: never[]; how?: string }) => ReactNode) | null = null;
/** The drawing of papers registers itself here, so that this file does not need it to start. */
export const drawsPaper = (f: typeof PrintBlocks) => { PrintBlocks = f; };
export async function printPapers(here: Here, of: [string, string][], how = "", copies: string[] = []) {
  try {
    const r = await here.api.get<{ papers: { title: string; blocks: never[] }[]; demo: boolean }>("print", { of: of.map((x) => x.join("/")).join(","), how, copies: copies.join("|") });
    printNode(<>{r.papers.map((p, n) => <div key={n}>{PrintBlocks && <PrintBlocks blocks={p.blocks} how={how} />}</div>)}</>, r.papers.length === 1 ? r.papers[0].title : `${r.papers.length} documents`);
  } catch (e) { toast(why(e), true); }
}
import { createRoot } from "react-dom/client";
import { HereContext } from "./api";
/** Prints only this and not the page around it. */
export function printNode(what: ReactNode, title: string) {
  const box = document.createElement("div"), was = document.title;
  box.className = "ac printing";
  document.body.append(box);
  const root = createRoot(box), noop = () => undefined;
  const Ready = () => { useEffect(() => { const t = setTimeout(() => { document.body.classList.add("ac-print"); document.title = title.replace(/[\\/:*?"<>|]/g, "-"); window.print(); document.body.classList.remove("ac-print"); document.title = was; root.unmount(); box.remove(); }, 150); return () => clearTimeout(t); }, []); return null; };
  root.render(<HereContext.Provider value={{ go: noop, toast, fresh: noop } as unknown as Here}>{what}<Ready /></HereContext.Provider>);
}
function printCheques(all: Cheque[]) {
  const at = (c: Cheque, k: string) => ({ left: `${c.at[k]![0]}mm`, top: `${c.at[k]![1]}mm`, width: `${c.at[k]![2]}mm` });
  printNode(<>{all.map((c, n) => <div key={n} className="cheque"><span className="d" style={at(c, "d")}>{[...c.digits].map((x, i) => <i key={i}>{x}</i>)}</span><span className="ap" style={at(c, "ap")}>A/C PAYEE ONLY</span><b className="p" style={at(c, "p")}>{c.pay}</b><span className="w" style={at(c, "w")}>{c.words}</span><b className="a" style={at(c, "a")}>{c.amount}/-</b></div>)}</>, "Cheque");
}
export { St };
