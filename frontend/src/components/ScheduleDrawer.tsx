// Generic renderer for every "…" schedule: the server sends the schema (fields / table / grid / picker), the data and
// the computed working. Nothing is calculated here; after each change the server is asked for the working of the data
// as typed (nothing stored), and Save stores it.
//
// Groups: a section may be switched on and off by a checkbox beside its title (allowances, perquisites). Each block of
// rows has its own set of columns; a figure is typed in its column, other facts of the row beside its name.
//
// Nesting: a picked row can have a form of its own behind "…". `path` says which one is open: [] is the schedule
// itself, [{block, index}] the form behind one of its rows, and so on, to any depth. Esc goes back one level.
import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, inr } from "../format";
import type { Column, FootRow, FormPlace, ItemOutput, NewRow, Outputs, PickerBlock, PickerOption, SchedulePayload, Schema, SchemaField, SchemaSection, SheetPayload } from "../types";
import DeductionForm from "./DeductionForm";
import Form16Form from "./Form16Form";
import HouseForm from "./HouseForm";
import NewSalaryRow from "./NewSalaryRow";
import PickerMenu from "./PickerMenu";

const HOUSE_ROW = /^(?:sop|lo|dlo)_(gav|interest)$/;
type Row = Record<string, unknown>;
type Item = Row & { kind: string; detail?: Row };
type Path = { block: string; index: number }[];
export interface ScheduleTarget {
  row_id?: number; node_key?: string; block_row_id?: number | null; title?: string;
  /** the box an error of the return led to: a field of the form, or of an entry of one of its tables */
  focus?: FormPlace;
  /** a row to begin in it, for the button of an error */
  add?: NewRow;
  /** what is still to be picked there, after "Where do I enter this?" */
  hint?: string;
}

const FIRST = ["input", "select", ".pick-row", ".add-row"].map((x) => `${x}:not(:disabled)`).join(", ");
const NO_OUTPUTS: Outputs = {};

/** The forms from the schedule itself down to the open one. */
function openForms(schema: Schema, data: Row, outputs: Outputs, path: Path) {
  const forms = [{ title: schema.title, schema, data, outputs }];
  for (const { block, index } of path) {
    const at = forms[forms.length - 1];
    const picker = at.schema.sections.find((s) => s.picker?.name === block)?.picker;
    const item = (at.data[block] as Item[] | undefined)?.[index];
    const sub = item && picker?.kinds[item.kind]?.sub;
    if (!picker || !item || !sub) break;
    forms.push({ title: optionLabel(picker, item.kind), schema: sub, data: item.detail ?? {}, outputs: at.outputs.items?.[block]?.[index]?.sub ?? NO_OUTPUTS });
  }
  return forms;
}

/** The group a box is in, while its checkbox is off: the checkbox comes first then. */
function groupOff(form: { schema: Schema; data: Row }, at: FormPlace): { toggle: string; title: string } | null {
  const sec = form.schema.sections.find((x) => x.picker?.name === at.table), toggle = sec?.toggle ?? sec?.under;
  if (at.index !== null || !toggle || form.data[toggle]) return null;
  return { toggle, title: form.schema.sections.find((x) => x.toggle === toggle)?.title ?? sec!.title };
}

/** Where a box is: in the form it names (at.path, else the first), in an entry of a table or a picked row, or in the form behind
 *  that row. No field named: the calculator of the row if it has one, else its first box. */
function boxOf(s: SchedulePayload, data: Row, at: FormPlace): { path: Path; selector: string } {
  const forms = openForms(s.schema, data, s.outputs, at.path ?? []), form = forms[forms.length - 1];
  const path = (at.path ?? []).slice(0, forms.length - 1);
  const field = at.field ? `[data-field="${at.field}"]` : ":is(input, select):not(:disabled)";
  if (!at.table) return { path, selector: field };
  const picker = form.schema.sections.find((x) => x.picker?.name === at.table)?.picker;
  const off = groupOff(form, at);
  if (off) return { path, selector: `[data-group="${off.toggle}"]` };
  if (!picker) return { path, selector: at.index === null ? `[data-table="${at.table}"] .add-row` : `[data-table="${at.table}"] [data-row="${at.index}"] ${field}` };
  if (at.index === null) return { path, selector: `[data-pick="${at.table}"]` };
  const kind = picker.kinds[(form.data[at.table] as Item[] | undefined)?.[at.index]?.kind ?? ""];
  const behind = kind?.sub && !kind.fields.some((f) => f.name === at.field);
  return behind ? { path: [...path, { block: at.table, index: at.index }], selector: at.field ? field : FIRST } : { path, selector: `[data-item="${at.table}:${at.index}"] ${field}` };
}

/** The form with a row begun in it and its group switched on, as the button of an error asks. If the row is there, the cursor
 *  only goes to it. */
function begin(s: SchedulePayload, add: NewRow): { data: Row; at: FormPlace; added: boolean } | null {
  const sec = s.schema.sections.find((x) => x.picker?.name === add.block), picker = sec?.picker;
  if (!sec || !picker?.kinds[add.kind]) return null;
  const items = (s.data[add.block] as Item[] | undefined) ?? [], there = items.findIndex((i) => i.kind === add.kind), group = sec.toggle ?? sec.under;
  const at = { table: add.block, index: there < 0 ? items.length : there, field: picker.kinds[add.kind].fields.find((f) => f.type === "amount")?.name ?? "" };
  if (there >= 0) return { data: s.data, at, added: false };
  return { data: { ...s.data, ...(group ? { [group]: true } : {}), [add.block]: [...items, { ...blankItem(picker, add.kind), ...add.values }] }, at, added: true };
}

