// The ways into the TDS workspace: from the top bar, from a TAN, and from the addresses that led to a return before.
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { errorText } from "../format";
import { tds } from "../tdsApi";
import { pathOf, work, type WorkScreen } from "../tdsWorkApi";

const Wait = ({ error }: { error: unknown }) => <div className="tw-root tw-page"><div className="tw-stop">{error ? <><b>{errorText(error)}</b><div><Link to="/tds/firm">Firm view</Link></div></> : "Opening the file…"}</div></div>;

/** A click on TDS: where this person was last, or a New File. */
export function TdsHome() {
  const { search } = useLocation(), old = new URLSearchParams(search), firm = old.has("view") || old.has("show");
  const q = useQuery({ queryKey: ["tds-where"], queryFn: work.where, staleTime: 0, gcTime: 0, enabled: !firm, retry: false });
  if (firm) return <Navigate to={`/tds/firm${search}`} replace />;
  return q.data ? <Navigate to={pathOf({ file: String(q.data.file), form: q.data.form, quarter: String(q.data.quarter), screen: q.data.screen })} replace /> : <Wait error={q.error} />;
}

/** /tds/12?fy=2026-27: the file of this TAN and year. */
export function TdsOfTan() {
  const { id = "" } = useParams(), fy = useSearchParams()[0].get("fy") ?? "", there = /^\d+$/.test(id);
  const q = useQuery({ queryKey: ["tds-of-tan", id, fy], queryFn: async () => { const year = fy || (await tds.tan(Number(id))).fy, f = await work.ofTan(Number(id), year); return { ...f, year, form: (await work.where()).form }; }, staleTime: 0, gcTime: 0, enabled: there, retry: false });
  if (!there) return <Navigate to="/tds" replace />;
  return q.data ? <Navigate to={pathOf({ file: String(q.data.id), form: q.data.form, quarter: "1", screen: "deductor" })} replace /> : <Wait error={q.error} />;
}

const SCREEN: Record<string, WorkScreen> = { deductor: "deductor", payees: "deductee", challans: "challan", deductions: "deduction", salary: "salary" };
const WINDOW: Record<string, string> = { file: "ereturn", filing: "filing", certificates: "cert", defaults: "defaults", changes: "changes", check: "check" };

/** /tds/returns/7?tab=filing: the return in the workspace, with the window that was a tab. */
export function TdsOfReturn({ win }: { win?: string }) {
  const id = Number(useParams().id), at = useSearchParams()[0], here = useLocation(), tab = at.get("tab") ?? "", aim = (here.state as { aim?: { row: number } } | null)?.aim;
  const q = useQuery({ queryKey: ["tds-of-return", id], queryFn: () => work.ofReturn(id), staleTime: 0, gcTime: 0, retry: false });
  if (!q.data) return <Wait error={q.error} />;
  const more = new URLSearchParams(), open = win ?? WINDOW[tab];
  if (open) { more.set("win", open); if (tab === "check" && at.get("part")) more.set("part", at.get("part")!); }
  if (aim?.row) more.set("record", String(aim.row));
  return <Navigate to={`${pathOf({ file: String(q.data.file), form: q.data.form, quarter: String(q.data.quarter), screen: SCREEN[tab] ?? "deduction" })}${more.size ? `?${more}` : ""}`} replace />;
}
