// The body of a record: papers, tables, facts, figures and comments, as the server lists them.
import { createContext, useContext, useEffect, useState } from "react";
import { imageUrl } from "../api";
import { useHere, type Block, type Cell } from "./api";
import { drawsPaper, perform } from "./run";
import { CellView, Empty, toast, why } from "./ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
/** The record that is open, for the actions that stand in its tables. */
export const RecordAt = createContext<[string, string]>(["", ""]);
export function Blocks({ blocks, how }: { blocks: Block[]; how?: string }) {
  return <>{blocks.map((b, n) => <One key={n} b={b} how={how} />)}</>;
}
drawsPaper(Blocks as never);

function One({ b, how }: { b: Block; how?: string }) {
  const { go } = useHere();
  switch (b.b) {
    case "paper": return <PaperView p={b} how={how} />;
    case "table": return <TableBlock b={b} />;
    case "note": return b.tone ? <div className={`warn ${b.tone}`}>{b.text}</div> : <div className="pad" style={{ paddingBottom: 0 }}><p className="note" style={{ margin: 0 }}>{b.text}</p></div>;
    case "facts": return b.rows.length ? <div className="pad" style={{ paddingBottom: 6 }}>{b.title && <h3>{b.title}</h3>}<Facts rows={b.rows} /></div> : null;
    case "figures": return <div className="figs">{b.rows.map(([t, v, tone]: string[]) => <span key={t}><small>{t}</small><b className={tone ?? ""}>{v}</b></span>)}{b.go && <button type="button" className="btn sm" style={{ alignSelf: "center" }} onClick={() => go(b.go)}>{b.text ?? "Open"}</button>}</div>;
    case "cards": return <div className="pad"><div className="cards">{b.items.map((c: any, n: number) => <div key={n} className={`card s${c.span}`}>{c.title && <header><h2>{c.title}</h2>{c.small && <small>{c.small}</small>}</header>}<div className="in1"><Blocks blocks={c.blocks} /></div></div>)}</div></div>;
    case "comments": return <Comments b={b} />;
    default: return null;
  }
}
export const Facts = ({ rows }: { rows: [string, Cell][] }) => <dl className="facts">{rows.map(([t, v]) => [<dt key={t}>{t}</dt>, <dd key={`${t}|`}>{typeof v === "object" ? <CellView c={v} /> : String(v)}</dd>])}</dl>;

function TableBlock({ b }: { b: Block }) {
  const here = useHere(), undo = b.rows.some((r: any) => r.undo), at = useContext(RecordAt);
  return (
    <div className="tb">
      {(b.title || b.new) && <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "14px 20px 6px" }}>{b.title && <h3 style={{ margin: 0 }}>{b.title}</h3>}{b.new && <button type="button" className="btn link" onClick={() => here.go(b.new)}>+ New</button>}</div>}
      {b.note && <p className="note" style={{ margin: "8px 20px" }}>{b.note}</p>}
      {b.rows.length ? <div className="ofl"><table className="t tight"><thead><tr>{b.cols.map((c: any, n: number) => <th key={n} className={c.r ? "r" : ""}>{c.c}</th>)}{undo && <th />}</tr></thead>
        <tbody>{b.rows.map((r: any, n: number) => <tr key={n} className={`${r.go ? "go" : ""} ${r.sum ? "sum" : ""}`} tabIndex={r.go ? 0 : undefined} onKeyDown={(e) => { if (e.key === "Enter" && r.go) here.go(r.go); }} onClick={() => r.go && !getSelection()?.toString() && here.go(r.go)}>{r.v.map((c: Cell, i: number) => <td key={i} className={b.cols[i]?.r ? "r" : ""}><CellView c={c} /></td>)}{undo && <td className="r">{r.undo && <button type="button" className="btn link" onClick={(e) => { e.stopPropagation(); perform(here, (v, ok, token) => here.api.act(at[0], at[1], { do: r.undo.do, v, ok, token }), {}, { key: r.undo.key }); }}>{r.undo.text ?? "Remove"}</button>}</td>}</tr>)}</tbody></table></div>
        : <p className="grey" style={{ margin: "6px 20px 14px" }}>{b.empty ?? "Nothing here yet"}</p>}
    </div>
  );
}