function optionLabel(picker: PickerBlock, kind: string) {
  return picker.kinds[kind]?.label ?? picker.options.find((o) => o.key === kind)?.label ?? kind;
}

/** The kind of row an option makes. A name the firm added is a row of the kind "own" that keeps its name. */
const kindOf = (o: PickerOption) => (o.own ? "own" : o.key);
const blankItem = (picker: PickerBlock, kind: string): Item => ({ ...picker.kinds[kind].blank, kind });
/** The lists of the salary form a firm may add names to. */
const OWN_LISTS = ["s17_1", "allowances", "s17_3", "s17_2"];
/** The form with one more option on one of its lists. */
const withOption = (schema: Schema, slot: string, o: PickerOption): Schema => ({ ...schema, sections: schema.sections.map((s) => (s.picker?.slot === slot
  ? { ...s, picker: { ...s.picker, options: [...s.picker.options, o] } } : s)) });
const isBlank = (v: unknown) => v === null || v === undefined || v === "" || v === false || (typeof v === "string" && /^0*\.?0*$/.test(v));
/** Has anybody entered anything in these rows? */
const filled = (items: Item[], picker: PickerBlock) => items.some((it) => Object.entries(it).some(([k, v]) => k !== "kind"
  && JSON.stringify(v) !== JSON.stringify(picker.kinds[it.kind]?.blank[k])));

/** Which sections the form shows: those of a group that is off, and empty ones of an earlier version, are left out. */
const visible = (sec: SchemaSection, data: Row) => !(sec.under && !data[sec.under]) && !(sec.legacy && !holds(sec, data));
const holds = (sec: SchemaSection, data: Row) => !!sec.fields?.some((f) => !isBlank(data[f.name])) || ((data[sec.picker?.name ?? sec.table?.name ?? ""] as Row[] | undefined) ?? []).length > 0;

function updateAt(data: Row, path: Path, fn: (form: Row) => Row): Row {
  if (!path.length) return fn(data);
  const [{ block, index }, ...rest] = path;
  return { ...data, [block]: ((data[block] as Item[]) ?? []).map((it, i) => (i === index ? { ...it, detail: updateAt(it.detail ?? {}, rest, fn) } : it)) };
}

/** Drops the result of a removed row, so the other rows keep theirs until the server answers. */
function dropOutput(out: Outputs, path: Path, block: string, index: number): Outputs {
  if (!path.length) return { ...out, items: { ...out.items, [block]: (out.items?.[block] ?? []).filter((_, i) => i !== index) } };
  const [at, ...rest] = path;
  return { ...out, items: { ...out.items, [at.block]: (out.items?.[at.block] ?? []).map((o, i) => (i === at.index ? { ...o, sub: dropOutput(o.sub ?? {}, rest, block, index) } : o)) } };
}

