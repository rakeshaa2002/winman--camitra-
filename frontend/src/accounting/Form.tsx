// Every form of the module. The state belongs to the server's rules: the browser sends what was typed and draws what comes back.
// What is typed while an answer is on its way is put on top of that answer, so no key and no click is lost.
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { http, imageUrl } from "../api";
import { token, useHere, type Ask, type FormData0, type FormDrawn, type FormField, type FormState, type FormTable, type GridCol, type Here, type LineCell, type PaperBeside, type Saved } from "./api";
import { choose, perform, plainOpts, printPapers, question, sendFiles, source, WinForm } from "./run";
import { Busy, closeWin, DateIn, dmy, Empty, Ic, openWin, Pick, sure, TextIn, toast, why } from "./ui";

interface Edit { what: string; fn?: (s: FormState) => void }
export interface FormApi { s: FormState; form: FormDrawn; edit: (what: string, fn?: (s: FormState) => void) => void; tool: (name: string, v?: unknown) => Promise<void>; here: Here; make: (kind: string, typed: string, take: (v: string, text: string) => void) => void }

export default function Form({ page, query, onDone, onClose, inWindow }: { page: string; query: Record<string, string>; onDone?: (x: Saved) => void; onClose: () => void; inWindow?: boolean }) {
  const here = useHere(), { api } = here;
  const [d, setD] = useState<FormData0 | null>(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [saving, setSaving] = useState(false), [kept, setKept] = useState("");
  const now = useRef<FormData0 | null>(null), wait = useRef<Edit[]>([]), run = useRef<Promise<void> | null>(null), dirty = useRef(false), stored = useRef(""), alive = useRef(true), box = useRef<HTMLFormElement>(null);
  const at = `${page}:${query.key ?? "new"}`, q = JSON.stringify(query);
  const show = (x: FormData0) => { now.current = x; if (alive.current) setD(x); };
  const open = useCallback(async (o: Record<string, string>) => {
    setErr("");
    try { const x = await api.get<FormData0 & { kept?: string }>(`form/${page}`, o); show(x); setKept(x.kept ?? ""); dirty.current = !!o.draft; } catch (e) { setErr(why(e)); }
  }, [page, here.client]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { alive.current = true; now.current = null; setD(null); open(JSON.parse(q)); return () => { alive.current = false; }; }, [open, q]);

  /** One request at a time; it takes along everything typed until then. */
  const flush = useCallback(async () => {
    while (run.current) await run.current;
    while (wait.current.length && now.current) {
      const batch = wait.current;
      wait.current = [];
      run.current = (async () => {
        setBusy(true);
        try {
          const x = await api.post<FormData0 & { ask?: Ask }>(`form/${page}/try`, { s: now.current!.s, what: batch.map((b) => b.what) });
          if (!x.ask) { wait.current.forEach((b) => b.fn?.(x.s)); show(x); }
        } catch (e) { toast(why(e), true); }
        setBusy(false); run.current = null;
      })();
      await run.current;
    }
  }, [page, here.client]); // eslint-disable-line react-hooks/exhaustive-deps
  const edit = useCallback((what: string, fn?: (s: FormState) => void) => {
    if (!now.current) return;
    fn?.(now.current.s);
    dirty.current = true;
    wait.current.push({ what, fn });
    void flush();
  }, [flush]);
  const tools = useRef<Promise<void>>(Promise.resolve());
  const tool = (name: string, v?: unknown): Promise<void> => (tools.current = tools.current.then(() => runTool(name, v)));
  const runTool = async (name: string, v?: unknown) => {
    await flush();
    while (run.current) await run.current;
    let free = () => {};
    run.current = new Promise<void>((r) => { free = () => { run.current = null; r(); }; }); // what is typed or saved meanwhile waits for the answer
    setBusy(true);
    try {
      const x = await api.post<FormData0 & { win?: never; ask?: Ask; toast?: string }>(`form/${page}/tool`, { s: now.current!.s, do: name, v });
      const w = x.win as unknown as Parameters<typeof WinForm>[0]["spec"] | undefined;
      if (w) { const id = openWin(w.title, <WinForm spec={w} send={(val) => { closeWin(id); void tool(name, val); }} cancel={() => closeWin(id)} />, { w: w.wide ?? 620 }); } else if (x.s) { dirty.current = true; wait.current.forEach((b) => b.fn?.(x.s)); show(x); }
      if (x.toast) toast(x.toast);
    } catch (e) { toast(why(e), true); }
    setBusy(false); free();
  };

  // a draft is kept every 30 seconds, and when the page is left
  const keep = useCallback(() => {
    if (!dirty.current || !now.current) return;
    const x = JSON.stringify(now.current.s);
    if (x === stored.current) return;
    stored.current = x;
    http.post(`${api.at}/seat`, { draft: now.current.s, at }).catch(() => { stored.current = ""; });
  }, [at, here.client]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const t = setInterval(keep, 30_000), leave = (e: BeforeUnloadEvent) => { if (dirty.current) { keep(); e.preventDefault(); } };
    window.addEventListener("beforeunload", leave);
    return () => { clearInterval(t); window.removeEventListener("beforeunload", leave); keep(); };
  }, [keep]);
  const drop = () => { dirty.current = false; http.post(`${api.at}/seat`, { draft: null, at }).catch(() => undefined); };
  const close = () => (dirty.current ? sure("Leave the form?", "What you typed is not saved.", "Leave", () => { drop(); onClose(); }) : onClose());

  const save = async (what: string, ok: string[] = [], reason = "", tk = token()) => {
    (document.activeElement as HTMLElement | null)?.blur();
    await new Promise((r) => setTimeout(r));
    await tools.current;
    await flush();
    if (saving) return;
    setSaving(true);
    let x: Saved;
    try { x = await api.post<Saved>(`form/${page}/save`, { s: now.current!.s, do: what, ok, why: reason, token: tk }); } catch (e) {
      setSaving(false); toast(why(e), true);
      const f = String((e as { body?: { field?: string } }).body?.field ?? "");
      if (f) box.current?.querySelector<HTMLElement>(`[data-f="${CSS.escape(f)}"] .in`)?.focus();
      return;
    }
    setSaving(false);
    if (x.ask) { question(here, x.ask, (code) => void save(what, [...ok, code], reason, tk), (r) => void save(what, ok, r, tk)); return; }
    dirty.current = false; stored.current = "";
    toast(x.say);
    here.fresh();
    if (onDone) { onDone(x); return; }
    const to = x.key ? `${x.page}/${x.key}` : x.page;
    if (x.again) { if (q === "{}") open({}); else here.go(`${page}/new`, true); return; }
    if (x.recur) { here.go(`recinvoices/new?from=${x.key}`, true); return; }
    here.go(to, true);
    if (x.mail) void perform(here, (v, o, t) => api.act(x.page, x.key, { do: "Mail", v, ok: o, token: t }));
    if (x.print === "cheque") void perform(here, (v, o, t) => api.act(x.page, x.key, { do: "Print Cheque", v, ok: o, token: t }));
    else if (x.print) void printPapers(here, [[x.page, x.key]]);
  };
  const main = d?.form.buttons.find((b) => b.main && !b.off)?.do ?? d?.form.buttons.find((b) => !b.off)?.do;
  const key = (e: KeyboardEvent) => {
    if (e.defaultPrevented) return;
    if ((e.altKey && e.key.toLowerCase() === "s") || (e.ctrlKey && e.key === "Enter")) { e.preventDefault(); if (main) void save(main); }
    else if (e.key === "F2") { e.preventDefault(); box.current?.querySelector<HTMLElement>("[data-date]")?.focus(); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "Enter" && /^INPUT$/.test((e.target as HTMLElement).tagName) && (e.target as HTMLInputElement).type !== "checkbox") { e.preventDefault(); next(box.current!, e.target as HTMLElement, e.shiftKey ? -1 : 1); }
  };
  const keys = useRef(key);
  keys.current = key;
  useEffect(() => {
    if (inWindow) return;
    // also when nothing of the form has the cursor
    const f = (e: globalThis.KeyboardEvent) => { if (!box.current?.contains(e.target as Node) && !document.querySelector(".ac .win,.ac .dd,.ac .pop")) keys.current(e as unknown as KeyboardEvent); };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [inWindow]);
  const ready = !!d;
  useEffect(() => { if (ready) setTimeout(() => { const el = [...(box.current?.querySelectorAll<HTMLElement>(".sec .in:not([readonly])") ?? [])].find((x) => x.offsetParent); el?.focus({ preventScroll: true }); }, 30); }, [ready, q]);
  // a page that is left through the menu asks first
  useEffect(() => { if (inWindow) return; const g = (to: () => void) => { if (!dirty.current) return false; sure("Leave the form?", "What you typed is not saved.", "Leave", () => { drop(); to(); }); return true; }; guard.ask = g; return () => { if (guard.ask === g) guard.ask = null; }; }); // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <Empty t="This form cannot be opened" p={err}><button type="button" className="btn" onClick={onClose}>Back</button></Empty>;
  if (!d) return <Busy on />;
  const { form: f, s } = d, x: FormApi = { s, form: f, edit, tool, here, make: (kind, typed, take) => makeNew(here, kind, typed, take) };
  const tabbed = f.subtabs.length > 0;
  const form = (
    <form className="form" ref={box} onSubmit={(e) => e.preventDefault()} onKeyDown={key} autoComplete="off">
      {!inWindow && <div className="ph"><h1>{f.title}</h1><div className="grow" /><button type="button" className="ib" aria-label="Close" title="Close (Esc)" onClick={close}><Ic n="x" /></button></div>}
      {f.tabs.length > 0 && <div className="tabs">{f.tabs.map((t, i) => <button type="button" key={t} disabled={!!s.key && i !== s.tab} className={i === s.tab ? "on" : ""} onClick={() => edit("tab", (z) => { z.tab = i; })}>{t}</button>)}</div>}
      {kept && <div className="next"><Ic n="hist" /><span style={{ flex: 1 }}>You have a form here that was not saved, from {kept}.</span><button type="button" className="btn sm main" onClick={() => open({ ...query, draft: "1" })}>Open it</button><button type="button" className="btn sm" onClick={() => { setKept(""); http.post(`${api.at}/seat`, { draft: null, at }).catch(() => undefined); }}>Throw it away</button></div>}
      {f.hint && <div className="warn">{f.hint}</div>}
      <Section z={x} title={tabbed ? "" : f.sections[0]?.title} fields={f.sections[0]?.fields ?? []} />
      {tabbed ? <><div className="tabs">{f.subtabs.map((t, i) => <button type="button" key={t} className={i === (f.sub || 0) ? "on" : ""} onClick={() => edit("sub", (z) => { z.sub = i; })}>{t}</button>)}</div><Section key={f.sub} z={x} title="" fields={f.sections[(f.sub || 0) + 1]?.fields ?? []} /></> : f.sections.slice(1).map((y) => <Section key={y.title} z={x} title={y.title} fields={y.fields} />)}
      {f.table && <Table z={x} t={f.table} />}
      {f.note && f.table && <div className="sec tint" style={{ paddingTop: 0 }}><small>{f.note}</small></div>}
      {f.totals && <Totals z={x} />}
      {f.below.length > 0 && <Section z={x} title="" fields={f.below} />}
      <div className="foot">
        {f.buttons.filter((b) => b.do !== "Cancel").map((b) => <button type="button" key={b.do} className={`btn ${b.main ? "main" : ""}`} disabled={b.off || saving} onClick={() => save(b.do)}>{b.text}</button>)}
        <button type="button" className="btn" onClick={close}>Cancel</button><span className="grow" /><span className="grey" aria-live="polite">{saving ? "Saving" : busy ? "" : f.said}</span>
      </div>
    </form>
  );
  return f.paper ? <div className="beside">{form}<Beside p={f.paper} here={here} /></div> : form;
}

/** The paper beside the form, so that a person can compare. */
function Beside({ p, here }: { p: PaperBeside; here: Here }) {
  const [url, setUrl] = useState(""), [err, setErr] = useState("");
  useEffect(() => {
    if (!p.file || !p.show) return;
    let on = true, made = "";
    imageUrl(`/accounting/${here.client}/file/${p.key}`).then((u) => { made = u; if (on) setUrl(u); else URL.revokeObjectURL(u); }, (e) => on && setErr(why(e)));
    return () => { on = false; if (made) URL.revokeObjectURL(made); };
  }, [p.key, p.file, p.show, here.client]);
  return <aside aria-label="The paper"><h2>{p.name}</h2>{p.rows.length > 0 && <dl className="facts">{p.rows.map(([k, v]) => [<dt key={k}>{k}</dt>, <dd key={`${k}|`}>{v}</dd>])}</dl>}{p.unsure && <p><span className="chip a">Check: {p.unsure}</span></p>}
    {url ? (p.show === "pdf" ? <iframe title={p.name} src={url} /> : <img alt={p.name} src={url} />) : <p className="grey">{err || (p.file ? (p.show ? "Loading" : "This kind of file cannot be shown here.") : "The file itself is not stored in this demo.")}</p>}</aside>;
}

/** Asked before the page changes: true when the person has to answer first. */
export const guard: { ask: ((go: () => void) => boolean) | null } = { ask: null };

const next = (box: HTMLElement, from: HTMLElement, by: number) => {
  const all = [...box.querySelectorAll<HTMLElement>(".in:not([readonly]),input[type=checkbox],input[type=radio]:checked,.foot .btn.main")].filter((e) => e.offsetParent && !(e as HTMLButtonElement).disabled);
  all[all.indexOf(from) + by]?.focus();
};

/** "+ New ..." inside a dropdown: the whole form in a window, or only a name where a name is all. */
export function makeNew(here: Here, kind: string, typed: string, take: (v: string, text: string) => void) {
  if (["terms", "tags", "godowns", "tasks"].includes(kind)) {
    const title = { terms: "New Payment Terms", tags: "New Cost Centre", godowns: "New Warehouse", tasks: "New Task" }[kind]!;
    const id = openWin(title, <WinForm spec={{ do: "", title, yes: "Save", fields: [{ key: "name", l: "Name", k: "text", v: typed, must: true, help: kind === "terms" ? "The number of days stands in the name, such as Net 20." : undefined }] }} cancel={() => closeWin(id)}
      send={async (v) => { try { const r = await here.api.post<{ value: string; text: string }>(`pick/${kind}`, v); closeWin(id); take(r.value, r.text); } catch (e) { toast(why(e), true); } }} />, { w: 440 });
    return;
  }
  const label: Record<string, string> = { customers: "Display Name", vendors: "Display Name", items: "Name", coa: "Account Name", projects: "Project Name", pricelists: "Name" };
  const query: Record<string, string> = typed && label[kind] ? { name: typed } : {};
  const title = { customers: "New Customer", vendors: "New Vendor", items: "New Item", coa: "New Account", projects: "New Project", pricelists: "New Price List", assettypes: "New Asset Type" }[kind] ?? "New";
  const id = openWin(title, kind === "assettypes" ? <AssetType done={(v) => { closeWin(id); take(v, v); }} cancel={() => closeWin(id)} /> : <Form page={kind} query={query} inWindow onClose={() => closeWin(id)} onDone={(x) => { closeWin(id); if (x.key) take(x.key, x.text ?? ""); }} />, { big: kind !== "assettypes" });
}
function AssetType({ done, cancel }: { done: (v: string) => void; cancel: () => void }) {
  const here = useHere(), [spec, setSpec] = useState<Parameters<typeof WinForm>[0]["spec"] | null>(null);
  useEffect(() => { here.api.post<{ win: never }>("tool", { page: "assets", do: "New Asset Type" }).then((r) => setSpec(r.win), (e) => toast(why(e), true)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return spec ? <WinForm spec={spec} cancel={cancel} send={async (v) => { try { const r = await here.api.post<{ text: string }>("tool", { page: "assets", do: "New Asset Type", v }); here.fresh(); done(r.text); } catch (e) { toast(why(e), true); } }} /> : <Busy on />;
}

// ------------------------------------------------ fields
function Section({ z, title, fields }: { z: FormApi; title?: string; fields: FormField[] }) {
  if (!fields.length) return null;
  return <div className="sec">{title && <h2>{title}</h2>}<div className="fg">{fields.map((f) => <div key={f.l} data-f={f.l} className={`f ${f.must ? "must" : ""} ${f.k === "grid" ? "wide" : ""}`}><label>{f.name}{f.must ? "*" : ""}</label><div><Control z={z} f={f} />{f.help && <small>{f.help}</small>}{f.link && <small><a role="button" tabIndex={0} onClick={() => z.tool(f.link!.do)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); z.tool(f.link!.do); } }}>{f.link.text}</a></small>}</div></div>)}</div></div>;
}

const partyOf = (s: FormState) => String(s.v["Customer Name"] || s.v["Vendor Name"] || s.v.Vendor || "");
const extras = (z: FormApi, kind: string, of: string): Record<string, string> => ({ page: z.s.page, key: z.s.key, date: String(z.s.v[z.form.date] ?? ""), party: partyOf(z.s), ...(kind === "account" && of === "same" ? { type: String(z.s.v["Account Type"] ?? "") } : {}), ...(z.s.v["Project Name"] ? { project: String(z.s.v["Project Name"]) } : {}) });

function Control({ z, f }: { z: FormApi; f: FormField }) {
  const v = f.v == null ? "" : String(f.v), today = z.here.frame.today;
  const set = (x: unknown, text?: string) => z.edit(`v:${f.l}`, (s) => { s.v[f.l] = x; if (text !== undefined) f.text = text; f.v = x; });
  switch (f.k) {
    case "party": case "account": case "list": case "tax": case "user": case "tags": case "choice": case "item":
      return <Pick label={f.name} text={f.text ?? v} v={v} load={source(z.here, f.k, f.a, extras(z, f.k, f.a))} make={z.make} take={(x, o) => set(x, o[1])} />;
    case "date": return <DateIn label={f.name} v={v} today={today} take={set} />;
    case "tick": return <label className="tick"><input type="checkbox" checked={!!f.v && f.v !== "false"} onChange={(e) => set(e.target.checked)} />Yes</label>;
    case "ticks": { const on = new Set(Array.isArray(f.v) ? (f.v as string[]) : v ? v.split(", ") : []); return <div className="seg">{f.opts?.map((o) => <label key={o}><input type="checkbox" checked={on.has(o)} onChange={(e) => { e.target.checked ? on.add(o) : on.delete(o); set([...on]); }} />{o}</label>)}</div>; }
    case "seg": return <div className="seg">{f.opts?.map((o) => <label key={o}><input type="radio" name={`${z.s.page}|${f.l}`} checked={o === v} onChange={() => set(o)} />{o}</label>)}</div>;
    case "show": return <div className="show">{f.text || v || "-"}</div>;
    case "area": case "addr": return <TextIn area label={f.name} v={v} take={set} />;
    case "num": case "money": return <><TextIn num label={f.name} v={v} take={set} soon={set} />{f.full && <small><a role="button" tabIndex={0} onClick={() => set(f.full!.v)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); set(f.full!.v); } }}>{f.full.text}</a></small>}</>;
    case "file": return <Files z={z} f={f} />;
    case "name": return <span className="fl name"><Pick label="Salutation" text={v} v={v} ph="Salutation" load={source(z.here, "list", "salutation")} take={(x) => set(x, x)} />{f.parts?.map((p) => <TextIn key={p.l} label={p.ph} ph={p.ph} v={p.v} take={(x) => z.edit(`v:${p.l}`, (s) => { s.v[p.l] = x; })} />)}</span>;
    case "cheque": return <span className="fl">{f.parts?.map((p) => p.date ? <DateIn key={p.l} label={`Cheque ${p.ph}`} ph={p.ph} v={p.v} today={today} take={(x) => z.edit(`v:${p.l}`, (s) => { s.v[p.l] = x; })} /> : <TextIn key={p.l} label={`Cheque ${p.ph}`} ph={p.ph} v={p.v} take={(x) => z.edit(`v:${p.l}`, (s) => { s.v[p.l] = x; })} />)}</span>;
    case "grid": return <Grid z={z} g={f.key!} cols={f.cols ?? []} rows={f.rows ?? []} />;
    case "auto": return <span className="fl"><TextIn label={f.name} v={v} take={set} /><button type="button" tabIndex={-1} className="ib" aria-label="Number series" title="Number series" onClick={() => z.here.go("settings/Number series")}><Ic n="gear" /></button></span>;
    case "hsn": return <span className="fl"><TextIn label={f.name} v={v} take={set} /><button type="button" className="ib" aria-label="Search the HSN/SAC list" title="Search the HSN/SAC list" onClick={() => { const id = openWin("HSN/SAC list", <HsnList here={z.here} take={(x) => { closeWin(id); set(x); }} />, { w: 640 }); }}><Ic n="search" /></button></span>;
    default: return <TextIn label={f.name} v={v} take={set} />;
  }
}

