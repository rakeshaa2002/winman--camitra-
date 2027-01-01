// One computation sheet for an individual, HUF, firm or LLP, domestic company and foreign company. The page draws the lines the
// server sends and saves what is typed; it works nothing out. Boxes are saved one after another, in the order they were left.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import DocumentList from "../components/DocumentList";
import Form16Import, { Form16Items } from "../components/Form16Import";
import ItemMenu from "../components/ItemMenu";
import ComputationPaper, { printComputation } from "../components/ComputationPaper";
import { dmy, errorText, inr, parseTyped } from "../format";
import { itemsApi, type Box, type Change, type ItemPayload, type Line } from "../itemsApi";

type Row = Extract<Line, { t: "row" }>;
type Blank = Extract<Line, { t: "blank" }>;
const TAX_OPTIONS: [string, string][] = [["Normal", "Normal rate, 25% or 30%"], ["115BAA", "115BAA, 22%"], ["115BAB", "115BAB, 15%"], ["115BA", "115BA, 25%"], ["Section 11", "Charitable, section 11"]];
const PE: [string, string][] = [["normal", "Yes, normal accounts"], ["presumptive", "Yes, presumptive only"], ["no", "No"]];
const RESIDENT: Record<string, string> = { r: "Resident", rnor: "Resident, not ordinarily", nr: "Non-resident" };
const isAmount = (t: string) => t === "n" || t === "p";
const has = (b: Box) => (b.t === "n" ? Number(b.v || 0) !== 0 : !!b.v);
const boxId = (row: number, box: string) => `f-${row}-${box}`;
/** every place where something can be typed, from top to bottom */
const stops = () => [...document.querySelectorAll<HTMLElement>(".csheet [data-stop]:not(:disabled)")];
const focusOn = (e?: Element | null) => { const x = e as HTMLElement | null | undefined; x?.focus({ preventScroll: true }); x?.scrollIntoView({ block: "nearest" }); return !!x; };