export default function ScheduleDrawer({ compId, target, onClose, onSheet, top }: {
  compId: number; target: ScheduleTarget; onClose: () => void; onSheet: (p: SheetPayload) => void;
  /** a line above the form that can lead to another one; `leave` saves first what was typed, and says whether it may be left */ top?: (leave: () => Promise<boolean>) => React.ReactNode;
}) {
  const [sched, setSched] = useState<SchedulePayload | null>(null);
  const [data, setData] = useState<Row>({});
  const [outputs, setOutputs] = useState<Outputs>(NO_OUTPUTS);
  const [path, setPath] = useState<Path>([]);
  const [dirty, setDirty] = useState(false);
  const [houseBox, setHouseBox] = useState<string | undefined>(); // the figure of a house whose "..." was opened
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");
  const [previewError, setPreviewError] = useState("");
  const [newRow, setNewRow] = useState<{ name: string; from: string } | null>(null); // a name being added to the list of the firm
  const bodyRef = useRef<HTMLDivElement>(null);
  const drawerRef = useRef<HTMLDivElement>(null);
  const wantFocus = useRef<string | null>(null); // selector to focus after the next render
  const previewNo = useRef(0); // only the answer to the latest preview counts
  const saving = useRef(false);

  useEffect(() => {
    const { focus, title: _, hint: asked, add, ...row } = target;
    api.schedule(compId, row).then(async (s) => {
      const part = s.node_key.match(HOUSE_ROW)?.[1];
      if (part && s.block_row_id) { s = await api.schedule(compId, { row_id: s.block_row_id }); setHouseBox(part); }  // a figure of a house: the form of the whole house
      const begun = add && !s.locked ? begin(s, add) : null, typed = begun?.data ?? s.data, at = begun?.at ?? focus;
      const start = at ? boxOf(s, typed, at) : { path: [], selector: FIRST };
      wantFocus.current = start.selector;
      const off = asked && focus && !focus.path?.length ? groupOff(s, focus) : null;
      setHint(begun?.added ? "The row is added below, but not saved yet. Check the amount, then save." : asked ? `${off ? `Tick "${off.title}" first. ` : ""}${asked}` : "");
      setSched(s); setData(typed); setOutputs(s.outputs); setPath(start.path); setDirty(!!begun?.added);
    }).catch((e) => setError(errorText(e)));
  }, [compId, target]);

  useEffect(() => {
    if (!wantFocus.current || !bodyRef.current || !sched) return;
    const el = bodyRef.current.querySelector<HTMLElement>(wantFocus.current) ?? bodyRef.current.querySelector<HTMLElement>(FIRST);
    el?.closest("details")?.setAttribute("open", "");
    (el ?? drawerRef.current)?.focus(); // nothing to type in (a locked form): the drawer itself, so Esc still works
    wantFocus.current = null;
  });

  // live working: 500 ms after the last change
  useEffect(() => {
    if (!dirty || !sched || sched.block_master || sched.locked) return;
    const no = ++previewNo.current;
    const t = window.setTimeout(async () => {
      try {
        const r = await api.previewSchedule(compId, sched.row_id, data);
        if (no === previewNo.current) { setOutputs(r.outputs); setPreviewError(""); }
      } catch (e) {
        if (no === previewNo.current) setPreviewError(errorText(e));
      }
    }, 500);
    return () => window.clearTimeout(t);
  }, [data, dirty, sched, compId]);

  const save = async (): Promise<boolean> => {
    if (!sched || sched.locked || saving.current) return false;
    saving.current = true;
    setBusy(true);
    setError("");
    try {
      const r = await api.saveSchedule(compId, sched.row_id, data);
      previewNo.current++;
      setSched(r.schedule);
      setData(r.schedule.data);
      setOutputs(r.schedule.outputs);
      setPreviewError("");
      setDirty(false);
      onSheet(r.sheet);
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      saving.current = false;
      setBusy(false);
    }
  };

  const close = () => {
    if (dirty && !confirm("Close without saving the changes in this schedule?")) return;
    onClose();
  };

  const goTo = (next: Path) => {
    const left = path[next.length]; // going back: the cursor returns to the "…" it came from
    wantFocus.current = next.length < path.length && left ? `[data-item="${left.block}:${left.index}"] .dots` : FIRST;
    setPath(next);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); if (!e.repeat) save().then((ok) => ok && onClose()); }
    else if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); if (e.repeat && e.key === "F12") return; if (path.length) goTo(path.slice(0, -1)); else close(); }
    else if (e.key === "F11") { e.preventDefault(); if (!e.repeat) (e.target as HTMLElement).closest("[data-item]")?.querySelector<HTMLElement>(".dots")?.click(); }
    else moveInTable(e);
  };

  const setFields = (values: Row) => { setData((d) => updateAt(d, path, (form) => ({ ...form, ...values }))); setDirty(true); };
  const setField = (name: string, v: unknown) => setFields({ [name]: v });
  const locked = sched?.locked ?? false;
  const forms = sched ? openForms(sched.schema, data, outputs, path) : [];
  const form = forms[forms.length - 1];

  const addItem = (picker: PickerBlock, o: PickerOption) => {
    const kind = picker.kinds[kindOf(o)], first = kind.fields.find((f) => !f.beside && f.name !== "own_name");
    const items = (form.data[picker.name] as Item[]) ?? [], sec = form.schema.sections.find((s) => s.picker?.name === picker.name), group = sec?.toggle ?? sec?.under;
    setFields({ ...(group ? { [group]: true } : {}), [picker.name]: [...items, { ...blankItem(picker, kindOf(o)), ...(o.own ? { own_name: o.own } : {}) }] });
    if (kind.sub && kind.fields.every((f) => f.type === "bool")) goTo([...path, { block: picker.name, index: items.length }]);
    else wantFocus.current = `[data-item="${picker.name}:${items.length}"] ${first ? `[data-field="${first.name}"]` : ".dots"}`;
  };
  /** The new name is on the list of the firm: this form offers it too, and the row is begun. */
  const addedToList = (slot: string, o: PickerOption) => {
    setNewRow(null);
    setSched((s) => s && { ...s, schema: withOption(s.schema, slot, o) });
    const picker = form.schema.sections.find((s) => s.picker?.slot === slot)?.picker;
    if (picker) addItem(picker, o);
  };
  /** The checkbox of a group. On: its usual rows appear. Off: the group holds nothing, so what was entered there goes. */
  const switchGroup = (name: string, on: boolean) => {
    const blocks = form.schema.sections.filter((s) => s.toggle === name || s.under === name).flatMap((s) => s.picker ?? []);
    const rows = (p: PickerBlock) => (form.data[p.name] as Item[]) ?? [];
    if (!on && blocks.some((p) => filled(rows(p), p)) && !confirm("Switch this group off? The figures entered in it are removed.")) return;
    setFields({ [name]: on, ...Object.fromEntries(blocks.map((p) => [p.name, on ? p.seed.filter((k) => p.options.some((o) => o.key === k && o.offered !== false)).map((k) => blankItem(p, k)) : []])) });
    setOutputs((out) => blocks.reduce((o, p) => rows(p).reduce((x) => dropOutput(x, path, p.name, 0), o), out));
    if (on && blocks[0]) wantFocus.current = blocks[0].seed.length ? `[data-item="${blocks[0].name}:0"] input` : `[data-pick="${blocks[0].name}"]`;
  };
  const removeItem = (picker: PickerBlock, index: number) => {
    setOutputs((out) => dropOutput(out, path, picker.name, index));
    setField(picker.name, ((form.data[picker.name] as Item[]) ?? []).filter((_, i) => i !== index));
    wantFocus.current = `[data-pick="${picker.name}"]`;
  };

  // the Form 16 of an employer has a window of its own: one line for each item of the certificate
  if (sched?.schedule_code === "form16") return <Form16Form compId={compId} start={sched} focus={target.focus} onClose={onClose} onSheet={onSheet} />;

  if (sched?.schedule_code.startsWith("via_")) return <DeductionForm compId={compId} start={sched} onClose={onClose} onSheet={onSheet} />;

  if (sched?.schedule_code.startsWith("property_")) return <HouseForm compId={compId} start={sched} from={houseBox} onClose={onClose} onSheet={onSheet} />;

  return (
    <div className="overlay" onMouseDown={close}>
      <div className="drawer" ref={drawerRef} tabIndex={-1} onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey}>
        <div className="drawer-head">
          <h2 className="grow crumbs">
            {!sched && (target.title ?? "Schedule")}
            {forms.map((f, i) => (
              <span key={i}>{i > 0 && <span className="muted"> › </span>}
                {i < forms.length - 1 ? <button className="crumb" onClick={() => goTo(path.slice(0, i))}>{f.title}</button> : f.title}</span>
            ))}
          </h2>
          {locked && <span className="badge warn">locked: computation is not in draft</span>}
          <button className="btn ghost" onClick={close} aria-label="Close">✕</button>
        </div>
        {top?.(async () => !dirty || save())}
        {hint && <div className="alert info" role="status" style={{ margin: "10px 18px 0" }}>{hint}</div>}
        <div className="drawer-body" ref={bodyRef} key={path.map((p) => `${p.block}:${p.index}`).join("/")}>
          {!sched && !error && <div className="muted">Loading…</div>}
          {form?.schema.sections.map((sec, i) => visible(sec, form.data) && (
            <Group key={i} sec={sec} on={!sec.toggle || !!form.data[sec.toggle]} disabled={locked} onSwitch={(on) => switchGroup(sec.toggle!, on)}
                   open={!!sec.fields?.some((f) => !isBlank(form.data[f.name]))}>
              {sec.note && <div className="muted small" style={{ marginBottom: 6 }}>{sec.note}</div>}
              {[sec.fields?.filter((f) => !f.for_return), sec.fields?.filter((f) => f.for_return)].map((fields, k) => fields && fields.length > 0 && (
                <div key={k} className={k ? "for-return" : ""}>
                  {k === 1 && <div className="muted small">Asked for in the return; these change no figure.</div>}
                  <div className="grid-3">
                    {fields.map((f) => <FieldInput key={f.name} f={f} value={form.data[f.name]} disabled={locked || !!sec.legacy} onChange={(v) => setField(f.name, v)} />)}
                  </div>
                </div>
              ))}
              {sec.table && (
                <TableInput name={sec.table.name} columns={sec.table.columns} rows={(form.data[sec.table.name] as Row[]) ?? []} disabled={locked || !!sec.legacy}
                            onChange={(rows) => setField(sec.table!.name, rows)} />
              )}
              {sec.grid && (
                <TableInput name={sec.grid.name} columns={sec.grid.columns} rowLabels={sec.grid.rows} rows={(form.data[sec.grid.name] as Row[]) ?? []}
                            disabled={locked} onChange={(rows) => setField(sec.grid!.name, rows)} />
              )}
              {sec.picker && (
                <PickedRows picker={sec.picker} items={(form.data[sec.picker.name] as Item[]) ?? []} results={form.outputs.items?.[sec.picker.name] ?? []}
                            disabled={locked} onChange={(items) => setField(sec.picker!.name, items)}
                            onNew={sched?.schedule_code === "salary_detail" && !path.length && OWN_LISTS.includes(sec.picker.name) ? (name) => setNewRow({ name, from: sec.picker!.name }) : undefined}
                            onAdd={(o) => addItem(sec.picker!, o)} onRemove={(ri) => removeItem(sec.picker!, ri)}
                            onOpen={(ri) => goTo([...path, { block: sec.picker!.name, index: ri }])}>
                  <Foot rows={sec.foot} columns={sec.picker.columns} spare outputs={form.outputs} data={form.data} disabled={locked} onChange={setField} />
                </PickedRows>
              )}
              {!sec.picker && sec.foot && (
                <table className="sched-table picked">
                  <thead><tr><th>Particulars</th><ColumnHeads columns={sec.columns ?? []} /><th style={{ width: 30 }} /></tr></thead>
                  <Foot rows={sec.foot} columns={sec.columns ?? []} outputs={form.outputs} data={form.data} disabled={locked} onChange={setField} />
                </table>
              )}
            </Group>
          ))}
          {previewError && dirty && <div className="alert err" style={{ marginBottom: 8 }}>{previewError}</div>}
          {sched && !sched.block_master && <Working outputs={form.outputs} dirty={dirty} />}
        </div>
        {newRow && <NewSalaryRow compId={compId} name={newRow.name} onAdded={addedToList}
                                 onClose={() => { wantFocus.current = `[data-pick="${newRow.from}"]`; setNewRow(null); }} />}
        <div className="drawer-foot">
          {error && <div className="alert err grow">{error}</div>}
          {!error && <span className="grow muted small"><span className="kbd">Ctrl</span>+<span className="kbd">S</span> save ·{" "}
            <span className="kbd">Ctrl</span>+<span className="kbd">Enter</span> save and close ·{" "}
            <span className="kbd">F12</span> or <span className="kbd">Esc</span> {path.length ? "back" : "close"} · <span className="kbd">Ctrl</span>+<span className="kbd">Del</span> remove a picked row ·
            paste from Excel into any table cell</span>}
          {path.length > 0 && <button className="btn" onClick={() => goTo(path.slice(0, -1))}>Back</button>}
          <button className="btn" onClick={close}>Close</button>
          <button className="btn primary" disabled={busy || locked || !sched} onClick={save}>{busy ? "Saving…" : "Save"}</button>
        </div>
      </div>
    </div>
  );
}