/** Codes of the GST network, by digits or by words. */
function HsnList({ here, take }: { here: Here; take: (code: string) => void }) {
  const [t, setT] = useState(""), [rows, setRows] = useState<[string, string, string, string][] | null>(null);
  useEffect(() => {
    if (t.trim().length < 2) { setRows(null); return; }
    let on = true;
    const w = setTimeout(() => source(here, "list", "hsn", { q: t })().then((x) => { if (on) setRows(x.items as [string, string, string, string][]); }, (e) => toast(why(e), true)), 250);
    return () => { on = false; clearTimeout(w); };
  }, [t, here]);
  return <><input className="in" autoFocus aria-label="Code or words" placeholder="Code or words, for example 9403 or wooden furniture" value={t} onChange={(e) => setT(e.target.value)} />
    <div style={{ maxHeight: 380, overflow: "auto", marginTop: 10 }}>{rows && (rows.length ? <table className="t tight"><tbody>{rows.map((r) => <tr key={r[0]} className="go" tabIndex={0} onClick={() => take(r[0])} onKeyDown={(e) => e.key === "Enter" && take(r[0])}><td className="nw"><b>{r[0]}</b></td><td>{r[1]}</td></tr>)}</tbody></table> : <Empty t="Nothing found" p="Try fewer words, or the first digits" />)}</div></>;
}

