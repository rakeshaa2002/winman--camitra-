// The computation sheet. Keyboard-first: the browser holds only cursor, edit text and queued changes; every figure
// shown comes from the server, which recomputes the whole tree after each change.
//
// Focus management: one row has the cursor (focusId). Up/Down/Tab move between rows that can take input (typed
// amounts, pickers, schedules, employer blocks, "add" rows); headers and computed totals are skipped. A collapsed
// section is itself a stop, so Right can open it again. Typing a digit on an amount row starts editing; Enter,
// Tab or an arrow commits.
// A picker row is only a place to pick from: it is never a row of the computation, and leaving it creates nothing.
// Rows of type "working" (how a capped figure was reached) are read-only and never stops.
// A computed row is not a stop either, but Ctrl+Up/Down (or a click) reaches every row: the line under the sheet then says
// by what rule its figure was reached. Where the rule allows it (can_type_over) a figure typed there replaces the computed
// one: the cell is marked, the source reads Manual, and both figures stay in the pending issues until a reviewer clears them.
// Commits are queued and sent together 500 ms after the last one (Ctrl+S sends now).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Change } from "../api";
import { useMe } from "../App";
import AfterFilingDrawer from "../components/AfterFilingDrawer";
import AisDrawer from "../components/AisDrawer";
import ChallanDrawer from "../components/ChallanDrawer";
import ChangesDrawer from "../components/ChangesDrawer";
import FilingDialog from "../components/FilingDialog";
import Finder, { pickHint, type FindMode } from "../components/Finder";
import IssuesPanel from "../components/IssuesPanel";
import MonthsDialog from "../components/MonthsDialog";
import OptionDialog from "../components/OptionDialog";
import PickerMenu from "../components/PickerMenu";
import ScheduleDrawer, { type ScheduleTarget } from "../components/ScheduleDrawer";
import SettingsTable from "../components/SettingsTable";
import StatementDrawer from "../components/StatementDrawer";
import UploadBox from "../components/UploadBox";
import useLostKeys from "../components/useLostKeys";
import { AGE_BAND, dmy, errorText, inr, parseTyped, regimeLabel, RESIDENCE, SOURCE_LABEL } from "../format";
import type { Choice, ErrorAction, Hit, MonthsAsked, PickerOption, Place, SheetPayload, TreeItem } from "../types";

interface Flat {
  item: TreeItem;
  guides: ("line" | "blank" | "tee" | "elbow")[];
  parentId: string | null;
  hasKids: boolean;
}

const canType = (it: TreeItem) => it.editable || !!it.can_type_over;
/** What the edit box starts with: the amount, without the minus sign a deduction may be printed with. */
const editText = (it: TreeItem) => (it.can_type_over ? (it.entered ?? "").replace(/^-/, "").replace(/\.00$/, "") : it.entered ?? "");

/** The column a figure is typed in. */
const typedIn = (it: TreeItem) => it.edit_col ?? it.col;

const cellKey = (it: TreeItem) => (it.row_id && !it.can_type_over ? `r${it.row_id}` : `${it.key}@${it.block_row_id ?? ""}`);

function flatten(tree: TreeItem[], collapsed: Set<string>): Flat[] {
  const out: Flat[] = [];
  const walk = (items: TreeItem[], guides: Flat["guides"], parentId: string | null) => {
    items.forEach((it, i) => {
      const last = i === items.length - 1;
      const own: Flat["guides"] = parentId === null ? [] : [...guides, last ? "elbow" : "tee"];
      out.push({ item: it, guides: own, parentId, hasKids: it.children.length > 0 });
      if (it.children.length && !collapsed.has(it.id)) {
        const next: Flat["guides"] = parentId === null ? [] : [...guides, last ? "blank" : "line"];
        walk(it.children, next, it.id);
      }
    });
  };
  walk(tree, [], null);
  return out;
}

function isStop(f: Flat, collapsed: Set<string>): boolean {
  const t = f.item.type;
  if (t === "working") return false;
  if (f.item.unavailable) return true; // Enter says why it takes no figure
  if (f.item.editable || f.item.overridden || t === "picker" || t === "schedule" || t === "block" || t === "add_block") return true;
  if (f.item.schedule_code && t === "input") return true;
  return f.hasKids && collapsed.has(f.item.id);
}

/** The salary of an employee in a TDS return is the same sheet, without what belongs to a return that is reviewed and filed by itself. */
export interface InReturn { id: number; top: React.ReactNode; aside: React.ReactNode; onChanged: () => void }