export default function ItemSheet() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const key = ["items", id];
  const q = useQuery({ queryKey: key, queryFn: () => itemsApi.get(id), staleTime: 0 });
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState(0);
  const [all, setAll] = useState(true);
  const [shut, setShut] = useState<Set<string>>(new Set());
  const [wide, setWide] = useState<Set<number>>(new Set());
  const [menu, setMenu] = useState<{ s: string; q: string } | null>(null);
  const [docs, setDocs] = useState(false);
  const [form16, setForm16] = useState<File[] | null>(null);
  const [items, setItems] = useState<ItemPayload["form16"][number] | null>(null);
  const chooser = useRef<HTMLInputElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const line = useRef<Promise<unknown>>(Promise.resolve());
  const after = useRef<(() => void) | null>(null);
  const p = q.data;

  /** Changes are sent one at a time, so that a later answer never shows an earlier state. */
  const send = useCallback((changes: Change[]): Promise<ItemPayload | null> => {
    setWaiting((n) => n + 1);
    const done = line.current.then(async () => {
      try { const fresh = await itemsApi.change(id, changes); setError(""); qc.setQueryData(["items", id], fresh); return fresh; }
      catch (e) { setError(errorText(e)); return null; }
      finally { setWaiting((n) => n - 1); }
    });
    line.current = done;
    return done;
  }, [id, qc]);

  useEffect(() => { document.body.classList.add("csheet-page"); return () => { document.body.classList.remove("csheet-page"); qc.invalidateQueries({ queryKey: ["sheet"] }); }; }, [qc]);
  useEffect(() => {
    if (!waiting) return;
    const stay = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", stay);
    return () => window.removeEventListener("beforeunload", stay);
  }, [waiting]);
  useLayoutEffect(() => { const f = after.current; after.current = null; f?.(); });

  if (q.isLoading) return <div className="muted">Loading the computation…</div>;
  if (!p) return <div className="stack"><div className="alert err">{errorText(q.error)}</div><div><Link className="btn" to={`/computations/${id}`}>Open the earlier sheet</Link></div></div>;
  const locked = p.return.locked;
  const person = "ih".includes(p.return.who);

  const later = (f: () => void) => { after.current = f; };
  const toRow = (row: number, nth = 0) => { const own = [...document.querySelectorAll(`.csheet [data-row="${row}"]`)]; return focusOn(own[nth] ?? own[0]); };
  const openWide = (row: number, on: boolean) => setWide((w) => { const n = new Set(w); if (on) n.add(row); else n.delete(row); return n; });

  const pick = async (code: string) => {
    const s = menu?.s;
    setMenu(null);
    if (code === "via.ccd2") { // the deduction reads the employer's contribution, which is a box of Form 16 or a row of the salary
      const f16 = p.lines.find((l): l is Row => l.t === "row" && l.code === "sal.f16");
      if (f16) { later(() => focusOn(document.getElementById(boxId(f16.id, "nps")))); openWide(f16.id, true); return; }
      code = "sal.nps";
    }
    const fresh = await send([{ op: "add", code }]);
    if (fresh?.added) setTimeout(() => toRow(fresh.added!) || focusOn(document.getElementById(`p-${s}`)));
  };
  const remove = async (r: Row) => {
    openWide(r.id, false);
    await send([{ op: "remove", row: r.id }]);
    setTimeout(() => focusOn(document.getElementById(`p-${r.s}`)));
  };
  const setHead = (field: string, value: unknown) => send([{ op: "head", field, value }]);
  const retake = () => window.confirm("Take the figures over from the earlier sheet again? All rows typed in this sheet are replaced.") && send([{ op: "carry" }]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (e.key !== "Enter" || !(t instanceof HTMLInputElement || t instanceof HTMLSelectElement) || t.dataset.stop === undefined || t.dataset.blank) return;
    e.preventDefault();
    const list = stops();
    focusOn(list[list.indexOf(t) + 1]);
  };

  const hidden = (l: Line) => ("s" in l && l.t !== "head" && shut.has(l.s)) || (l.t === "blank" && (!all || locked)) || (l.t === "pick" && locked);
  let section = "";
  const body = p.lines.map((l, i) => {
    if (l.t === "head") section = l.s;
    else if (!("s" in l) && l.t !== "auto" && l.t !== "note") section = "";
    if (hidden(l) || (section && shut.has(section) && (l.t === "auto" || l.t === "note"))) return null;
    if (l.t === "head") return (
      <Cells key={`h-${l.s}`} c={`s${l.empty ? " none" : ""}`} o={l.o}>
        <button className="fold" aria-expanded={!shut.has(l.s)} onClick={() => { setMenu(null); setShut((x) => { const n = new Set(x); if (!n.delete(l.s)) n.add(l.s); return n; }); }}><i>{shut.has(l.s) ? "▸" : "▾"}</i> {l.label}</button>
        {l.s === "sal" && !locked && <button className="imp" onClick={() => chooser.current?.click()}>Import Form 16</button>}
      </Cells>);
    if (l.t === "row") return <RowLines key={`r-${l.id}`} r={l} locked={locked} wide={wide.has(l.id)} onWide={() => openWide(l.id, !wide.has(l.id))} onDocs={() => setDocs(true)}
                                        onSave={(box, value) => send([{ op: "set", row: l.id, box, value }])} onRemove={() => remove(l)} />;
    if (l.t === "blank") return <BlankLine key={`b-${l.code}`} l={l} onAdd={(boxes) => send([{ op: "add", code: l.code, boxes }])} toRow={toRow} />;
    if (l.t === "pick") return (
      <div className="r p" key={`p-${l.s}`}>
        <span><button id={`p-${l.s}`} data-stop="" aria-haspopup="listbox" aria-expanded={menu?.s === l.s} onClick={() => setMenu(menu?.s === l.s ? null : { s: l.s, q: "" })}
          onKeyDown={(e) => { if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); setMenu({ s: l.s, q: e.key }); } }}>Select from the list… (Enter or type)</button></span>
        <span className="a" /><span /><span /><span />
      </div>);
    const says = <>{l.errors?.map((x) => <em className="e" key={x}>{x}</em>)}{l.notes?.map((x) => <em key={x}>{x}</em>)}</>;
    if (l.t === "note") return <Cells key={i}><em>{l.label}</em></Cells>;
    return <Cells key={i} c={{ auto: "", total: "t", sub: "s", big: "big" }[l.t]} s={l.v} o={l.o}>{l.label}{says}</Cells>;
  });

  const open = p.documents.filter((d) => !d.answer);
  const forms = open.filter((d) => d.form && !d.maybe), check = open.filter((d) => d.maybe);
  const h = p.head;
  return (
    <div className="csheet">
      <div className="top">
        <b>Computation, A.Y. {p.return.ay}</b><span>{waiting ? "Saving…" : "All changes saved"}</span>
        <label>Show <select aria-label="Rows to show" value={all ? "all" : ""} onChange={(e) => { setMenu(null); setAll(!!e.target.value); }}><option value="all">Usual rows</option><option value="">Only filled rows</option></select></label>
        <button className="btn" onClick={() => printComputation(p)}>Print or save PDF</button>
        <Link className="btn" to={`/computations/${id}`}>Earlier sheet</Link>
      </div>
      <div className="info">
        <Said l="Name"><Link to={`/clients/${p.client.id}`}>{p.client.name}</Link></Said><Said l="PAN">{p.client.pan}</Said><Said l="Status">{p.return.status}</Said>
        <Said l={p.return.who === "i" ? "Date of birth" : "Date of formation"}>{dmy(p.client.born)}</Said>
        {person && <Said l="Residential status">{RESIDENT[p.client.residence]}</Said>}
        {person && <Ask l="Tax regime" v={h.regime} o={[["new", "New regime"], ["old", "Old regime"]]} off={locked} on={(v) => setHead("regime", v)} />}
        {h.employer !== undefined && <Ask l="Employer" v={h.employer} o={[["other", "Private or other"], ["govt", "Government"]]} off={locked} on={(v) => setHead("employer", v)} />}
        {h.opt !== undefined && <Ask l="Tax option" v={h.opt} o={TAX_OPTIONS} off={locked} on={(v) => setHead("opt", v)} />}
        {h.turn !== undefined && <Ask l="Turnover of FY 2023-24" v={h.turn} t="n" off={locked} on={(v) => setHead("turn", v)} />}
        {h.country !== undefined && <Ask l="Country" v={h.country} t="t" off={locked} on={(v) => setHead("country", v)} />}
        {h.pe !== undefined && <Ask l="Office in India (PE)" v={h.pe} o={PE} off={locked} on={(v) => setHead("pe", v)} />}
        <Ask l="Due date" v={h.due} t="d" off={locked} on={(v) => setHead("due", v)} />
        <Ask l="Filing date" v={h.filed} t="d" off={locked} on={(v) => setHead("filed", v)} />
      </div>
      <div className="above">
        {error && <div className="alert err" role="alert">{error} The last change was not saved.</div>}
        {locked && <div className="alert info">This return is {p.return.state}, so it can only be read.</div>}
        {p.tds26as.length > 0 && <div className="alert warn carried"><span>Form 26AS differs from the taxes paid here: {p.tds26as.map((x) => `${x.name || x.tan} ${inr(x.amount)}${x.sheet === null ? ", not in the sheet" : `, sheet ${inr(x.sheet)}`}`).join("; ")}.
          {p.tds_without_tan && " Some tax in the sheet has no TAN. It may be the same tax: enter its TAN first, or it is counted twice."}</span>{!locked && <button onClick={() => send([{ op: "tds" }])}>Fill from 26AS</button>}</div>}
        {p.carried && <Carried c={p.carried} ti={p.figures.ti} tax={p.figures.tax} onAgain={locked ? undefined : retake} />}
        {p.accounts && <details className="alert info books"><summary>Final accounts came from Accounting on {p.accounts.on}, sent by {p.accounts.by}: {p.accounts.rows.length} lines for Part A-BS and Part A-P&amp;L. A draft, to be checked.</summary>
          {p.accounts.note && <p>{p.accounts.note}.</p>}
          <table><tbody>{p.accounts.rows.map(([side, t, v], i, all) => <tr key={t + side}><td>{i && all[i - 1][0] === side ? "" : <b>{side}</b>}</td><td>{t}</td><td style={{ textAlign: "right" }}>{inr(v)}</td></tr>)}</tbody></table></details>}
      </div>
      <div className="cols">
        <div className="wrap" ref={wrap} onKeyDown={onKeyDown}>
          <div className="scroll">
            <Cells c="h" i="Inner Column" s="Sub-total" o="Outer Column" action="Action">Particulars</Cells>
            {body}
          </div>
          {menu && p.menus[menu.s] && <ItemMenu key={menu.s} items={p.menus[menu.s]} first={menu.q} under={`p-${menu.s}`} wrap={wrap} rowsOpen={all} onPick={pick}
            onClose={(back) => { const s = menu.s; setMenu(null); if (back) setTimeout(() => focusOn(document.getElementById(`p-${s}`))); }} />}
        </div>
        <aside aria-label="Result and checks">
          <h2>Result</h2>
          <dl><dt>Return form</dt><dd>{p.result.itr}</dd><dt>Total income</dt><dd>{p.result.ti}</dd><dt>Total tax</dt><dd>{p.result.tax}</dd><dt>Interest and fee</dt><dd>{p.result.interest}</dd>
            <dt className="out">{p.result.out}</dt><dd className="out">{p.result.amount}</dd></dl>
          {p.payroll && person && <dl className="payroll"><dt>Payroll used</dt><dd>{p.payroll === "old" ? "Old" : "New"} regime</dd></dl>}
          {p.compare.list.length > 0 && <><h2>{p.compare.title}</h2><dl>{p.compare.list.map((c) => <Pair key={c.label} l={c.label + (c.now ? " (used)" : "")}>{c.closed ? <small>not open, late</small> : c.tax}</Pair>)}</dl></>}
          <div>
            <h2>Documents: {p.documents.length - open.length} of {p.documents.length} done</h2>
            <ul>{forms.map((d) => <li className="e" key={d.id}>File {d.text}, {d.by}</li>)}{check.length > 0 && <li>{check.length} to check if needed</li>}
              <li>{open.length ? `${open.length - forms.length - check.length} to collect from the client` : "All documents are complete."}</li></ul>
            <button className="wide" onClick={() => setDocs(true)}>Open document list</button>
            <h2>To correct: {p.errors.length}</h2>
            <ul>{p.errors.map((e, i) => <li className="e" key={i}>{e.id === null ? e.text : <button className="go" onClick={() => toRow(e.id!)}>{e.row}: {e.text}</button>}</li>)}{!p.errors.length && <li>Nothing.</li>}</ul>
            {p.notes.length > 0 && <><h2>Notes</h2><ul>{p.notes.map((n) => <li key={n}>{n}</li>)}</ul></>}
            {p.form16.length > 0 && <><h2>Form 16</h2>{p.form16.map((f, i) => <button className="wide" key={i} onClick={() => setItems(f)}>See all items: {f.employer}</button>)}</>}
            <button className="wide" onClick={() => printComputation(p)}>Print or save PDF</button>
            <p><small>Approval and the return file are still made from the <Link to={`/computations/${id}`}>earlier sheet</Link>.</small></p>
          </div>
        </aside>
      </div>
      <ComputationPaper p={p} />
      <input ref={chooser} type="file" accept="application/pdf,.pdf" multiple hidden aria-label="Form 16 PDF" onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ""; if (f.length) setForm16(f); }} />
      {form16 && <Form16Import p={p} files={form16} onSheet={(x) => { setError(""); qc.setQueryData(key, x); }} onClose={() => setForm16(null)} />}
      {items && <Form16Items form={items} onClose={() => setItems(null)} />}
      {docs && <DocumentList p={p} send={send} onSheet={(x) => qc.setQueryData(key, x)} onClose={() => setDocs(false)} />}
    </div>
  );
}