function Files({ z, f }: { z: FormApi; f: FormField }) {
  const [busy, setBusy] = useState(false), have = f.files ?? [];
  const add = async (list: FileList | File[]) => { setBusy(true); try { const { files: x } = await sendFiles(z.here, list, z.s.page, z.s.key); z.edit("files", (s) => { s.files = [...(s.files ?? []), ...x]; }); } catch (e) { toast(why(e), true); } setBusy(false); };
  return <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (e.dataTransfer.files.length) void add(e.dataTransfer.files); }}><button type="button" className="btn sm" disabled={busy} onClick={() => choose(true, (x) => void add(x))}><Ic n="up" />{busy ? "Uploading" : "Upload File"}</button>{have.map((x) => <div key={x.key} style={{ display: "flex", gap: 6, alignItems: "center" }}><Ic n="clip" s={13} />{x.name}<button type="button" className="ib" style={{ width: 24, height: 24 }} aria-label={`Remove ${x.name}`} onClick={() => z.edit("files", (s) => { s.files = (s.files ?? []).filter((y) => y.key !== x.key); })}><Ic n="x" s={12} /></button></div>)}</div>;
}

/** A small table of a form: rows of values, each column with its kind. */
function Grid({ z, g, cols, rows, fixed, paste, add = 1 }: { z: FormApi; g: string; cols: GridCol[]; rows: unknown[][]; fixed?: boolean; paste?: boolean; add?: number }) {
  const empty = () => cols.map(() => ""), show = rows.length || fixed ? rows : [empty()];
  const put = (r: number, c: number, v: unknown) => z.edit(`g:${g}`, (s) => { const t = (s.g[g] = (s.g[g] ?? []).map((x) => [...x])); while (t.length <= r) t.push(empty()); while (t[r].length < cols.length) t[r].push(""); t[r][c] = v; });
  const more = (n: number) => z.edit(`g:${g}`, (s) => { s.g[g] = [...(s.g[g]?.length ? s.g[g] : [empty()]), ...Array.from({ length: n }, empty)]; });
  const pasted = (e: React.ClipboardEvent, r: number, c: number) => {
    const t = e.clipboardData.getData("text");
    if (!/[\t\n]/.test(t.trimEnd())) return;
    e.preventDefault();
    const got = t.replace(/\r/g, "").trimEnd().split("\n").map((l) => l.split("\t"));
    void z.tool("paste", { g, r, c, rows: got });
  };
  return (
    <>
      <div className="scroll"><table className="lines" style={{ minWidth: cols.length > 6 ? cols.length * 100 + 120 : cols.length * 110 }}><thead><tr>{cols.map((c, i) => <th key={c.c} className={c.k === "num" ? "r" : ""} style={cols.length > 6 && !i ? { width: 220 } : undefined}>{c.c}</th>)}{!fixed && <th style={{ width: 34 }} />}</tr></thead>
        <tbody>{show.map((r, n) => <tr key={n}>{cols.map((c, i) => { const [k, ...a] = c.k.split(" "), v = r[i] == null ? "" : String(r[i]), label = `${c.c}, line ${n + 1}`; return <td key={i} className={k === "num" ? "r" : ""} onPaste={paste ? (e) => pasted(e, n, i) : undefined}>{k === "show" ? <div className="amt" style={{ textAlign: "left" }}>{v}</div> : k === "date" ? <DateIn label={label} v={v} today={z.here.frame.today} take={(x) => put(n, i, x)} /> : k === "text" ? <TextIn label={label} v={v} take={(x) => put(n, i, x)} /> : k === "num" ? <TextIn num label={label} v={v} take={(x) => put(n, i, x)} /> : k === "tick" ? <label className="tick" style={{ paddingLeft: 8 }}><input type="checkbox" aria-label={label} checked={!!r[i]} onChange={(e) => put(n, i, e.target.checked)} /></label> : <Pick label={label} text={c.text?.[n] || v} v={v} ph="Select" load={source(z.here, k, a.join(" "), extras(z, k, a.join(" ")))} make={z.make} take={(x) => put(n, i, x)} />}</td>; })}
          {!fixed && <td><button type="button" className="x" tabIndex={-1} aria-label={`Remove line ${n + 1}`} onClick={() => z.edit(`g:${g}`, (s) => { s.g[g] = (s.g[g] ?? []).filter((_, i) => i !== n); })}><Ic n="x" /></button></td>}</tr>)}</tbody></table></div>
      {!fixed && <button type="button" className="btn link" onClick={() => more(add)}>+ Add {add > 1 ? `${add} more lines` : "another line"}</button>}
      {paste && <small>Lines copied from Excel can be pasted into the first field.</small>}
    </>
  );
}

