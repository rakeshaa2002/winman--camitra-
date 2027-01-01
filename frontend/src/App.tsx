import { useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useRef } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, auth } from "./api";
import Login from "./pages/Login";
import Clients from "./pages/Clients";
import ClientPage from "./pages/ClientPage";
import Computations from "./pages/Computations";
import Sheet from "./pages/Sheet";
import ItemSheet from "./pages/ItemSheet";
import Imports from "./pages/Imports";
import ImportReview from "./pages/ImportReview";
import ItrInfo from "./pages/ItrInfo";
import PipelinePage from "./pages/PipelinePage";
import PostFiling from "./pages/PostFiling";
import ReferencePage from "./pages/ReferencePage";
import SettingsPage from "./pages/SettingsPage";
import Gst from "./pages/Gst";
import GstAnnualPipeline from "./pages/GstAnnualPipeline";
import GstTasks from "./pages/GstTasks";
import GstImport from "./pages/GstImport";
import GstMasters from "./pages/GstMasters";
import { GstComparison, GstOnlyIn2a } from "./pages/GstChecks";
import GstHome from "./pages/GstHome";
import GstIms from "./pages/GstIms";
import GstScreen from "./pages/GstScreen";
import Tds from "./pages/Tds";
import TdsImport from "./pages/TdsImport";
import TdsMany from "./pages/TdsMany";
import TdsRates from "./pages/TdsRates";
import TdsByPan from "./pages/TdsByPan";
import TdsCertList from "./pages/TdsCertList";
import TdsPanForm from "./pages/TdsPanForm";
import TdsStatus from "./pages/TdsStatus";
import TdsEmployee from "./pages/TdsEmployee";
import { TdsHome, TdsOfReturn, TdsOfTan } from "./pages/TdsWays";
import TdsWork from "./pages/TdsWork";
import TdsPay from "./pages/TdsPay";
import TdsTan from "./pages/TdsTan";
import TdsAudits, { TdsAuditPage } from "./pages/TdsAudit";
import TdsReports from "./pages/TdsReports";
import TdsTasks from "./pages/TdsTasks";
import { firm as tdsFirm } from "./tdsFirmApi";
import type { User } from "./types";

// the books of a client are a part of their own: loaded only when they are opened
const Firm = lazy(() => import("./accounting/Firm")), Books = lazy(() => import("./accounting/Books")), Shared = lazy(() => import("./accounting/Shared")), Invite = lazy(() => import("./accounting/Invite"));
const Portal = lazy(() => import("./accounting/Portal")), SetUp = lazy(() => import("./accounting/SetUp"));

export function useMe() {
  return useQuery<User>({ queryKey: ["me"], queryFn: api.me, enabled: !!auth.token, staleTime: 300_000 });
}

/** How many documents that were waited for have come in; looked up again every few minutes. */
function Waited() {
  const q = useQuery({ queryKey: ["portal-requests", "count"], queryFn: () => api.portalRequests(), refetchInterval: 180_000 });
  return q.data?.arrived ? <span className="nav-count" title={`${q.data.arrived} document(s) have arrived`}>{q.data.arrived}</span> : null;
}

/** What the department wants from us: demands, defect notices, returns not verified yet. */
function Alerts() {
  const q = useQuery({ queryKey: ["alerts"], queryFn: api.alerts, refetchInterval: 180_000 });
  return q.data?.length ? <span className="nav-count warn" title={q.data.map((a) => a.text).join("\n")}>{q.data.length}</span> : null;
}

/** Deposits, returns and certificates of TDS that are due soon or late, for this person. */
function TdsDue() {
  const q = useQuery({ queryKey: ["tds-reminders", false], queryFn: () => tdsFirm.reminders(), refetchInterval: 600_000, retry: false });
  return q.data?.rows.length ? <span className={`nav-count${q.data.late ? " warn" : ""}`} title={q.data.rows.slice(0, 5).map((r) => r.text).join("\n")}>{q.data.rows.length}</span> : null;
}

function Shell({ children }: { children: React.ReactNode }) {
  const me = useMe();
  const nav = useNavigate();
  const qc = useQueryClient();
  // on a small screen the menu is wider than the window: the page that is open stays in sight
  const menu = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  useEffect(() => { menu.current?.querySelector(".active")?.scrollIntoView({ block: "nearest", inline: "center" }); }, [pathname]);
  const logout = async () => {
    try { await api.logout(); } catch { /* token may already be gone */ }
    auth.set(null);
    qc.clear();
    nav("/login");
  };
  // a client, an auditor or timesheet staff: only the books they were added to
  const outside = me.data?.role === "outside";
  if (outside && !pathname.startsWith("/accounting")) return <Navigate to="/accounting" replace />;
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">₹</span>CA Mitra</div>
        <nav ref={menu}>
          {outside ? <NavLink to="/accounting">Accounting</NavLink> : <>
          <NavLink to="/computations">Computations</NavLink>
          <NavLink to="/clients">Clients</NavLink>
          <NavLink to="/gst">GST</NavLink>
          <NavLink to="/tds">TDS<TdsDue /></NavLink>
          <NavLink to="/accounting">Accounting</NavLink>
          <NavLink to="/pipeline">Pipeline</NavLink>
          <NavLink to="/imports">Imports<Waited /></NavLink>
          <NavLink to="/post-filing">After filing<Alerts /></NavLink>
          <NavLink to="/reference">Where to enter</NavLink>
          <NavLink to="/settings">Settings</NavLink>
          </>}
        </nav>
        <div className="user">
          {me.data && <span title={`${me.data.firm?.name ?? ""} · ${me.data.first_name || me.data.username} (${me.data.role})`}><span className="firm">{me.data.firm?.name} · </span>{me.data.first_name || me.data.username} ({me.data.role})</span>}
          <button onClick={logout}>Sign out</button>
        </div>
      </header>
      <main className="page">{children}</main>
    </div>
  );
}