function Comments({ b }: { b: Block }) {
  const here = useHere(), [t, setT] = useState(""), [out, setOut] = useState(false), [busy, setBusy] = useState(false);
  const add = async () => { setBusy(true); try { await here.api.post(`comment/${b.page}/${encodeURIComponent(b.key)}`, { text: t, out }); setT(""); setOut(false); toast("Comment added"); here.fresh(); } catch (e) { toast(why(e), true); } setBusy(false); };
  return (
    <div className="pad">
      <textarea className="in" aria-label="Comment" placeholder={out ? "Write to the customer" : "Write a comment for the team"} style={{ maxWidth: 560 }} value={t} onChange={(e) => setT(e.target.value)} />
      {b.out && <label style={{ display: "flex", gap: 8, marginTop: 6 }}><input type="checkbox" checked={out} onChange={(e) => setOut(e.target.checked)} />Show it to the customer in the portal</label>}
      <button type="button" className="btn sm" style={{ marginTop: 8 }} disabled={busy || !t.trim()} onClick={add}>Add Comment</button>
      <h3 style={{ marginTop: 18 }}>All changes, nobody can switch this off</h3>
      <div className="hist">{b.rows.map((r: any, n: number) => <div key={n}><small>{[r.when, r.who].filter(Boolean).join(" | ")}</small><br /><span style={{ whiteSpace: "pre-line" }}>{r.comment ? <b>{r.text}</b> : r.text}</span>{r.why && <><br /><small>Reason: {r.why}</small></>}{r.old?.length > 0 && <table className="diff"><tbody>{r.old.map((o: any[], i: number) => <tr key={i}>{o.map((c, k) => <td key={k}>{String(c)}</td>)}</tr>)}</tbody></table>}</div>)}</div>
    </div>
  );
}

export function Qr({ rows }: { rows: string[] }) {
  const n = rows.length, d = rows.map((r, y) => [...r].map((c, x) => (c === "1" ? `M${x} ${y}h1v1h-1z` : "")).join("")).join("");
  return <svg className="qrc" viewBox={`-3 -3 ${n + 6} ${n + 6}`} shapeRendering="crispEdges" role="img" aria-label="UPI QR code"><rect x="-3" y="-3" width={n + 6} height={n + 6} fill="#fff" /><path d={d} /></svg>;
}

