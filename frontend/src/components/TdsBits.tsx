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

const TONE: Record<string, string> = { DRAFT: "", REVIEW: "warn", READY: "indigo", FILED: "teal", ACCEPTED: "ok", PROCESSED: "ok", REJECTED: "err", DEFAULTS: "err", CORRECTED: "" };
export const Status = ({ code, label }: { code: string; label: string }) => <span className={`badge ${TONE[code] ?? ""}`} data-status={code}>{label}</span>;

/** What was wrong with the rows that were sent: by their place, or once for all. */
export function rowErrors(x: unknown): { all: string; rows: Record<string, { message: string; code: string; [more: string]: unknown }> } {
  const rows = x instanceof ApiError && x.code === "rows" ? (x.body.rows as Record<string, { message: string; code: string }>) : {};
  return { all: errorText(x), rows };
}