export default function Sheet({ of }: { of?: InReturn }) {
  useLostKeys("F12");
  const at = Number(useParams().id), id = of?.id ?? at;
  const qc = useQueryClient();
  const me = useMe();
  const key = useMemo(() => ["sheet", id], [id]);
  const sheet = useQuery({ queryKey: key, queryFn: () => api.sheet(id) });
  const payload = sheet.data;

  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [focusId, setFocusId] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [pending, setPending] = useState<Map<string, Change & { display: string }>>(new Map());
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [picker, setPicker] = useState<{ id: string; filter: string } | null>(null);
  const [drawer, setDrawer] = useState<ScheduleTarget | null>(null);
  const [statement, setStatement] = useState<string | null>(null);
  const [asked, setAsked] = useSearchParams(); // ?ais=1: the comparison open, as after an AIS import
  const [ais, setAis] = useState(asked.has("ais"));
  const [form16, setForm16] = useState(false);
  const [paying, setPaying] = useState<"self_assessment" | "advance" | null>(null);
  const [filing, setFiling] = useState<"file" | "after" | null>(null);
  const [tool, setTool] = useState<Tool | null>(null);
  const [months, setMonths] = useState<MonthsAsked | null>(null);
  const nav = useNavigate();
  const scrollRef = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const pendingRef = useRef(pending);
  pendingRef.current = pending;
  const wantFocusRow = useRef<number | null>(null);
  const inserting = useRef<Promise<void> | null>(null); // the pick the server is adding: another one is ignored, or waits for it in the Chapter VI-A list
  const pickerOpen = useRef(false);
  pickerOpen.current = picker !== null;
  const seenFolded = useRef<Set<string>>(new Set());
  const keepNotice = useRef(false); // a notice about the row the cursor is being sent to outlives that move
  const covered = !!(drawer || statement || ais || form16 || paying || filing || tool || months);

  const flat = useMemo(() => (payload ? flatten(payload.tree, collapsed) : []), [payload, collapsed]);
  const stops = useMemo(() => flat.map((f, i) => (isStop(f, collapsed) ? i : -1)).filter((i) => i >= 0), [flat, collapsed]);
  const locked = payload?.computation.locked ?? true;

  const changed = useRef(of?.onChanged);
  changed.current = of?.onChanged;
  const setPayload = useCallback((p: SheetPayload) => {
    qc.setQueryData(key, p);
    changed.current?.();
    if (p.inserted_row_id) wantFocusRow.current = p.inserted_row_id;
  }, [qc, key]);

  // heads that are not usable in this version start folded; after that the user decides
  useEffect(() => {
    if (!payload) return;
    const fresh = flatten(payload.tree, new Set()).filter((f) => f.item.start_collapsed && !seenFolded.current.has(f.item.id)).map((f) => f.item.id);
    if (!fresh.length) return;
    fresh.forEach((x) => seenFolded.current.add(x));
    setCollapsed((s) => new Set([...s, ...fresh]));
  }, [payload]);

  useEffect(() => { if (keepNotice.current) keepNotice.current = false; else setNotice(""); }, [focusId]);

  // keep the cursor on a real row after every recalculation
  useEffect(() => {
    if (!flat.length) return;
    if (wantFocusRow.current) {
      let hit = flat.findIndex((f) => f.item.row_id === wantFocusRow.current);
      wantFocusRow.current = null;
      if (hit >= 0 && flat[hit].item.type === "block") hit = stops.find((i) => i > hit) ?? hit; // a new block: its first row
      if (hit >= 0) { setFocusId(flat[hit].item.id); return; }
    }
    if (!focusId || !flat.some((f) => f.item.id === focusId)) {
      const first = stops.find((i) => !flat[i].item.closed) ?? stops[0]; // not on the grey line of a closed head
      if (first !== undefined) setFocusId(flat[first].item.id);
    }
  }, [flat, stops, focusId]);

  useEffect(() => {
    scrollRef.current?.querySelector(`[data-id="${CSS.escape(focusId ?? "")}"]`)?.scrollIntoView({ block: "nearest" });
  }, [focusId]);

  // ---------- saving: queue -> 500 ms -> one request
  /** Saves what is typed. One save at a time; resolves when everything typed so far is stored. */
  const lastSave = useRef<Promise<void>>(Promise.resolve());
  const flush = useCallback(() => (lastSave.current = lastSave.current.then(async () => {
    window.clearTimeout(timer.current);
    const sent = pendingRef.current, changes = [...sent.values()];
    if (!changes.length) return;
    const settle = () => {  // a figure typed while the save ran waits for the next one
      pendingRef.current = new Map([...pendingRef.current].filter(([k, v]) => sent.get(k) !== v));
      setPending(pendingRef.current);
      if (pendingRef.current.size) timer.current = window.setTimeout(() => flush(), 500);
    };
    setSaving(true);
    setError("");
    try {
      const p = await api.setValues(id, changes.map((c) => ({ row_id: c.row_id, node_key: c.node_key, block_row_id: c.block_row_id, value: c.value })));
      settle();
      setPayload(p);
    } catch (e) {
      setError(errorText(e));
      settle();
      qc.invalidateQueries({ queryKey: key });
    } finally {
      setSaving(false);
    }
  })), [id, qc, key, setPayload]);

  const queue = useCallback((items: { it: TreeItem; text: string }[]) => {
    const next = new Map(pendingRef.current);
    for (const { it, text } of items) {
      const value = parseTyped(text);
      next.set(cellKey(it), {
        ...(it.row_id && !it.can_type_over ? { row_id: it.row_id } : { node_key: it.key, block_row_id: it.block_row_id ?? null }),
        value, display: value ?? "",
      });
    }
    pendingRef.current = next;
    setPending(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => flush(), 500);
  }, [flush]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  // when an edit box, the picker or the drawer closes, the keyboard goes back to the sheet
  useEffect(() => {
    if (!editing && !picker && !covered && scrollRef.current && (!document.activeElement || document.activeElement === document.body)) {
      scrollRef.current.focus({ preventScroll: true });
    }
  }, [editing, picker, covered, payload]);

  // ---------- actions
  const run = async (fn: () => Promise<SheetPayload>) => {
    setError("");
    try { setPayload(await fn()); } catch (e) { setError(errorText(e)); }
  };
  const focusIndex = flat.findIndex((f) => f.item.id === focusId);
  const current = focusIndex >= 0 ? flat[focusIndex] : undefined;

  const move = (delta: number) => {
    if (!stops.length) return;
    const at = delta > 0
      ? stops.find((i) => i > focusIndex) ?? stops[stops.length - 1]
      : [...stops].reverse().find((i) => i < focusIndex) ?? stops[0];
    setFocusId(flat[at].item.id);
  };

  /** Ctrl+Up/Down: every row in turn, computed ones too. */
  const step = (delta: number) => {
    let i = focusIndex + delta;
    while (flat[i]?.item.type === "working") i += delta;
    if (flat[i]) setFocusId(flat[i].item.id);
  };

  const commitEdit = (then?: () => void) => {
    if (editing && current && current.item.id === editing.id) {
      const before = current.item.can_type_over ? editText(current.item) : current.item.entered ?? current.item.value ?? "";
      if (parseTyped(editing.text) !== (before === "" ? null : before)) queue([{ it: current.item, text: editing.text }]);
    }
    setEditing(null);
    then?.();
  };

  const openSchedule = async (it: TreeItem) => {
    await flush();  // the form shows, and saves, the figure just typed
    if (it.statement) setStatement(it.key);
    else if (it.type === "block") setDrawer({ row_id: it.row_id!, title: it.label });
    else if (it.row_id) setDrawer({ row_id: it.row_id, title: it.label });
    else setDrawer({ node_key: it.key, block_row_id: it.block_row_id ?? null, title: it.label });
  };

  const activate = (f: Flat) => {
    const it = f.item;
    if (it.unavailable && !it.editable) setNotice(`${it.label}: ${it.unavailable}`);
    else if (it.type === "picker") { if (!locked) setPicker({ id: it.id, filter: "" }); }
    else if (it.type === "add_block") run(() => api.addBlock(id, it.key));
    else if (it.type === "schedule" || it.type === "block" || it.from_schedule) openSchedule(it);
    else if (canType(it) && !locked) setEditing({ id: it.id, text: editText(it) });
    else if (f.hasKids) toggle(it.id);
  };

  const toggle = (itemId: string, force?: boolean) => setCollapsed((s) => {
    const n = new Set(s);
    const close = force ?? !n.has(itemId);
    if (close) n.add(itemId); else n.delete(itemId);
    return n;
  });

  /** To the place an error or a warning is about: a question of ITR Info, a field of the client, a row of the sheet (what
   *  encloses it is unfolded), or a box in the form behind that row. `hint`: what is still to be picked there. */
  const locate = (at: Place, hint = "") => {
    if (!payload) return;
    if (at.info || at.client) {
      const q = new URLSearchParams(at.info ? { at: at.info, ...(at.index !== undefined ? { index: String(at.index) } : {}), ...(at.field ? { field: at.field } : {}) } : { edit: at.client! });
      flush().then(() => nav(at.info ? `/computations/${id}/info?${q}` : `/clients/${payload.computation.client.id}?${q}`));
      return;
    }
    if (at.header) {
      const box = document.querySelector<HTMLElement>(`.sheet-head [name="${CSS.escape(at.header)}"]`);
      box?.scrollIntoView({ block: "nearest" });
      box?.focus();
      return;
    }
    const all = flatten(payload.tree, new Set());
    const hit = all.find((x) => at.item && x.item.id === at.item) ?? all.find((x) => at.row_id && x.item.row_id === at.row_id) ?? all.find((x) => x.item.key === at.node_key)
      ?? all.find((x) => x.item.options?.some((o) => o.key === at.node_key)); // not on the sheet yet: the list it is picked from
    if (!hit) { setNotice("That row is not on this sheet now."); return; }
    const open = new Set<string>();
    for (let p = hit.parentId; p; p = all.find((x) => x.item.id === p)?.parentId ?? null) open.add(p);
    setCollapsed((s) => new Set([...s].filter((x) => !open.has(x))));
    keepNotice.current = !!hint && hit.item.id !== focusId;
    setNotice(at.form && at.row_id ? "" : hint);
    setFocusId(hit.item.id);
    if (at.form && at.row_id) setDrawer({ row_id: at.row_id, title: hit.item.label, focus: at.form, hint });
    else scrollRef.current?.focus({ preventScroll: true });
  };

  const goTo = (h: Hit) => { setTool(null); if (h.place) locate(h.place, pickHint(h)); };
  const openTool = (t: Tool) => { commitEdit(); setPicker(null); setTimeout(() => flush().then(() => setTool(t)), 0); };
  const closeTool = () => { setTool(null); scrollRef.current?.focus({ preventScroll: true }); };

  // ?go=: another page named a place on this sheet
  useEffect(() => {
    const go = asked.get("go");
    if (!go || !payload) return;
    setAsked((p) => { const n = new URLSearchParams(p); n.delete("go"); return n; }, { replace: true });
    try { const { place, hint } = JSON.parse(go) as { place: Place; hint?: string }; locate(place, hint); } catch { /* a mangled link opens the sheet as it is */ }
  }, [payload, asked]); // eslint-disable-line react-hooks/exhaustive-deps

  // Ctrl+F finds folded rows too, which the browser's own search cannot. With the box open a second Ctrl+F is the browser's
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "f" && !covered && !of) { e.preventDefault(); openTool("search"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const carryForward = async () => {
    setError("");
    try { await flush(); nav(`/imports/${(await api.carryForward(id)).id}`); } catch (e) { setError(errorText(e)); }
  };

  const removeRow = (it: TreeItem) => {
    if (it.overridden) { // no figure of the client's is lost: the software's own comes back
      run(async () => { await flush(); return api.deleteRow(id, it.row_id!); });
      return;
    }
    if (!confirm(`Delete "${it.label.replace(/[\s:]+$/, "")}"${it.type === "block" ? " and everything in it" : ""}?`)) return;
    run(async () => { await flush(); return api.deleteRow(id, it.row_id!); });
  };

  const insertFromPicker = async (opt: PickerOption, it: TreeItem) => {
    setPicker(null);
    const before = inserting.current;
    if (before && !it.list_size) return;
    let ready = () => {};
    const mine = new Promise<void>((r) => { ready = r; });
    inserting.current = mine;
    await before;
    setError("");
    try {
      await flush();
      const p = await api.insertRow(id, opt.key, it.block_row_id);
      setPayload(p);
      if (opt.opens && !it.list_size && p.inserted_row_id) setDrawer({ row_id: p.inserted_row_id, title: opt.label });
      else if (it.list_size && p.inserted_row_id) {  // the cursor goes to the amount paid, unless the item fills by itself
        const row = flatten(p.tree, new Set()).find((f) => f.item.row_id === p.inserted_row_id)?.item;
        if (row && inserting.current === mine && !pickerOpen.current) { setFocusId(row.id); if (row.editable) setEditing({ id: row.id, text: "" }); }
      }
    } catch (e) { setError(errorText(e)); } finally { if (inserting.current === mine) inserting.current = null; ready(); }
  };

  /** A button beside an error. */
  const act = async (a: ErrorAction) => {
    if (a.confirm && !confirm(a.confirm)) return;
    await flush();
    if (a.months) setMonths(a.months);
    else if (a.fix) await run(() => api.fix(id, a.fix!, a.args ?? {}));
    else if (a.open) {
      const to = a.open;
      await run(async () => {
        const p = a.insert ? await api.insertRow(id, a.insert, to.block_row_id) : null;
        const row = p?.inserted_row_id ?? to.row_id;
        setDrawer({ ...(row ? { row_id: row } : { node_key: to.node_key, block_row_id: to.block_row_id }), focus: a.focus, add: a.add });
        return p ?? qc.getQueryData<SheetPayload>(key)!;
      });
    }
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (covered) return;
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && e.key.toLowerCase() === "s") { e.preventDefault(); commitEdit(); setTimeout(flush, 0); return; }
    if (!current) return;
    const it = current.item;

    if (picker) return; // the menu handles its own keys
    if (e.key === "Enter" && e.repeat) { e.preventDefault(); return; } // a held Enter acts once

    if (editing) {
      if (e.key === "Escape") { e.preventDefault(); setEditing(null); }
      else if (e.key === "Enter" || (e.key === "Tab" && !e.shiftKey) || e.key === "ArrowDown") { e.preventDefault(); commitEdit(() => move(1)); }
      else if ((e.key === "Tab" && e.shiftKey) || e.key === "ArrowUp") { e.preventDefault(); commitEdit(() => move(-1)); }
      return;
    }

    switch (e.key) {
      case "ArrowDown": e.preventDefault(); if (ctrl) step(1); else move(1); return;
      case "ArrowUp": e.preventDefault(); if (ctrl) step(-1); else move(-1); return;
      case "Tab": e.preventDefault(); move(e.shiftKey ? -1 : 1); return;
      case "ArrowLeft": {
        e.preventDefault();
        if (current.hasKids && !collapsed.has(it.id)) { toggle(it.id, true); return; }
        // collapse the enclosing section and park the cursor on it
        let p = current.parentId;
        while (p) {
          const pf = flat.find((f) => f.item.id === p);
          if (!pf) break;
          if (pf.item.collapsible || pf.hasKids) { toggle(pf.item.id, true); setFocusId(pf.item.id); return; }
          p = pf.parentId;
        }
        return;
      }
      case "ArrowRight":
        e.preventDefault();
        if (current.hasKids && collapsed.has(it.id)) toggle(it.id, false);
        return;
      case "Enter":
        e.preventDefault();
        if (ctrl && (it.schedule_code || it.type === "block")) openSchedule(it);
        else activate(current);
        return;
      case "Delete":
      case "Backspace":
        if (ctrl && !locked && it.row_id && (it.type === "block" || it.deletable)) {
          e.preventDefault();
          removeRow(it);
        } else if (it.from_schedule && !locked && it.row_id) {
          e.preventDefault();
          if (confirm(`Clear "${it.label}"? The details behind it are deleted too.`)) queue([{ it, text: "" }]);
        } else if (it.editable && !locked && it.row_id) {
          e.preventDefault();
          queue([{ it, text: "" }]);
        } else if (it.overridden && !locked) {
          e.preventDefault();
          removeRow(it);
        }
        return;
      case "F11":
        e.preventDefault();
        if (!e.repeat && (it.schedule_code || it.statement || it.type === "block" || it.from_schedule) && !it.unavailable) openSchedule(it);
        return;
      case "F2":
        e.preventDefault();
        if (canType(it) && !locked) setEditing({ id: it.id, text: editText(it) });
        return;
    }
    if (e.altKey && e.key.toLowerCase() === "r" && it.row_id) {
      e.preventDefault();
      run(() => api.reviewRow(id, it.row_id!, !it.reviewed));
      return;
    }
    if (!ctrl && !e.altKey && e.key.length === 1) {
      if (canType(it) && !locked && /[0-9.\-(]/.test(e.key)) { e.preventDefault(); setEditing({ id: it.id, text: e.key }); }
      else if (it.type === "picker") { e.preventDefault(); if (!locked) setPicker({ id: it.id, filter: e.key.trim() }); }
      else if (it.type === "computed" && !locked && /[0-9]/.test(e.key)) setNotice(`${it.label} only adds up other rows. Change the row the difference comes from.`);
      else if (it.from_schedule && !locked && /[0-9]/.test(e.key)) setNotice("This figure comes from the details behind it: Enter opens them, Delete clears them.");
    }
  };

  // Excel paste: one value per line into this and the following amount rows
  const onPaste = (e: React.ClipboardEvent) => {
    if (!current || locked) return;
    const text = e.clipboardData.getData("text");
    const lines = text.replace(/\r/g, "").replace(/\n$/, "").split("\n").map((l) => l.split("\t")[0]);
    if (lines.length < 2 && !editing) {
      if (current.item.editable && lines[0]) { e.preventDefault(); queue([{ it: current.item, text: lines[0] }]); }
      return;
    }
    if (lines.length < 2) return;
    e.preventDefault();
    setEditing(null);
    const targets: { it: TreeItem; text: string }[] = [];
    let i = focusIndex;
    for (const line of lines) {
      while (i < flat.length && !flat[i].item.editable) i++;
      if (i >= flat.length) break;
      targets.push({ it: flat[i].item, text: line });
      i++;
    }
    queue(targets);
  };

  if (sheet.isLoading) return <div className="muted">Loading the computation…</div>;
  if (!payload) return <div className="alert err">{errorText(sheet.error)}</div>;
  const comp = payload.computation;

  return (
    <div className={`sheet-page${of ? " of-employee" : ""}`}>
      <div className="sheet-main">
        {of ? of.top : <SheetHeader payload={payload} onSheet={setPayload} />}
        {!of && <FormLine payload={payload} onTool={openTool} onCarry={comp.superseded_by_id || comp.filing_section === "DISCARDED" ? undefined : carryForward} />}
        {!of && payload.hidden_notes.length > 0 && (
          <div className="alert info hidden-notes">
            {payload.hidden_notes.map((n) => <div key={n.reason} className={n.reason} title={n.rows.join("\n")}>{n.text}</div>)}
          </div>
        )}
        {error && <div className="alert err" style={{ margin: "8px 12px 0" }}>{error}</div>}
        {notice && <div className="alert info" role="status" style={{ margin: "8px 12px 0" }}>{notice}</div>}
        <div className="sheet-scroll" ref={scrollRef} tabIndex={0} onKeyDown={onKeyDown} onPaste={onPaste} autoFocus>
          <table className="sheet">
            <colgroup><col className="c-part" /><col className="c-act" /><col className="c-amt" /><col className="c-amt" /><col className="c-amt" /><col className="c-src" /></colgroup>
            <thead><tr><th>Particulars</th><th>Action</th><th className="num">Inner Column</th><th className="num">Sub-total</th><th className="num">Outer Column</th><th>Source</th></tr></thead>
            <tbody>
              {flat.map((f) => (
                <SheetRow key={f.item.id} f={f} focused={f.item.id === focusId} collapsed={collapsed.has(f.item.id)}
                          editing={editing && editing.id === f.item.id ? editing.text : null}
                          pending={pending.get(cellKey(f.item))?.display}
                          menu={picker && picker.id === f.item.id ? picker.filter : null}
                          onCloseMenu={() => setPicker(null)} onPick={(o) => insertFromPicker(o, f.item)}
                          onEditText={(t) => setEditing({ id: f.item.id, text: t })}
                          onClick={() => { if (editing && editing.id !== f.item.id) commitEdit(); setFocusId(f.item.id); }}
                          onOpenMenu={() => activate(f)}
                          onDouble={() => activate(f)}
                          onToggle={() => toggle(f.item.id)}
                          onDots={() => openSchedule(f.item)}
                          action={of ? undefined : !locked && f.item.key === "salaries" && !f.item.closed ? { label: "Import Form 16", run: () => setForm16(true) }
                            : comp.status !== "filed" && f.item.key === "balance_payable" && comp.pay.self_assessment ? { label: "Pay this", run: () => flush().then(() => setPaying("self_assessment")) }
                            : comp.status !== "filed" && f.item.key === "advance_tax" && (comp.pay.advance.length || comp.pay.advance_note) ? { label: "Pay this", run: () => flush().then(() => setPaying("advance")) } : undefined}
                          onDelete={!locked && f.item.deletable ? () => removeRow(f.item) : undefined} />
              ))}
            </tbody>
          </table>
        </div>
        <div className="sheet-under">
        <RuleLine it={current?.item} />
        <div className="sheet-foot">
          <span className={`saving${saving || pending.size ? " on" : ""}`}>{saving ? "Saving…" : pending.size ? `${pending.size} change(s) queued` : "All changes saved"}</span>
          {!of && <><span className="muted small">Prepared by <b>{comp.prepared_by ?? "-"}</b></span>
          <span className="muted small">Approved by <b>{comp.approved_by ?? "-"}</b>{comp.approved_at && ` on ${comp.approved_at.slice(0, 10)}`}</span>
          <StatusButtons payload={payload} canApprove={!!me.data?.can_approve} onSheet={setPayload} onError={setError} onFile={() => flush().then(() => setFiling("file"))} onAfter={() => setFiling("after")} /></>}
          <details className="keys"><summary>Keyboard shortcuts</summary><div className="help-keys">
            <span><span className="kbd">↑↓</span> move</span><span><span className="kbd">Ctrl+↑↓</span> every row</span><span><span className="kbd">←→</span> fold</span>
            <span><span className="kbd">Enter</span> edit / pick / open</span><span><span className="kbd">Ctrl+Enter</span> or <span className="kbd">F11</span> schedule</span>
            <span><span className="kbd">Ctrl+Del</span> delete row</span><span><span className="kbd">Alt+R</span> reviewed</span><span><span className="kbd">Ctrl+S</span> save</span>{!of && <span><span className="kbd">Ctrl+F</span> find</span>}
          </div></details>
        </div>
        </div>
      </div>
      {of ? <div className="side">{of.aside}</div> : <IssuesPanel payload={payload} me={me.data} onSheet={setPayload} onGo={locate} onAct={act} onAis={() => { flush(); setAis(true); }} />}
      {ais && <AisDrawer payload={payload} onSheet={setPayload} onLocate={(k) => locate({ node_key: k })}
                         onClose={() => { setAis(false); if (asked.has("ais")) setAsked({}, { replace: true }); scrollRef.current?.focus({ preventScroll: true }); }} />}
      {form16 && (
        <div className="overlay" onMouseDown={() => setForm16(false)}>
          <div className="modal small-modal" role="dialog" aria-label="Import Form 16" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") setForm16(false); }}>
            <h2 style={{ marginBottom: 10 }}>Import Form 16</h2>
            <UploadBox clientId={comp.client.id} ay={comp.ay} kind="FORM16" label="Browse…" hint="The certificate as a PDF. You check every figure before it goes into the computation."
                       onDone={(done) => nav(`/imports/${done[0].id}`)} />
            <div className="row" style={{ marginTop: 12, justifyContent: "flex-end" }}><button className="btn" onClick={() => setForm16(false)}>Close</button></div>
          </div>
        </div>
      )}
      {paying && <ChallanDrawer compId={id} pay={comp.pay} what={{ kind: paying }} onPaid={() => qc.invalidateQueries({ queryKey: key })}
                                onClose={() => { setPaying(null); scrollRef.current?.focus({ preventScroll: true }); }} />}
      {filing === "file" && <FilingDialog payload={payload} onClose={() => { setFiling(null); scrollRef.current?.focus({ preventScroll: true }); }}
                                          onFiled={() => { qc.invalidateQueries({ queryKey: key }); qc.invalidateQueries({ queryKey: ["computations"] }); qc.invalidateQueries({ queryKey: ["post-filing"] }); qc.invalidateQueries({ queryKey: ["alerts"] }); setFiling("after"); }} />}
      {filing === "after" && <AfterFilingDrawer compId={id} onClose={() => { setFiling(null); scrollRef.current?.focus({ preventScroll: true }); }}
                                                onChanged={() => { qc.invalidateQueries({ queryKey: key }); qc.invalidateQueries({ queryKey: ["post-filing"] }); qc.invalidateQueries({ queryKey: ["alerts"] }); }} />}
      {(tool === "search" || tool === "where") && <Finder compId={id} mode={tool} onMode={setTool} onGo={goTo} onClose={closeTool} />}
      {tool === "changes" && <ChangesDrawer compId={id} name={`${comp.client.name}, A.Y. ${comp.ay}`} onGo={(at) => { setTool(null); locate(at); }} onClose={closeTool} />}
      {tool === "option" && comp.regime_option && <OptionDialog payload={payload} onSheet={setPayload} onClose={closeTool} />}
      {tool === "settings" && (
        <div className="overlay" onMouseDown={closeTool}>
          <div className="drawer" role="dialog" aria-label="Settings of this return" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); closeTool(); } }}>
            <div className="drawer-head"><h2 className="grow">Settings of this return</h2><button className="btn ghost" autoFocus onClick={closeTool} aria-label="Close">✕</button></div>
            <div className="drawer-body stack">
              <p className="muted small" style={{ margin: 0 }}>A setting made here holds for this return only. For every return of the client set it on <Link to={`/clients/${comp.client.id}#settings`}>the client's page</Link>, for the firm under <Link to="/settings">Settings</Link>.</p>
              <SettingsTable scope="return" computation={id} locked={locked} onSheet={setPayload} />
            </div>
          </div>
        </div>
      )}
      {months && <MonthsDialog asked={months} onClose={() => { setMonths(null); scrollRef.current?.focus({ preventScroll: true }); }}
                               onSave={async (answer) => { setPayload(await api.fix(id, "different_months", { block_row_id: months.block_row_id, months: answer })); setMonths(null); scrollRef.current?.focus({ preventScroll: true }); }} />}
      {statement && <StatementDrawer compId={id} nodeKey={statement} onClose={() => { setStatement(null); scrollRef.current?.focus({ preventScroll: true }); }} />}
      {drawer && <ScheduleDrawer compId={id} target={drawer} onSheet={setPayload}
                                 onClose={() => { setDrawer(null); scrollRef.current?.focus({ preventScroll: true }); }} />}
    </div>
  );
}