export function PaperView({ p, how }: { p: Block; how?: string }) {
  const { go } = useHere();
  const bare = how === "note" || how === "slip", money = new Set<number>();
  let cols: any[] = p.cols ?? [];
  if (bare) cols.forEach((c, n) => { if (c.r && !/^(Qty|Quantity)$/.test(c.c)) money.add(n); });
  const look = p.look as Record<string, string> | undefined, word = (t: string) => p.names?.[t] ?? t;
  const keep = (x: any[]) => x.filter((_, n) => !money.has(n));
  cols = keep(cols);
  const grouped = cols.some((c) => c.g), heads: any[] = [];
  cols.forEach((c) => { const last = heads[heads.length - 1]; if (c.g && last?.g === c.g) last.n++; else heads.push(c.g ? { g: c.g, n: 1 } : { ...c, n: 1 }); });
  return (
    <div className="paper" style={look ? { ["--navy" as string]: look.colour, fontFamily: `"${look.font}", Inter, sans-serif`, fontSize: +look.fontsize || 12, maxWidth: look.way === "Landscape" ? 1120 : look.size === "A5" ? 620 : 800 } : undefined}>
      {look && <style>{`@page{size:${look.size} ${look.way.toLowerCase()};margin:${look.top}mm ${look.right}mm ${look.bottom}mm ${look.left}mm${look.page ? ';@bottom-right{content:"Page " counter(page);font-size:9px}' : ""}}`}</style>}
      {p.copy && <div className="copylabel">{p.copy}</div>}
      {p.ribbon && <span className={`rib ${p.ribbon.split(" ")[0]}`}>{p.ribbon}</span>}
      <div className="hd"><div>{p.logo ? <div className="lg" style={{ background: "none" }}><img src={p.logo} alt="" /></div> : p.mark && <div className="lg">{p.mark}</div>}<b style={{ fontSize: 14 }}>{p.org}</b>{p.orglines?.filter(Boolean).map((l: string) => <div key={l}>{l}</div>)}</div>
        <div className="r"><h2>{how === "note" ? "DELIVERY NOTE" : how === "slip" ? "PACKING SLIP" : p.title}</h2><div>{p.number}</div>{p.due && !bare && <div style={{ marginTop: 10 }}>{p.due[0]}<br /><b style={{ fontSize: 16 }}>{p.due[1]}</b></div>}</div></div>
      {(p.left?.length > 0 || p.right?.length > 0 || p.box) && <div className="duo"><dl>{p.left?.map(([t, v]: string[]) => [<dt key={t}>{t}</dt>, <dd key={`${t}|`}>{v}</dd>])}</dl>{p.box ? <div className="box"><span>{p.box[0]}<br /><b style={{ fontSize: 19 }}>{p.box[1]}</b></span></div> : <dl>{p.right?.map(([t, v]: string[]) => [<dt key={t}>{t}</dt>, <dd key={`${t}|`} style={{ overflowWrap: "anywhere" }}>{v}</dd>])}</dl>}</div>}
      {p.who?.length > 0 && <div className="duo" style={{ marginTop: 8 }}>{p.who.map((w: any) => <div key={w.t}><span className="grey">{w.t}</span><br /><b>{w.name}</b>{w.lines.map((l: string, n: number) => <div key={n} style={{ whiteSpace: "pre-line" }}>{l}</div>)}</div>)}</div>}
      {p.tabletitle && <p style={{ margin: "14px 0 0" }}><b>{p.tabletitle}</b></p>}
      {cols.length > 0 && <table><thead>{grouped ? <><tr>{heads.map((h, n) => h.g ? <th key={n} colSpan={h.n} className="c">{h.g}</th> : <th key={n} rowSpan={2} className={h.r ? "r" : ""}>{h.c}</th>)}</tr><tr>{cols.filter((c) => c.g).map((c, n) => <th key={n} className="r">{c.c}</th>)}</tr></> : <tr>{cols.map((c, n) => <th key={n} className={c.r ? "r" : ""}>{c.c}</th>)}</tr>}</thead>
        <tbody>{p.rows.map((r: any, n: number) => r.head != null ? <tr key={n}><td colSpan={cols.length}><b>{r.head}</b></td></tr> : <tr key={n}>{keep(r.v).map((c: Cell, i: number) => <td key={i} className={cols[i]?.r ? "r" : ""} style={r.sum ? { fontWeight: 600 } : undefined}>{i === 0 && r.go ? <a onClick={() => go(r.go)}>{typeof c === "object" ? c.t : c}</a> : <CellView c={c} />}</td>)}</tr>)}</tbody></table>}
      {p.hsn && !bare && <table><thead><tr>{p.hsn.cols.map((c: any, n: number) => <th key={n} className={n ? "r" : ""}>{c.c ?? c}</th>)}</tr></thead><tbody>{p.hsn.rows.map((r: any, n: number) => <tr key={n}>{(r.v ?? r).map((c: string, i: number) => <td key={i} className={i ? "r" : ""}>{c}</td>)}</tr>)}</tbody></table>}
      {!bare && (p.words || p.totals) && <div className="duo" style={{ marginTop: 10 }}><div>{p.words && <><span className="grey">Total In Words</span><br /><b>{p.words}</b></>}{p.notes?.map((t: string) => <p key={t} className="grey" style={{ whiteSpace: "pre-line" }}>{t}</p>)}{(p.qr || p.bank) && <div style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 8 }}>{p.qr && <Qr rows={p.qr.rows} />}<div>{p.bank?.map((l: string) => <div key={l}>{l}</div>)}</div></div>}</div>
        {p.totals && <table className="tot"><tbody>{p.totals.map(([t, v, k]: string[], n: number) => <tr key={n} className={k === "b" ? "g" : ""}><td>{t}</td><td className={`r ${k === "red" ? "red" : ""}`}>{v}</td></tr>)}</tbody></table>}</div>}
      {!p.totals && !p.words && p.notes?.map((t: string) => <p key={t} className="grey">{t}</p>)}
      {p.terms && !bare && <p><span className="grey">{word("Terms & Conditions")}</span><br /><span style={{ whiteSpace: "pre-line" }}>{p.terms}</span></p>}
      {p.sign && <div style={{ textAlign: "right", marginTop: p.signpic ? 16 : 46 }}>{p.signpic && <><img src={p.signpic} alt="" style={{ maxHeight: 54, maxWidth: 180 }} /><br /></>}<span style={{ borderTop: "1px solid var(--line2)", paddingTop: 5 }}>{p.sign}</span></div>}
      {p.stub && !bare && <div className="stub"><b>PAYMENT STUB</b><div className="duo"><div>{p.stub.to.map((l: string, n: number) => <div key={n}>{n ? l : <b>{l}</b>}</div>)}</div><dl>{p.stub.rows.map(([t, v]: string[]) => [<dt key={t}>{t}</dt>, <dd key={`${t}|`}>{v || "\u00a0"}</dd>])}</dl></div></div>}
      {p.papers?.map((x: any) => <Receipt key={x.key} p={x} />)}
      {p.foot && <p className="grey" style={{ textAlign: "center", marginBottom: 0 }}>{p.foot}</p>}
    </div>
  );
}
/** The receipt of an expense that the invoice charges on, printed below it. */
function Receipt({ p }: { p: { key: string; name: string; show: string } }) {
  const here = useHere(), [url, setUrl] = useState("");
  useEffect(() => { let u = ""; if (p.show === "image" && here.api) imageUrl(`/accounting/${here.client}/file/${p.key}`).then((x) => { u = x; setUrl(x); }, () => undefined); return () => { if (u) URL.revokeObjectURL(u); }; }, [p.key]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div style={{ marginTop: 14 }}><span className="grey">Receipt: {p.name}</span>{url && <img src={url} alt={p.name} style={{ display: "block", maxWidth: "100%", marginTop: 6 }} />}</div>;
}
export const Nothing = Empty;