/** Up/Down between the rows of a table, Enter to the next field. Selects and dates keep their own arrow keys. */
function moveInTable(e: React.KeyboardEvent) {
  const el = e.target as HTMLElement;
  const tr = el.closest<HTMLTableRowElement>(".sched-table tbody tr");
  if (!tr) return;
  const fields = (scope: Element) => [...scope.querySelectorAll<HTMLElement>("input, select, .dots, .pick-row, .add-row")]
    .filter((x) => !(x as HTMLInputElement).disabled && !(x as HTMLInputElement).readOnly);
  if ((e.key === "ArrowDown" || e.key === "ArrowUp") && el.tagName !== "SELECT" && (el as HTMLInputElement).type !== "date") {
    const rows = [...tr.closest("table")!.querySelectorAll("tbody tr")].filter((r) => r === tr || fields(r).length); // working lines are passed over
    const to = rows[rows.indexOf(tr) + (e.key === "ArrowDown" ? 1 : -1)];
    if (!to) return;
    const there = fields(to), col = el.closest<HTMLElement>("[data-col]")?.dataset.col;
    e.preventDefault();
    (there.find((x) => col && x.closest<HTMLElement>("[data-col]")?.dataset.col === col) ?? there[fields(tr).indexOf(el)] ?? there[0])?.focus();
  } else if (e.key === "Enter" && el.tagName === "INPUT") {
    e.preventDefault();
    const all = fields(tr.closest(".drawer-body")!);
    all.slice(all.indexOf(el) + 1).find((x) => !x.classList.contains("over-box"))?.focus(); // a figure of the server is typed over on purpose only
  }
}