// ------------------------------------------------ the large table
const ADD: Record<string, string> = { "Add New Row": "line:add", "New Header": "line:head" };
function Table({ z, t }: { z: FormApi; t: FormTable }) {
  if (t.kind === "note") return <div className="sec tint"><span className="grey">{t.text}</span></div>;
  if (t.kind === "grid") return <div className="sec tint">{t.title && <h2>{t.title}</h2>}<Grid z={z} g={t.key!} cols={t.cols} rows={t.rows} fixed={t.fixed} paste={t.paste} add={typeof t.add === "number" ? t.add : 1} /></div>;
  const open = t.kind === "open";
  return (
    <div className="sec tint">
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 8 }}>{t.title && <h2 style={{ margin: 0 }}>{t.title}</h2>}{open && <button type="button" className="btn link" onClick={() => z.edit("al:clear")}>Clear Applied Amount</button>}</div>
      <div className="scroll"><table className="lines"><thead><tr>{t.cols.map((c, n) => <th key={n} className={c.r ? "r" : ""} style={c.w ? { width: `${c.w}%` } : undefined}>{c.c}</th>)}{!open && <th style={{ width: 34 }} />}</tr></thead>
        <tbody>{t.rows.map((r: LineCell[] & { key: string; cells: LineCell[] }, n: number) => <tr key={open ? r.key : n}>{(open ? r.cells : r).map((c: LineCell, i: number) => <LineTd key={i} z={z} c={c} n={n} doc={open ? r.key : ""} label={`${t.cols[i]?.c ?? c.key}, line ${n + 1}`} right={!!(c.r || t.cols[i]?.r)} last={!open && n === t.rows.length - 1} />)}
          {!open && <td><button type="button" className="x" tabIndex={-1} aria-label={`Remove line ${n + 1}`} onClick={() => z.edit(`line:del:${n}`)}><Ic n="x" /></button></td>}</tr>)}</tbody></table></div>
      {Array.isArray(t.add) && <div style={{ display: "flex", gap: 9, marginTop: 9, flexWrap: "wrap" }}>{t.add.map((a) => <button type="button" key={a} className="btn sm" onClick={() => (ADD[a] ? z.edit(ADD[a]) : z.tool(a))}><Ic n="plus" />{a}</button>)}</div>}
    </div>
  );
}
function LineTd({ z, c, n, doc, label, right, last }: { z: FormApi; c: LineCell; n: number; doc: string; label: string; right: boolean; last: boolean }) {
  const key = c.key!, v = c.v ?? "";
  const put = (x: unknown, text?: string) => doc ? z.edit(`al:${doc}:${key}`, (s) => { s.al[doc] = { ...(s.al[doc] ?? { amt: "", tds: "" }), [key]: String(x) }; })
    : z.edit(`line:${n}:${key}`, (s) => { s.lines[n] = { ...s.lines[n], [key]: x }; if (text !== undefined) c.text = text; });
  const sub = c.sub ? <small className={c.red ? "red" : ""} title={c.sub}>{c.sub}</small> : null;
  let inner: ReactNode;
  if (c.k === "show") inner = <div className={right ? "amt" : ""} style={right ? undefined : { padding: "9px 8px" }}>{c.text}</div>;
  else if (c.k === "pick") { const [k, ...a] = (c.of ?? "").split(" "), of = a.join(" "); inner = <><Pick label={label} text={c.text ?? ""} v={v} ph={c.ph} w={300} load={source(z.here, k, of, extras(z, k, of))} make={z.make} take={(x, o) => put(x, o[1])} />{c.free && (v || c.text) ? <TextIn cls="desc" label={`Description, line ${n + 1}`} ph="Add a description" v={c.desc ?? ""} take={(x) => z.edit(`line:${n}:desc`, (s) => { s.lines[n] = { ...s.lines[n], desc: x }; })} /> : null}{c.tick && <label className="tick" style={{ padding: "2px 6px" }}><input type="checkbox" checked={c.tick.v} onChange={(e) => z.edit(`line:${n}:${c.tick!.key}`, (s) => { s.lines[n] = { ...s.lines[n], [c.tick!.key]: e.target.checked }; })} />{c.tick.text}</label>}</>; }
  else if (c.k === "num") inner = <><TextIn num label={label} v={v} take={put} soon={put} unit={c.unit === "Rs" ? "₹" : c.unit} onUnit={c.unit ? () => z.edit(`line:${n}:du`, (s) => { s.lines[n] = { ...s.lines[n], du: c.unit === "%" ? "Rs" : "%" }; }) : undefined} />{c.full && <small style={{ textAlign: "right" }}><a role="button" onClick={() => z.edit(`al:${doc}:full`)}>Pay in Full</a></small>}</>;
  else inner = <TextIn label={label} v={v} ph={c.ph} take={put} />;
  // Enter in the last field of the last line makes a new one
  const enter = last && c.k === "num" && /rate|cr|nq/.test(key) ? (e: KeyboardEvent) => { if (e.key === "Enter" && !e.ctrlKey && !e.altKey && v !== "") { e.preventDefault(); e.stopPropagation(); (e.target as HTMLElement).blur(); z.edit("line:add"); setTimeout(() => { const rows = (e.target as HTMLElement).closest("tbody")?.rows; rows?.[rows.length - 1]?.querySelector<HTMLElement>(".in")?.focus(); }, 350); } } : undefined;
  return <td colSpan={c.span} className={`${right ? "r" : ""} ${c.unit ? "un" : ""}`} onKeyDown={enter}>{inner}{sub}</td>;
}