type Tool = FindMode | "changes" | "settings" | "option";

/** Under the sheet: the rule behind the figure of the row the cursor is on, and what may be done with it. */
function RuleLine({ it }: { it: TreeItem | undefined }) {
  const name = it?.label.replace(/[\s:]+$/, "");
  const said = it && (it.closed || it.rule || it.more || it.help || it.overridden);
  return (
    <div className="rule-line" aria-live="polite">
      {!said ? <span className="muted">{it?.editable ? `${name}: a figure you enter` : it?.schedule_code && it.type !== "header" ? `${name}: comes from its schedule; Ctrl+Enter opens it` : "Click a figure, or move with Ctrl+↑↓, to see the rule behind it"}</span> : <>
        <b>{name}</b>
        {it.closed && <span>{it.unavailable}{it.note && ` ${it.note}.`}</span>}
        {it.rule && <span>{it.rule}.</span>}
        {it.overridden && <span className="typed-over-text">Computed {inr(it.computed, { abs: true })}; typed {inr(it.value, { abs: true })}. ✕ puts the computed figure back.</span>}
        {it.help && <span className="muted">{it.help}{/[.!?]$/.test(it.help) ? "" : "."}</span>}
        {it.more && <div className="more">{it.more}</div>}
      </>}
    </div>
  );
}

