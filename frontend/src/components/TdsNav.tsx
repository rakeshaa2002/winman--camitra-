// The Firm view of TDS and TCS: the pages that are about the whole firm, and the way back into the workspace.
import { Link, NavLink, useLocation } from "react-router-dom";

const PAGES: [string, string][] = [["/tds/firm", "Work"], ["/tds/firm?view=list", "TANs"], ["/tds/tasks", "Tasks"], ["/tds/status", "Filed returns"], ["/tds/certificates", "Certificates"], ["/tds/by-pan", "Forms by PAN"], ["/tds/reports", "Reports"], ["/tds/audit", "Tax audit"], ["/tds/rates", "Rates and dates"]];

export default function TdsNav() {
  const { pathname, search } = useLocation(), list = new URLSearchParams(search).get("view") === "list";
  const here = (to: string) => (to === "/tds/firm" ? pathname === "/tds/firm" && !list : to.startsWith("/tds/firm?") ? pathname === "/tds/firm" && list : pathname.startsWith(to));
  return <nav className="tabs tds-nav" aria-label="TDS and TCS">{PAGES.map(([to, label]) => <NavLink key={to} to={to} className={() => `tab${here(to) ? " on" : ""}`} aria-current={here(to) ? "page" : undefined}>{label}</NavLink>)}<Link className="btn sm primary" style={{ marginLeft: "auto", alignSelf: "center" }} to="/tds">Open TDS file</Link></nav>;
}
