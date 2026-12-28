// The pages of TDS and TCS that are about the whole firm.
import { NavLink, useLocation } from "react-router-dom";

const PAGES: [string, string][] = [["/tds", "Work"], ["/tds?view=list", "TANs"], ["/tds/tasks", "Tasks"], ["/tds/status", "Filed returns"], ["/tds/certificates", "Certificates"], ["/tds/by-pan", "Forms by PAN"], ["/tds/reports", "Reports"], ["/tds/audit", "Tax audit"], ["/tds/rates", "Rates and dates"]];

export default function TdsNav() {
  const { pathname, search } = useLocation(), list = new URLSearchParams(search).get("view") === "list";
  const here = (to: string) => (to === "/tds" ? pathname === "/tds" && !list : to.startsWith("/tds?") ? pathname === "/tds" && list : pathname.startsWith(to));
  return <nav className="tabs tds-nav" aria-label="TDS and TCS">{PAGES.map(([to, label]) => <NavLink key={to} to={to} className={() => `tab${here(to) ? " on" : ""}`} aria-current={here(to) ? "page" : undefined}>{label}</NavLink>)}</nav>;
}