function Cells({ children, c = "", i, s, o, action, v, vc = "", acts }: {
  children: React.ReactNode; c?: string; i?: string; s?: string; o?: string; action?: string; v?: React.ReactNode; vc?: string; acts?: React.ReactNode;
}) {
  return <div className={`r ${c}`}><span>{children}</span><span className="a">{action ?? acts}</span>{v ? <span className={`v ${vc}`}>{v}</span> : <span>{i}</span>}<span>{s}</span><span>{o}</span></div>;
}

function RowLines({ r, locked, wide, onWide, onSave, onRemove, onDocs }: {
  r: Row; locked: boolean; wide: boolean; onWide: () => void; onSave: (box: string, value: unknown) => Promise<unknown>; onRemove: () => void; onDocs: () => void;
}) {
  const shown = r.boxes.filter((b) => !b.x || wide || has(b)), more = r.boxes.some((b) => b.x);
  const inline = shown.length === 1 && shown[0] === r.boxes[0] && shown[0].t === "n" && !wide && /^(Amount|Gain|Receipts)$/.test(shown[0].l);
  const field = (b: Box) => <Field key={b.k} b={b} id={boxId(r.id, b.k)} row={r.id} label={`${r.label}: ${b.l}`} off={locked} onSave={(v) => onSave(b.k, v)} />;
  const name = <>{r.label}{r.errors.map((e) => <em className="e" key={e}>{e}</em>)}{r.notes.map((e) => <em key={e}>{e}</em>)}
    {r.need && <button className={`dn${r.need.open ? (r.need.form ? " f" : "") : " ok"}`} onClick={onDocs}>{r.need.open ? `Need: ${r.need.text}` : "Documents complete"}</button>}</>;
  const acts = <>{more && <button aria-expanded={wide} aria-label={`More boxes: ${r.label}`} onClick={onWide}>…</button>}{!locked && <button className="x" aria-label={`Remove ${r.label}`} onClick={onRemove}>×</button>}</>;
  if (inline) return <Cells acts={acts} v={field(shown[0])} s={r.v}>{name}</Cells>;
  return <><Cells acts={acts} s={r.v}>{name}</Cells>{shown.map((b) => <Cells key={b.k} c="k" v={field(b)} vc={b.t === "c" ? "c" : ""}>{b.l}</Cells>)}</>;
}