/** A section with its title. A group with a checkbox shows its rows only while that is ticked; a folded one opens on request. */
function Group({ sec, on, open, disabled, onSwitch, children }: {
  sec: SchemaSection; on: boolean; open: boolean; disabled: boolean; onSwitch: (on: boolean) => void; children: React.ReactNode;
}) {
  if (sec.folded) return <details className="sched-section" open={open || undefined}><summary><h3>{sec.title}</h3></summary>{children}</details>;
  return (
    <section className="sched-section">
      <h3>{sec.toggle
        ? <label className="group-switch"><input type="checkbox" data-group={sec.toggle} checked={on} disabled={disabled} onChange={(e) => onSwitch(e.target.checked)} />{sec.title}</label>
        : sec.title}</h3>
      {on && children}
    </section>
  );
}

const isText = (c: Column) => c[2] === "text";

function ColumnHeads({ columns }: { columns: Column[] }) {
  return <>{columns.map((c) => <th key={c[0]} className={isText(c) ? "txt" : "num"} style={{ width: isText(c) ? 118 : 112 }}>{c[1]}</th>)}</>;
}

/** The rows that end a block: totals from the server, and here and there a figure to type. `spare`: the block has a "..." and a "✕" column. */
function Foot({ rows, columns, spare, outputs, data, disabled, onChange }: {
  rows?: FootRow[]; columns: Column[]; spare?: boolean; outputs: Outputs; data: Row; disabled: boolean; onChange: (name: string, v: unknown) => void;
}) {
  if (!rows?.length) return null;
  return (
    <tbody>
      {rows.filter((r) => !r.if_any || columns.some((c) => !isBlank(outputs.foot?.[r.key!]?.[c[0]]))).map((r, i) => (
        <tr key={i} data-foot={r.key} className={`foot ${r.style ?? ""}`}>
          <td>{r.field?.label ?? r.label}</td>{spare && <td />}
          {columns.map((c) => (
            <td key={c[0]} data-col={c[0]} className={isText(c) ? "txt" : "num"}>
              {r.field && r.col === c[0]
                ? <FieldInput f={r.field} bare value={data[r.field.name]} disabled={disabled} onChange={(v) => onChange(r.field!.name, v)} />
                : inr(r.key ? outputs.foot?.[r.key]?.[c[0]] : undefined)}
            </td>
          ))}
          <td />
        </tr>
      ))}
    </tbody>
  );
}

/** One block of picked rows, ending in the blank picker row. The blank row is not data: a row exists only after a pick.
 *  A figure stands in its column. Other facts of a row are asked for in the order the form declares them: before the
 *  figure beside the name, after it on the line below. */