/** Whom the form is for, as it is printed on the form, and why another one than ITR-1 is recommended; then the settings that
 *  differ from the firm's, each with where it was set; and the tools for the whole sheet. */
function FormLine({ payload, onTool, onCarry }: { payload: SheetPayload; onTool: (t: Tool) => void; onCarry?: () => void }) {
  const c = payload.computation, choice = c.form_choice;
  const against = choice.chosen && choice.recommended !== c.itr_form;
  const other = c.settings.rows.filter((r) => r.differs), option = c.regime_option?.option;
  return (
    <div className="form-line">
      <div className="row tools">
        <button className="btn sm" title="Search this return (Ctrl+F)" onClick={() => onTool("search")}>Find <span className="kbd">Ctrl+F</span></button>
        <button className="btn sm" onClick={() => onTool("where")}>Where do I enter…</button>
        <button className="btn sm" onClick={() => onTool("changes")}>Changes</button>
        <button className="btn sm" onClick={() => onTool("settings")}>Settings</button>
        {c.regime_option && <button className="btn sm" onClick={() => onTool("option")}>Regime option</button>}
        {onCarry && <button className="btn sm" title="Lays out what goes into next year's return; nothing is written before you commit it" onClick={onCarry}>Carry forward…</button>}
      </div>
      {(other.length > 0 || option || c.settings.default_regime.differs) && <div className="row chips">
        {other.map((r) => <button key={r.key} className="badge warn chip" title={`The firm has: ${r.firm_value_label}`} onClick={() => onTool("settings")}>{r.label}: {r.value_label.toLowerCase()} · {r.scope_label}</button>)}
        {c.settings.default_regime.differs && <span className="badge" title="The regime was changed on this return. By default it would be this one">Default: {c.settings.default_regime.label} · {c.settings.default_regime.scope_label}</span>}
        {option && <button className="badge indigo chip" onClick={() => onTool("option")}>{option.regime_label}, Form {option.form}{option.exercised_on && ` of ${dmy(option.exercised_on)}`} · A.Y. {option.from_ay}{option.state === "withdrawn" ? `, withdrawn A.Y. ${option.withdrawn_ay}` : option.final ? ", cannot be withdrawn" : ""}</button>}
      </div>}
      <div><b>{c.itr_form}</b>{c.scope_line && <> · {c.scope_line}</>}</div>
      {against && <div className="info-error small">{choice.recommended} is recommended{choice.reasons.length > 0 && <>: {choice.reasons.join(" ")}</>}</div>}
      {!against && choice.reasons.length > 0 && <details><summary className="small muted">Why {c.itr_form}</summary><ul className="small muted">{choice.reasons.map((r) => <li key={r}>{r}</li>)}</ul></details>}
    </div>
  );
}