/** What is typed stays in the box until the server has answered; then the box shows what was saved. */
function Field({ b, id, row, label, off, onSave }: { b: Box; id: string; row: number; label: string; off: boolean; onSave: (v: unknown) => Promise<unknown> }) {
  const [text, setText] = useState<string | null>(null);
  const typed = useRef<string | null>(null);
  const kept = String(b.v ?? "");
  const common = { id, "data-stop": "", "data-row": row, "aria-label": label, disabled: off };
  if (b.t === "c") return <input type="checkbox" {...common} checked={!!b.v} onChange={(e) => onSave(e.target.checked)} />;
  if (b.t === "o") return <select {...common} value={kept} onChange={(e) => onSave(e.target.value)}><option value="">Choose</option>{b.o!.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>;
  const amount = isAmount(b.t);
  const save = async () => {
    const now = typed.current;
    if (now === null) return;
    if ((amount ? parseTyped(now) ?? "" : now.trim()) === kept) { typed.current = null; setText(null); return; }
    await onSave(now);
    if (typed.current === now) { typed.current = null; setText(null); }
  };
  return <><input {...common} type={b.t === "d" ? "date" : "text"} className={amount ? "n" : ""} inputMode={amount ? "decimal" : undefined} autoComplete="off"
    value={text ?? (b.t === "n" ? inr(kept) : kept)} onChange={(e) => { typed.current = e.target.value; setText(e.target.value); }} onBlur={save}
    onFocus={(e) => amount && e.target.select()} onKeyDown={(e) => { if (e.key === "Escape") { typed.current = null; setText(null); } }} /></>;
}

/** A usual row without a figure. Typing an amount makes it a row. */
function BlankLine({ l, onAdd, toRow }: { l: Blank; onAdd: (boxes?: Record<string, unknown>) => Promise<ItemPayload | null>; toRow: (row: number, nth?: number) => boolean }) {
  const sent = useRef(false);
  const add = async (text: string, on: boolean) => {
    if (sent.current || !text.trim()) return;
    sent.current = true;
    const fresh = await onAdd({ [l.box!]: text });
    sent.current = false;
    if (fresh?.added && on) setTimeout(() => toRow(fresh.added!, 1));
  };
  const enter = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") e.currentTarget.value = "";
    if (e.key !== "Enter") return;
    e.preventDefault();
    const list = stops(), next = list[list.indexOf(e.currentTarget) + 1];
    if (l.more && e.currentTarget.value.trim()) { add(e.currentTarget.value, true); return; }
    focusOn(next); // leaving the box saves it
  };
  const plain = async () => { const fresh = await onAdd(); if (fresh?.added) setTimeout(() => toRow(fresh.added!)); };
  return <Cells c="b" vc="v" v={l.box ? <input id={`g-${l.code}`} data-stop="" data-blank="1" className="n" inputMode="decimal" autoComplete="off" aria-label={l.label} onKeyDown={enter} onBlur={(e) => add(e.target.value, false)} />
    : <button data-stop="" onClick={plain}>Add</button>}>{l.label}{l.hint && <em className="g">{l.hint}</em>}</Cells>;
}