function PickedRows({ picker, items, results, disabled, onChange, onAdd, onNew, onRemove, onOpen, children }: {
  picker: PickerBlock; items: Item[]; results: ItemOutput[]; disabled: boolean; children?: React.ReactNode;
  onChange: (items: Item[]) => void; onAdd: (o: PickerOption) => void; onRemove: (index: number) => void; onOpen: (index: number) => void;
  /** a name that is not on the list may be added to it */ onNew?: (name: string) => void;
}) {
  const [menu, setMenu] = useState<string | null>(null); // filter the menu opens with; null = closed
  const blankRef = useRef<HTMLDivElement>(null);
  // a once-only option leaves the list as soon as it is picked
  const left = picker.options.filter((o) => o.offered !== false && o.key !== "own" && !(o.own && items.some((i) => i.own_name === o.own))
    && (o.own || !picker.repeats || picker.repeats.includes(o.key) || !items.some((i) => i.kind === o.key)));
  const valueOf = (it: Item, f: SchemaField) => (f.in_detail ? it.detail?.[f.name] : it[f.name]);
  const set = (ri: number, f: SchemaField, v: unknown) => onChange(items.map((it, i) => (i !== ri ? it
    : f.in_detail ? { ...it, detail: { ...it.detail, [f.name]: v } } : { ...it, [f.name]: v })));
  const wide = picker.columns.length + 3;

  return (
    <table className="sched-table picked">
      <thead><tr><th>Particulars</th><th style={{ width: 34 }} /><ColumnHeads columns={picker.columns} /><th style={{ width: 30 }} /></tr></thead>
      {items.map((it, ri) => {
        const kind = picker.kinds[it.kind];
        const name = String(it.own_name || optionLabel(picker, it.kind));
        const opt = picker.options.find((o) => o.key === it.kind);
        const res = results[ri];
        const fixed = picker.fixed.includes(it.kind);
        const over = kind?.fields.some((f) => f.type === "over");
        const typed = over && it.exempt_over !== null && it.exempt_over !== undefined && it.exempt_over !== "" && (!it.exempt_regime || res?.computed !== undefined);
        const put = (values: Row) => onChange(items.map((x, i) => (i === ri ? { ...x, ...values } : x)));
        const fields = (kind?.fields ?? []).filter((f) => !f.beside && f.name !== "own_name");
        const opener = fields.find((f) => f.opens);
        const firstFigure = fields.findIndex((f) => f.col);
        const beside = fields.filter((f, i) => !f.col && !f.for_return && (firstFigure < 0 || i < firstFigure));
        const below = fields.filter((f, i) => !f.col && (f.for_return || firstFigure >= 0 && i > firstFigure)
          && !(f.shown_if && isBlank(valueOf(it, fields.find((x) => x.name === f.shown_if)!))));
        const input = (f: SchemaField, how: { compact?: boolean; bare?: boolean }) => {
          const given = res?.given?.[f.name]; // follows from the form behind "...": shown here, changed there
          return <FieldInput key={f.name} f={f} {...how} name={name} value={given ?? valueOf(it, f)} given={given !== undefined} disabled={disabled} onChange={(v) => { set(ri, f, v); if (f.opens && v) onOpen(ri); }} />;
        };
        return (
          <tbody key={ri} data-item={`${picker.name}:${ri}`}
                 onKeyDown={(e) => { if (e.ctrlKey && e.key === "Delete" && !disabled && !fixed) { e.preventDefault(); e.stopPropagation(); onRemove(ri); } }}>
            <tr className="item">
              <td>
                <div className="picked-label">{name}
                  {opt?.offered === false && <span className="badge warn">not allowed under this regime</span>}
                  {res?.note && <span className="note">{res.note}</span>}</div>
                {beside.length > 0 && <div className="picked-fields">{beside.map((f) => input(f, { compact: true }))}</div>}
              </td>
              <td>{kind?.sub && !(opener && !it[opener.name]) && <button className="dots" title="Open the details" aria-label={`Details of ${name}`} onClick={() => onOpen(ri)}>…</button>}</td>
              {picker.columns.map((c) => {
                const f = fields.find((x) => x.col === c[0]);
                if (c[0] === "exempt" && over) return (
                  <td key="exempt" data-col="exempt" className={`typed${typed ? " typed-over" : ""}`}>
                    <OverBox name={name} typed={typed ? String(it.exempt_over) : null} computed={res?.exempt as string | undefined} disabled={disabled}
                             onChange={(v) => put({ exempt_over: v, exempt_regime: "", ...(v === null ? { exempt_reason: "" } : {}) })} /></td>);
                return <td key={c[0]} data-col={c[0]} className={isText(c) && !f ? "txt" : f ? "typed" : "num"}>
                  {f ? input(f, { bare: true }) : c[0] === "section" ? kind?.section : isText(c) ? String(res?.[c[0]] ?? "") : inr(res?.[c[0]] as string | undefined)}</td>;
              })}
              <td>{!fixed && <button className="btn sm ghost danger" tabIndex={-1} disabled={disabled} title="Remove row (Ctrl+Del)" aria-label={`Remove ${name}`} onClick={() => onRemove(ri)}>✕</button>}</td>
            </tr>
            {typed && <tr className="more"><td colSpan={wide}><div className="picked-fields over-why">
              <label className="field"><span>Reason for the typed exemption</span>
                <input className="input" data-field="exempt_reason" disabled={disabled} value={String(it.exempt_reason ?? "")} onChange={(e) => put({ exempt_reason: e.target.value })} /></label>
              {!disabled && <button className="btn sm" onClick={() => put({ exempt_over: null, exempt_reason: "", exempt_regime: "" })}>Use the computed figure</button>}
            </div></td></tr>}
            {below.length > 0 && <tr className="more"><td colSpan={wide}><div className="picked-fields">{below.map((f) => input(f, { compact: true }))}</div></td></tr>}
            {res?.block && res.block.length > 0 && (
              <tr className="more"><td colSpan={wide}><div className="picked-block">
                {res.block.map((l, i) => <div key={i} className={`ln ${l.style}`}><span>{l.label}{l.note && <span className="note">{l.note}</span>}</span><span className="num">{inr(l.amount)}</span></div>)}
              </div></td></tr>
            )}
          </tbody>
        );
      })}
      {!disabled && (left.length > 0 || onNew) && (
        <tbody>
          <tr>
            <td colSpan={wide} style={{ position: "relative" }}>
              <div className="pick-row" ref={blankRef} data-pick={picker.name} tabIndex={0} role="button" aria-haspopup="listbox"
                   onClick={() => setMenu("")}
                   onKeyDown={(e) => {
                     if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
                     if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); setMenu(""); }
                     else if (e.key.length === 1) { e.preventDefault(); setMenu(e.key.trim()); }
                   }}>Select from the list… (Enter or type)</div>
              {menu !== null && (
                <PickerMenu options={left} initial={menu} onNew={onNew && ((text) => { setMenu(null); onNew(text); })} onPick={(o) => { setMenu(null); onAdd(o); }}
                            onClose={() => { setMenu(null); if (document.activeElement?.closest(".picker-pop")) blankRef.current?.focus(); }} />
              )}
            </td>
          </tr>
        </tbody>
      )}
      {children}
    </table>
  );
}