function SheetHeader({ payload, onSheet }: { payload: SheetPayload; onSheet: (p: SheetPayload) => void }) {
  const c = payload.computation;
  const [err, setErr] = useState("");
  const patch = async (data: Parameters<typeof api.patchComputation>[1]) => {
    setErr("");
    try { onSheet(await api.patchComputation(c.id, data)); } catch (e) { setErr(errorText(e)); }
  };
  return (
    <div className="sheet-head">
      <div>
        <div className="who"><Link to={`/clients/${c.client.id}`} style={{ textDecoration: "none" }}>{c.client.name}</Link></div>
        <div className="muted small">{c.client.pan} · AY {c.ay} · {c.assessee_status === "INDIVIDUAL" ? AGE_BAND[c.client.age_band] : c.status_label} · {RESIDENCE[c.client.residential_status]}{c.employer_regime && <> · Payroll used: <b>{regimeLabel(c.employer_regime)}</b></>}</div>
      </div>
      <label className="field"><span>Filing regime</span>
        <select className="select" value={c.filing_regime} disabled={c.locked || c.regimes.length < 2} onChange={(e) => patch({ filing_regime: e.target.value })}>
          {c.regimes.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
        </select>
      </label>
      <label className="field"><span>Return form</span>
        <select className="select" name="itr_form" value={c.itr_form} disabled={c.locked} onChange={(e) => patch({ itr_form: e.target.value === c.form_choice.recommended ? "" : e.target.value })}>
          {c.form_choice.options.map((o) => <option key={o.code} value={o.code}>{o.code}{o.title && ` ${o.title}`}{o.recommended ? " (recommended)" : ""}</option>)}
        </select>
      </label>
      <label className="field" title="Expected filing date, for interest u/s 234A. Blank: worked out as if filed today"><span>{!c.expected_filing_date && c.status !== "filed" ? "Filing date (blank: today)" : "Expected filing date (234A)"}</span>
        <input className="input" name="expected_filing_date" type="date" value={c.expected_filing_date ?? ""} disabled={c.locked}
               onChange={(e) => patch({ expected_filing_date: e.target.value || null })} />
      </label>
      <label className="field"><span>Return filed u/s</span>
        <select className="select" name="filing_section" style={{ width: 196 }} title={c.filing_section_label} value={c.filing_section} disabled={c.locked} onChange={(e) => patch({ filing_section: e.target.value })}>
          {(c.locked ? [{ code: c.filing_section, label: c.filing_section_label }] : c.sections).map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}
        </select>
      </label>
      {(c.original_ack_no || c.original_filing_date || !["139(1)", "139(4)"].includes(c.filing_section)) && c.filing_section !== "DISCARDED" && <>
        <label className="field"><span>Original ack. no.</span>
          <input className="input" name="original_ack_no" key={c.original_ack_no} inputMode="numeric" style={{ width: 150 }} defaultValue={c.original_ack_no} disabled={c.locked}
                 onBlur={(e) => e.target.value !== c.original_ack_no && patch({ original_ack_no: e.target.value })} />
        </label>
        <label className="field"><span>Original filed on</span>
          <input className="input" name="original_filing_date" type="date" value={c.original_filing_date ?? ""} disabled={c.locked}
                 onChange={(e) => patch({ original_filing_date: e.target.value || null })} />
        </label>
      </>}
      <Link className="btn" to={`/computations/${c.id}/info`}>ITR Info</Link>
      {c.item_sheet && <Link className="btn" to={`/computations/${c.id}/items`}>New sheet</Link>}
      <div className="totals">
        <div><span>Total income</span> <b className="num">{inr(payload.totals.total_income)}</b></div>
        <div><span>{Number(payload.totals.balance_payable ?? 0) < 0 ? "Refund due" : "Tax payable"}</span>{" "}
          <b className="num">{inr(payload.totals.balance_payable, { abs: true })}</b></div>
      </div>
      <span className={`badge cap ${c.status === "approved" ? "ok" : c.status === "review" ? "warn" : c.status === "filed" ? "indigo" : ""}`}>{c.status}</span>
      {(c.status === "filed" || c.supersedes_id) && (
        <div className="small muted" style={{ width: "100%" }}>
          {c.status === "filed" && <>Filed on <b>{dmy(c.filed_on)}</b>{c.ack_no && <> · acknowledgement no. <b>{c.ack_no}</b></>}. A filed return cannot be changed. </>}
          {c.supersedes_id && <Link to={`/computations/${c.supersedes_id}`}>Open the earlier return</Link>}
          {c.supersedes_id && c.superseded_by_id && " · "}
          {c.superseded_by_id && <Link to={`/computations/${c.superseded_by_id}`}>Open the later return</Link>}
        </div>
      )}
      {err && <div className="alert err" style={{ width: "100%" }}>{err}</div>}
    </div>
  );
}

function StatusButtons({ payload, canApprove, onSheet, onError, onFile, onAfter }: {
  payload: SheetPayload; canApprove: boolean; onSheet: (p: SheetPayload) => void; onError: (m: string) => void; onFile: () => void; onAfter: () => void;
}) {
  const c = payload.computation;
  const nav = useNavigate();
  const qc = useQueryClient();
  const [open, setOpen] = useState<{ code: string; message: string }[] | null>(null); // the warnings an approval would leave open
  const go = async (status: string, seen = false) => {
    try { onSheet(await api.changeStatus(c.id, status, seen)); onError(""); setOpen(null); } catch (e) {
      if (e instanceof ApiError && e.code === "open_warnings") setOpen(e.body.warnings as { code: string; message: string }[]);
      else { setOpen(null); onError(errorText(e)); }
    }
  };
  const next = async (s: Choice) => {
    const what = s.code === "DISCARDED" ? "Record that this return was discarded? A fresh return can be started after that."
      : `Start a new return: ${s.label}? It begins as a copy of this one; the filed return stays as it is.`;
    if (!confirm(what)) return;
    try {
      const p = await api.nextReturn(c.id, s.code);
      qc.setQueryData(["sheet", p.computation.id], p);
      qc.invalidateQueries({ queryKey: ["computations"] });
      nav(`/computations/${p.computation.id}`);
    } catch (e) { onError(errorText(e)); }
  };
  return (
    <span className="row">
      {c.status === "filed" && c.filing_section !== "DISCARDED" && <button className="btn sm primary" onClick={onAfter}>After filing…</button>}
      {c.next_sections.length > 0 && (
        <select className="select" style={{ width: 180 }} aria-label="Correct this return" value="" onChange={(e) => {
          const s = c.next_sections.find((x) => x.code === e.target.value);
          if (s) next(s);
        }}>
          <option value="">{c.filing_section === "DISCARDED" ? "File a fresh return…" : "Correct this return…"}</option>
          {c.next_sections.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}
        </select>
      )}
      {c.status === "draft" && <button className="btn sm" onClick={() => go("review")}>Send for review</button>}
      {c.status === "review" && <>
        <button className="btn sm" onClick={() => go("draft")}>Back to draft</button>
        {canApprove && <button className="btn sm teal" onClick={() => go("approved")}>Approve</button>}
      </>}
      {c.status === "approved" && <>
        <button className="btn sm" onClick={() => go("draft")}>Reopen</button>
        <button className="btn sm primary" onClick={onFile}>File the return…</button>
      </>}
      {open && (
        <div className="overlay" onMouseDown={() => setOpen(null)}>
          <div className="modal small-modal" role="dialog" aria-label="Approve with open warnings" onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape") setOpen(null); }}>
            <h2 style={{ marginBottom: 8 }}>{open.length === 1 ? "One warning is" : `${open.length} warnings are`} still open</h2>
            <ul className="open-warnings">{open.map((w, i) => <li key={i}>{w.message}</li>)}</ul>
            <p className="muted small">The log keeps that you approved with these open.</p>
            <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" autoFocus onClick={() => setOpen(null)}>Look at them first</button>
              <button className="btn teal" onClick={() => go("approved", true)}>Approve all the same</button></div>
          </div>
        </div>
      )}
    </span>
  );
}

function SheetRow({ f, focused, collapsed, editing, pending, menu, onCloseMenu, onOpenMenu, onPick, onEditText, onClick, onDouble, onToggle, onDots, onDelete, action }: {
  f: Flat; focused: boolean; collapsed: boolean; editing: string | null; pending: string | undefined;
  menu: string | null; onCloseMenu: () => void; onOpenMenu: () => void; onPick: (o: PickerOption) => void;
  onEditText: (t: string) => void; onClick: () => void; onDouble: () => void; onToggle: () => void; onDots: () => void; onDelete?: () => void;
  /** a button on the row itself: Import Form 16, Pay this */
  action?: { label: string; run: () => void };
}) {
  const it = f.item;
  const said = [...(it.said?.errors ?? []).map((text) => ({ text, cls: "said bad" })), ...(it.said?.notes ?? []).map((text) => ({ text, cls: "said" }))];
  const classes = [it.style, focused && "focus", it.tint && it.value && Number(it.value) !== 0 && "tint", it.error && "error",
    it.type === "picker" && "picker-row", it.unavailable && "na", ((it.type === "header" && it.note) || said.length > 0) && "explained"].filter(Boolean).join(" ");
  const shownValue = pending !== undefined ? pending : it.value;
  const cols = [1, 2, 3].map((c) => (c === it.edit_col ? pending ?? it.inner : it.col === c || it.mirror_col === c ? (it.edit_col ? it.value : shownValue) : null));
  const label = it.type === "picker" ? "Select from the list… (Enter or type)" :
    it.type === "add_block" ? `+ ${it.label}` : it.label;

  return (
    <tr className={classes} data-id={it.id} onMouseDown={onClick} onDoubleClick={it.type === "picker" ? undefined : onDouble}
        onClick={it.type === "picker" && menu === null ? onOpenMenu : undefined}>
      <td className="part">
        <div className="part-inner" title={[it.closed && it.unavailable, it.rule, it.help, it.error, it.note].filter(Boolean).join("\n") || undefined}>
          <span className="tree-gutter">{f.guides.map((g, i) => <span key={i} className={g} />)}</span>
          {f.hasKids ? <button className="twisty" tabIndex={-1} onMouseDown={(e) => { e.stopPropagation(); onToggle(); }}>{collapsed ? "▶" : "▼"}</button>
            : <span style={{ width: f.guides.length ? 2 : 16 }} />}
          <span className="part-text">{label}{it.inline ? <span className="muted"> {it.inline}</span> : null}</span>
          {action && <button className="btn sm row-action" onMouseDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()} onClick={action.run}>{action.label}</button>}
          {it.unavailable && <span className="note">{it.closed ? it.unavailable : "not in this version"}{it.closed && it.note && <b> {it.note}.</b>}</span>}
          {it.more && <span className="more-mark" title={it.more} aria-label={`About ${it.label}`}>?</span>}
          {it.note && !it.closed && <span className={`note${it.overridden ? " typed-over-text" : ""}`}>{it.note}</span>}
          {it.reviewed && <span className="badge ok" title="Reviewed">✓</span>}
          {it.document_required === "mandatory" && !it.has_document && it.row_id && <span className="badge warn" title="Document required">doc</span>}
          {it.has_document && <span className="badge teal" title="Document attached">📎</span>}
          {it.issue_count !== undefined && it.issue_count > 0 && <span className="badge warn">{it.issue_count}</span>}
          {it.document_count !== undefined && <span className="badge">{it.document_count}</span>}
          {said.map((s) => <span key={s.text} className={s.cls}>{s.text}</span>)}
          {menu !== null && <PickerMenu options={it.options ?? []} size={it.list_size} initial={menu} onPick={onPick} onClose={onCloseMenu} />}
        </div>
      </td>
      <td className="act">
        <span className="act-dots">{(it.schedule_code && it.type !== "header") || it.type === "block" ? (
          <button className="dots" tabIndex={-1} title="Open the schedule (Ctrl+Enter or F11)" onMouseDown={(e) => { e.stopPropagation(); onClick(); onDots(); }}>…</button>
        ) : null}</span>
        {onDelete && <button className="del" tabIndex={-1} title={it.overridden ? `Put back the computed figure ${inr(it.computed, { abs: true })}` : "Delete this row (Ctrl+Del)"}
                             aria-label={it.overridden ? `Put back the computed figure of ${it.label}` : `Delete ${it.label}`}
                             onMouseDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()} onClick={onDelete}>✕</button>}
      </td>
      {cols.map((v, i) => {
        const isEditCell = editing !== null && typedIn(it) === i + 1;
        return (
          <td key={i} className={`amt num${canType(it) && typedIn(it) === i + 1 ? " editable" : ""}${v ? " filled" : ""}${it.overridden && v ? " typed-over" : ""}`}
              title={it.overridden && v ? `Typed over. Computed ${inr(it.computed, { abs: true })}` : undefined}>
            {isEditCell ? (
              <input className="cell-edit" autoFocus value={editing} onChange={(e) => onEditText(e.target.value)}
                     onFocus={(e) => e.target.setSelectionRange(e.target.value.length, e.target.value.length)} />
            ) : v !== null && v !== undefined && v !== "" ? inr(v, { abs: it.show_abs }) :
              (it.editable && typedIn(it) === i + 1 && focused ? <span className="cell-hint">type</span> : null)}
          </td>
        );
      })}
      <td className="src">{it.source ? <span className={`badge${it.overridden ? " warn" : ""}`}>{SOURCE_LABEL[it.source] ?? it.source}</span> : null}</td>
    </tr>
  );
}