// ------------------------------------------------ totals
function Totals({ z }: { z: FormApi }) {
  const t = z.form.totals!, wide = !!(t.notes?.length || t.paid);
  const put = (k: string, v: unknown) => z.edit(`x:${k}`, (s) => { s.x[k] = v; });
  const box = (
    <div className="totals" style={wide ? undefined : { maxWidth: 520, marginLeft: "auto" }}>
      {t.rows.map((r) => r.note ? <div key={r.text}><span className="grey" style={{ gridColumn: "1/-1", textAlign: "left" }}>{r.text}</span></div> : (
        <div key={r.text} className={`${r.bold ? "g" : ""} ${r.tone ?? ""}`}><span>{r.text}</span>
          <span style={{ display: "flex", gap: 4, alignItems: "center" }}>{r.pick && <span style={{ width: 168 }}><Pick label={r.text} text={r.pick.text} v={r.pick.v} w={360} load={source(z.here, ...(r.pick.of.split(" ") as [string, string]), extras(z, "", ""))} take={(x) => put(r.pick!.key, x)} /></span>}{r.input && <span style={{ position: "relative", width: 84 }}><TextIn num label={r.text} ph={r.input.ph} v={r.input.v} take={(x) => put(r.input!.key, x)} soon={(x) => put(r.input!.key, x)} unit={r.input.unit === "Rs" ? "₹" : r.input.unit} onUnit={r.input.key === "dd" ? () => put("ddu", r.input!.unit === "%" ? "Rs" : "%") : undefined} /></span>}{r.mid}</span>
          <span>{r.v}</span></div>
      ))}
    </div>
  );
  if (!wide) return <div className="sec">{box}</div>;
  return (
    <div className="sec"><div className="sumbox">
      <div>{t.notes?.map((n) => <div key={n.key} style={{ marginBottom: 12 }}><label className="grey">{n.text}</label><TextIn area label={n.text} v={n.v} take={(x) => put(n.key, x)} /></div>)}
        {t.paid && <><label className="tick"><input type="checkbox" checked={t.paid.v} onChange={(e) => put("paid", e.target.checked)} />I have received the payment</label>{t.paid.v && <Paid z={z} put={put} />}</>}</div>
      {box}
    </div></div>
  );
}
interface Part { mode: string; to: string; amt: string; text?: string }
function Paid({ z, put }: { z: FormApi; put: (k: string, v: unknown) => void }) {
  const p = z.form.totals!.paid!, split = p.split as unknown as Part[];
  const one = (n: number, x: Partial<Part>) => put("split", split.map((r, k) => (k === n ? { ...r, ...x } : r)));
  const banks = source(z.here, "account", "bank", extras(z, "", "")), modes = source(z.here, "list", "mode");
  return (
    <div style={{ marginTop: 8 }}>
      {!split.length ? <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}><Pick label="Payment Mode" text={p.mode} v={p.mode} load={modes} take={(x) => put("pmode", x)} /><Pick label="Deposit To" text={p.text} v={p.to} load={banks} take={(x) => put("pto", x)} /></div>
        : split.map((r, n) => <div key={n} style={{ display: "grid", gridTemplateColumns: "1fr 1fr 110px 28px", gap: 6, marginBottom: 6 }}><Pick label="Payment Mode" text={r.mode} v={r.mode} load={modes} take={(x) => one(n, { mode: x })} /><Pick label="Deposit To" text={r.text ?? r.to} v={r.to} load={banks} take={(x, o) => one(n, { to: x, text: o[1] })} /><TextIn num label="Amount" ph="Amount" v={r.amt} take={(x) => one(n, { amt: x })} /><button type="button" className="ib" aria-label="Remove" onClick={() => put("split", split.filter((_, k) => k !== n))}><Ic n="x" /></button></div>)}
      <button type="button" className="btn link" onClick={() => put("split", [...(split.length ? split : [{ mode: p.mode, to: p.to, amt: "", text: p.text }]), { mode: "Cash", to: "cash", amt: "", text: "Cash" }])}>Split the payment</button>
    </div>
  );
}
export { dmy, plainOpts };