/** The figure the server fills, which may be typed over. While nobody types it shows the figure in use; emptied, it is the server's again. */
function OverBox({ name, typed, computed, disabled, onChange }: { name: string; typed: string | null; computed?: string; disabled: boolean; onChange: (v: string | null) => void }) {
  const [typing, setTyping] = useState<string | null>(null); // the text while the cursor is in the box
  const change = (text: string) => { const v = text.replace(/[,₹\s]/g, ""); setTyping(v); onChange(v === "" ? null : v); };
  return <input className="input num over-box" data-field="exempt_over" aria-label={`${name}: Exempt`} inputMode="decimal" disabled={disabled}
                title={typed === null ? "Worked out by the server. Type a figure to use another one, with the reason" : "Typed by hand. Empty the box to use the computed figure"}
                value={typing ?? inr(typed ?? computed)} onFocus={(e) => { const el = e.target; setTyping(typed ?? (isBlank(computed) ? "" : String(Number(computed)))); requestAnimationFrame(() => document.activeElement === el && el.select()); }}
                onBlur={() => setTyping(null)} onChange={(e) => change(e.target.value)} />;
}

/** bare: only the box, for a cell whose heading already names it. given: worked out elsewhere, so not typed here. */
function FieldInput({ f, value, onChange, disabled, compact, bare, given, name }: {
  f: SchemaField; value: unknown; onChange: (v: unknown) => void; disabled: boolean; compact?: boolean; bare?: boolean; given?: boolean; name?: string;
}) {
  const [typing, setTyping] = useState(false); // an amount shows its commas while nobody types in it
  const common = { disabled, title: given ? "Comes from the details behind '…'" : f.help, "data-field": f.name, ...(bare ? { "aria-label": name ? `${name}: ${f.label}` : f.label } : {}) };
  let input: React.ReactNode;
  if (f.type === "bool") {
    return (
      <label className="row small" style={{ alignSelf: "end", paddingBottom: 6 }} title={f.help}>
        <input type="checkbox" {...common} checked={!!value} onChange={(e) => onChange(e.target.checked)} />{f.label}
      </label>
    );
  }
  if (f.type === "select") {
    input = (
      <select className="select" {...common} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
        {f.options?.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    );
  } else if (f.type === "date") {
    input = <input className="input" type="date" {...common} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  } else {
    const numeric = f.type === "amount" || f.type === "number";
    input = (
      <input className={`input${numeric ? " num" : ""}`} {...common} readOnly={given} inputMode={numeric ? "decimal" : undefined}
             value={value === null || value === undefined || (numeric && value === "0") ? "" : f.type === "amount" && !typing ? inr(String(value)) : String(value)}
             onFocus={() => setTyping(true)} onBlur={() => setTyping(false)}
             onChange={(e) => onChange(numeric ? e.target.value.replace(/[,₹\s]/g, "") : e.target.value)} />
    );
  }
  if (bare) return input;
  return <label className="field"><span>{f.label}</span>{input}{f.help && !compact && <em className="small">{f.help}</em>}</label>;
}

/** A table of entries. What only the return asks for (address, policy number) stands on a second line of its entry. */
function TableInput({ name, columns: all, rows, rowLabels, onChange, disabled }: {
  name: string; columns: SchemaField[]; rows: Row[]; rowLabels?: string[]; onChange: (rows: Row[]) => void; disabled: boolean;
}) {
  const fixed = !!rowLabels;
  const columns = all.filter((c) => !c.for_return), second = all.filter((c) => c.for_return);
  const bodyRef = useRef<HTMLTableSectionElement>(null);
  const added = useRef(false);
  useEffect(() => {
    if (!added.current) return;
    added.current = false;
    bodyRef.current?.querySelector<HTMLElement>(`[data-row="${rows.length - 1}"] :is(input, select)`)?.focus();
  }, [rows.length]);
  const shown: Row[] = fixed ? rowLabels!.map((_, i) => rows[i] ?? {}) : rows;

  const setCell = (ri: number, name: string, v: unknown) => {
    const next = shown.map((r) => ({ ...r }));
    next[ri] = { ...next[ri], [name]: v };
    onChange(next);
  };

  // Excel paste: rows split by newline, cells by tab, filled from the cell that has focus
  const onPaste = (ri: number, ci: number) => (e: React.ClipboardEvent) => {
    const text = e.clipboardData.getData("text");
    if (!/[\t\n]/.test(text.trim())) return;
    e.preventDefault();
    const lines = text.replace(/\r/g, "").replace(/\n$/, "").split("\n");
    const next = shown.map((r) => ({ ...r }));
    lines.forEach((line, li) => {
      const r = ri + li;
      if (fixed && r >= next.length) return;
      while (r >= next.length) next.push({});
      line.split("\t").forEach((cell, k) => {
        const col = columns[ci + k];
        if (!col) return;
        const numeric = col.type === "amount" || col.type === "number";
        next[r][col.name] = numeric ? cell.replace(/[,₹\s]/g, "").replace(/^\((.*)\)$/, "-$1") : cell.trim();
      });
    });
    onChange(next);
  };

  return (
    <div data-table={name}>
      <table className="sched-table">
        <thead><tr>{fixed && <th style={{ width: 50 }} />}{columns.map((c) => <th key={c.name} title={c.help} className={c.type === "amount" || c.type === "number" ? "num" : ""}>{c.label}</th>)}{!fixed && <th style={{ width: 30 }} />}</tr></thead>
        <tbody ref={bodyRef}>
          {shown.map((r, ri) => (
            <Fragment key={ri}>
            <tr data-row={ri} className={second.length ? "has-more" : undefined}>
              {fixed && <td className="muted small">{rowLabels![ri]}</td>}
              {columns.map((c, ci) => (
                <td key={c.name} data-col={c.name}>
                  {c.type === "select" ? (
                    <select data-field={c.name} aria-label={c.label} disabled={disabled} value={String(r[c.name] ?? "")} onChange={(e) => setCell(ri, c.name, e.target.value)}>
                      {c.options?.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  ) : c.type === "bool" ? (
                    <input data-field={c.name} aria-label={c.label} type="checkbox" disabled={disabled} checked={!!r[c.name]} onChange={(e) => setCell(ri, c.name, e.target.checked)} />
                  ) : (
                    <input data-field={c.name} aria-label={c.label} disabled={disabled} type={c.type === "date" ? "date" : "text"}
                           className={c.type === "amount" || c.type === "number" ? "num" : ""}
                           value={r[c.name] === null || r[c.name] === undefined || (r[c.name] === "0" && (c.type === "amount" || c.type === "number")) ? "" : String(r[c.name])}
                           onPaste={onPaste(ri, ci)}
                           onChange={(e) => setCell(ri, c.name, c.type === "amount" || c.type === "number" ? e.target.value.replace(/[,₹\s]/g, "") : e.target.value)} />
                  )}
                </td>
              ))}
              {!fixed && <td><button className="btn sm ghost danger" disabled={disabled} title="Remove row"
                                    onClick={() => onChange(shown.filter((_, i) => i !== ri))}>✕</button></td>}
            </tr>
            {second.length > 0 && <tr data-row={ri} className="more"><td colSpan={columns.length + 1}><div className="picked-fields">
              {second.map((c) => <FieldInput key={c.name} f={c} compact value={r[c.name]} disabled={disabled} onChange={(v) => setCell(ri, c.name, v)} />)}
            </div></td></tr>}
            </Fragment>
          ))}
        </tbody>
      </table>
      {fixed && !disabled && Object.values(shown[0] ?? {}).some((v) => v && v !== "0") && (
        <button className="btn sm" style={{ marginTop: 6 }} onClick={() => onChange(shown.map(() => ({ ...shown[0] })))}>Copy {rowLabels![0]} to every month</button>
      )}
      {!fixed && <button className="btn sm add-row" style={{ marginTop: 6 }} disabled={disabled} onClick={() => { added.current = true; onChange([...shown, {}]); }}>Add row</button>}
    </div>
  );
}

function Working({ outputs, dirty }: { outputs: Outputs; dirty: boolean }) {
  const lines = outputs.lines ?? [];
  const months = outputs.hra_months as Record<string, string>[] | undefined;
  if (!lines.length) return <div className="muted small">The working appears here once figures are entered.</div>;
  return (
    <div className="stack">
      <div className="working">
        <div className="row" style={{ marginBottom: 4 }}><h3 className="grow">Working (computed by the server)</h3>
          {dirty && <span className="badge warn">not saved yet</span>}</div>
        {lines.map((l, i) => (
          <div key={i} className={`ln ${l.style}`}>
            <span>{l.label}{l.note && <span className="note">{l.note}</span>}</span>
            <span className="num">{inr(l.amount)}</span>
          </div>
        ))}
      </div>
      {months && months.length > 0 && (
        <div className="working">
          <h3 style={{ marginBottom: 6 }}>HRA u/s 10(13A), Rule 2A - month by month</h3>
          <table className="sched-table">
            <thead><tr><th>Month</th><th className="num">Salary</th><th className="num">HRA received</th>
              <th className="num">Rent - 10% of salary</th><th className="num">40% / 50% of salary</th><th>Metro</th><th className="num">Exempt</th><th>Least is</th></tr></thead>
            <tbody>{months.map((m) => (
              <tr key={String(m.month)}>
                <td>{m.month}</td><td className="num">{inr(m.salary)}</td><td className="num">{inr(m.hra_received)}</td>
                <td className="num">{inr(m.rent_less_10pct)}</td><td className="num">{inr(m.pct_of_salary)}</td>
                <td>{String(m.metro) === "true" ? "Yes" : "No"}</td><td className="num"><b>{inr(m.exempt)}</b></td><td>{m.taken}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
