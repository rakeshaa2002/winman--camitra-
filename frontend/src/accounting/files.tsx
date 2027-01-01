// Import and export windows, the same everywhere.
import { openForm } from "../api";
import type { Here, ListData } from "./api";
import { WinForm } from "./run";
import type { ViewState } from "./List";
import { closeWin, openWin, say, toast, why } from "./ui";

export function exportWindow(here: Here, page: string, what: string, d: ListData, at: ViewState) {
  const view = what === "Export Current View";
  const id = openWin(what, <WinForm cancel={() => closeWin(id)} spec={{ do: "", title: what, yes: "Export", note: view ? `The ${d.n} records of "${d.view}"${at.q ? `, with "${at.q}"` : ""}, with the columns shown.` : `All fields of ${d.title}.`, fields: [
    ...(view ? [] : [{ key: "from", l: "From", k: "date", v: "", help: "Leave both dates empty for all records." }, { key: "to", l: "To", k: "date", v: "" }]),
    { key: "decimals", l: "Decimal format", k: "list", v: "1234567.89", text: "1234567.89", opts: ["1234567.89", "1,234,567.89", "12,34,567.89"] },
    { key: "as", l: "Export as", k: "seg", v: "XLSX", opts: ["XLSX", "XLS", "CSV", "PDF"] },
    { key: "password", l: "Password for the file", k: "secret", v: "", help: "For XLSX and PDF. It is not kept anywhere, so note it down." },
  ] }} send={async (v) => {
    const f = new FormData();
    f.append("o", JSON.stringify({ ...v, page, view: view ? { ...at } : null }));
    try { await openForm(`/accounting/${here.client}/export`, f); closeWin(id); toast("The file is made"); } catch (e) { toast(why(e), true); }
  }} />, { w: 540 });
}
export function importWindow(_here: Here, _page: string, what: string) { say(what, "Not available yet. It comes with the last stage of this module."); }

export function tallyWindow(_here: Here) { say("Import from Tally", "Not available yet. It comes with the last stage of this module."); }
