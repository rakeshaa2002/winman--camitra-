// Small things every TDS screen uses.
import { useState } from "react";
import { ApiError } from "../api";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import type { Revealed } from "../tdsApi";

/** A PAN or TAN with all but its end hidden. Showing it in full is written down with the user's name. */
export function Masked({ number, what, id, can }: { number: string; what: Revealed; id: number; can?: boolean }) {
  const [full, setFull] = useState("");
  const [error, setError] = useState("");
  if (!number) return null;
  return (
    <span className="masked nowrap" title={error || undefined}>{full || number}{can && !full && <button type="button" className="link-btn small" title="Show the full number. It is noted who looked at it" onClick={async (e) => {
      e.stopPropagation();
      try { setFull((await tds.reveal(what, id)).number); } catch (x) { setError(errorText(x)); }
    }}>Show</button>}</span>
  );
}

export const Demo = () => <span className="badge warn" data-demo title="Made-up data, to look around with">Demo</span>;

/** Puts a value on the clipboard, as the portal wants it typed. value: the text, or what fetches it. */
export function Copy({ value, what }: { value: string | (() => Promise<string>); what: string }) {
  const [said, setSaid] = useState("");
  return <button type="button" className="copy-btn" aria-label={`Copy ${what}`} title={said && said !== "Copied" ? said : `Copy ${what}`} data-copied={said === "Copied" || undefined} onClick={async () => {
    try { await toClipboard(typeof value === "string" ? value : await value()); setSaid("Copied"); } catch (x) { setSaid(errorText(x)); }
    setTimeout(() => setSaid(""), 1800);
  }}>{said ? (said === "Copied" ? "Copied" : "Failed") : "Copy"}</button>;
}
async function toClipboard(text: string) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  // Over plain http in an office network the browser has no clipboard: the old way still works there.
  const box = document.createElement("textarea");
  box.value = text; box.style.position = "fixed"; box.style.opacity = "0";
  document.body.append(box); box.select();
  const done = document.execCommand("copy");
  box.remove();
  if (!done) throw new Error("The browser did not allow it. Type the value.");
}

const TONE: Record<string, string> = { DRAFT: "", REVIEW: "warn", READY: "indigo", FILED: "teal", ACCEPTED: "ok", PROCESSED: "ok", REJECTED: "err", DEFAULTS: "err", CORRECTED: "" };
export const Status = ({ code, label }: { code: string; label: string }) => <span className={`badge ${TONE[code] ?? ""}`} data-status={code}>{label}</span>;

/** What was wrong with the rows that were sent: by their place, or once for all. */
export function rowErrors(x: unknown): { all: string; rows: Record<string, { message: string; code: string; [more: string]: unknown }> } {
  const rows = x instanceof ApiError && x.code === "rows" ? (x.body.rows as Record<string, { message: string; code: string }>) : {};
  return { all: errorText(x), rows };
}