const Pair = ({ l, children }: { l: string; children: React.ReactNode }) => <><dt>{l}</dt><dd>{children}</dd></>;
const Said = ({ l, children }: { l: string; children: React.ReactNode }) => <div className="said"><span>{l}</span><b>{children}</b></div>;

function Ask({ l, v, o, t = "o", off, on }: { l: string; v: string; o?: [string, string][]; t?: "o" | "d" | "n" | "t"; off: boolean; on: (v: string) => Promise<unknown> }) {
  const [text, setText] = useState<string | null>(null);
  const save = async () => { if (text !== null && text !== v) await on(text); setText(null); };
  return <label>{l}{o ? <select value={v} disabled={off} onChange={(e) => on(e.target.value)}>{o.map(([k, x]) => <option key={k} value={k}>{x}</option>)}</select>
    : <input type={t === "d" ? "date" : "text"} inputMode={t === "n" ? "decimal" : undefined} autoComplete="off" disabled={off} value={text ?? (t === "n" ? inr(v) : v)}
        onChange={(e) => setText(e.target.value)} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setText(null); }} />}</label>;
}

function Carried({ c, ti, tax, onAgain }: { c: NonNullable<ItemPayload["carried"]>; ti: number; tax: number; onAgain?: () => void }) {
  const [shown, setShown] = useState(false);
  const other = c.ti !== undefined && (Math.abs(Number(c.ti) - ti) > 10 || Math.abs(Number(c.tax) - tax) > 10);
  return (
    <div className={`alert ${c.changed || c.left.length ? "warn" : "info"} carried`}>
      <span>{c.rows} rows were taken over from the earlier sheet on {dmy(c.on)}.{c.changed && " The earlier sheet was changed after that."}{c.left.length > 0 && ` ${c.left.length} could not be taken over in full.`}
        {other && ` The earlier sheet had total income ${inr(String(c.ti))} and tax ${inr(String(c.tax))}.`}</span>
      {c.left.length > 0 && <button onClick={() => setShown(!shown)} aria-expanded={shown}>{shown ? "Hide the list" : "Show the list"}</button>}
      {onAgain && <button onClick={onAgain}>Take over again</button>}
      {shown && <ul>{c.left.map((x, i) => <li key={i}><b>{x.label}</b>{Number(x.amount) ? `: ${inr(String(x.amount))}` : ""}. {x.why}</li>)}</ul>}
    </div>
  );
}