/** The purchases are a table of the return now. What led to their page before leads there still. */
function ToPurchases() {
  const { id } = useParams(), p = new URLSearchParams(useLocation().search);
  p.set("table", p.get("only") || (p.get("view") === "notes" ? "P_NOTES" : "P_B2B")); p.delete("only");
  return <Navigate to={`/gst/${id}?${p}`} replace />;
}

function Private({ children }: { children: React.ReactNode }) {
  if (!auth.token) return <Navigate to="/login" replace />;
  return <Shell>{children}</Shell>;
}

export default function App() {
  return (
    <Suspense fallback={null}><Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={<Navigate to="/computations" replace />} />
      <Route path="/computations" element={<Private><Computations /></Private>} />
      <Route path="/computations/:id" element={<Private><Sheet /></Private>} />
      <Route path="/computations/:id/items" element={<Private><ItemSheet /></Private>} />
      <Route path="/computations/:id/info" element={<Private><ItrInfo /></Private>} />
      <Route path="/pipeline" element={<Private><PipelinePage /></Private>} />
      <Route path="/reference" element={<Private><ReferencePage /></Private>} />
      <Route path="/settings" element={<Private><SettingsPage /></Private>} />
      <Route path="/post-filing" element={<Private><PostFiling /></Private>} />
      <Route path="/clients" element={<Private><Clients /></Private>} />
      <Route path="/clients/:id" element={<Private><ClientPage /></Private>} />
      <Route path="/accounting" element={<Private><Firm /></Private>} />
      <Route path="/accounting/new" element={<Private><SetUp /></Private>} />
      <Route path="/accounting/:client/*" element={auth.token ? <Books /> : <Navigate to="/login" replace />} />
      <Route path="/shared/:token" element={<Shared />} />
      <Route path="/portal/:token" element={<Portal />} />
      <Route path="/accounting/invite/:token" element={<Invite />} />
      <Route path="/gst" element={<Private><Gst /></Private>} />
      <Route path="/tds" element={<Private><TdsHome /></Private>} />
      <Route path="/tds/firm" element={<Private><Tds /></Private>} />
      <Route path="/tds/firm/:id" element={<Private><TdsTan /></Private>} />
      <Route path="/tds/:file/:form/:quarter/:screen" element={<Private><TdsWork /></Private>} />
      <Route path="/tds/tasks" element={<Private><TdsTasks /></Private>} />
      <Route path="/tds/reports" element={<Private><TdsReports /></Private>} />
      <Route path="/tds/audit" element={<Private><TdsAudits /></Private>} />
      <Route path="/tds/audit/:client/:fy" element={<Private><TdsAuditPage /></Private>} />
      <Route path="/tds/rates" element={<Private><TdsRates /></Private>} />
      <Route path="/tds/status" element={<Private><TdsStatus /></Private>} />
      <Route path="/tds/by-pan" element={<Private><TdsByPan /></Private>} />
      <Route path="/tds/by-pan/:id" element={<Private><TdsPanForm /></Private>} />
      <Route path="/tds/certificates" element={<Private><TdsCertList /></Private>} />
      <Route path="/tds/import" element={<Private><TdsMany /></Private>} />
      <Route path="/tds/imports/:id" element={<Private><TdsImport /></Private>} />
      <Route path="/tds/returns/:id/import" element={<Private><TdsOfReturn win="excel" /></Private>} />
      <Route path="/tds/returns/:id" element={<Private><TdsOfReturn /></Private>} />
      <Route path="/tds/returns/:id/salary/:who" element={<Private><TdsEmployee /></Private>} />
      <Route path="/tds/:id/payments" element={<Private><TdsPay /></Private>} />
      <Route path="/tds/:id" element={<Private><TdsOfTan /></Private>} />
      <Route path="/gst/annual" element={<Private><GstAnnualPipeline /></Private>} />
      <Route path="/gst/tasks" element={<Private><GstTasks /></Private>} />
      <Route path="/gst/masters/:clientId" element={<Private><GstMasters /></Private>} />
      <Route path="/gst/imports/:id" element={<Private><GstImport /></Private>} />
      <Route path="/gst/:id" element={<Private><GstScreen /></Private>} />
      <Route path="/gst/:id/home" element={<Private><GstHome /></Private>} />
      <Route path="/gst/:id/reconcile" element={<ToPurchases />} />
      <Route path="/gst/:id/ims" element={<Private><GstIms /></Private>} />
      <Route path="/gst/:id/comparison" element={<Private><GstComparison /></Private>} />
      <Route path="/gst/:id/only-in-2a" element={<Private><GstOnlyIn2a /></Private>} />
      <Route path="/imports" element={<Private><Imports /></Private>} />
      <Route path="/imports/:id" element={<Private><ImportReview /></Private>} />
      <Route path="*" element={<Navigate to="/computations" replace />} />
    </Routes></Suspense>
  );
}
