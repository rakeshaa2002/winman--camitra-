// Settings of the installation and of the firm. Those of a client are on the client's page, those of a return on its sheet:
// the narrower one holds.
import GstSettings from "../components/GstSettings";
import SettingsTable from "../components/SettingsTable";
import TdsDemo from "../components/TdsDemo";

export default function SettingsPage() {
  return (
    <div className="stack mid" style={{ gap: 14 }}>
      <h1>Settings</h1>
      <p className="muted" style={{ margin: 0 }}>A setting of a return comes before that of its client, the client's before the firm's, the firm's before the installation's. Where a client or a return differs from the firm, its sheet says so. Approved and filed returns keep the settings they were approved with.</p>
      <section className="card stack"><h2>The firm</h2><SettingsTable scope="firm" /></section>
      <TdsDemo />
      <section className="card stack"><h2>The installation</h2><SettingsTable scope="installation" /></section>
      <section className="card stack"><h2>GST returns: columns and reconciliation</h2><h3>The firm</h3><GstSettings scope="firm" /><h3 style={{ marginTop: 6 }}>The installation</h3><GstSettings scope="installation" /></section>
    </div>
  );
}
