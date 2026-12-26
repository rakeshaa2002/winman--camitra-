// The computation for the client on paper: name, return form and details on top, then two columns of amounts. The server sends the
// lines (apps/sheet/view.js, paper); nothing is worked out here.
import { createPortal } from "react-dom";
import { dmy } from "../format";
import type { ItemPayload } from "../itemsApi";

const RESIDENT: Record<string, string> = { r: "Resident", rnor: "Resident, not ordinarily", nr: "Non-resident" };

/** The browser offers the page's title as the name of the PDF. */
export function printComputation(p: ItemPayload) {
  const title = document.title;
  document.title = `${p.client.name} - Computation AY ${p.return.ay}`;
  window.addEventListener("afterprint", () => { document.title = title; }, { once: true });
  window.print();
}

export default function ComputationPaper({ p }: { p: ItemPayload }) {
  const person = p.return.who === "i" || p.return.who === "h", h = p.head;
  const details: [string, string][] = [["PAN", p.client.pan], ["Status", p.return.status], [p.return.who === "i" ? "Date of birth" : "Date of formation", dmy(p.client.born)], ["Assessment year", p.return.ay]];
  if (person) details.push(["Residential status", RESIDENT[p.client.residence]], ["Tax regime", h.regime === "old" ? "Old" : "New"]);
  if (h.opt) details.push(["Tax option", h.opt === "Normal" ? "Normal rate" : h.opt]);
  if (h.country) details.push(["Country", h.country]);
  details.push(["Filing date", h.filed ? dmy(h.filed) : "Not filed yet"], ["Due date", dmy(h.due)]);
  return createPortal(
    <div className="print-sheet paper">
      <header><div><h1>{p.client.name}</h1><p>Computation of total income and tax</p></div><b>{p.result.itr}</b></header>
      <dl>{details.map(([l, v]) => <div key={l}><dt>{l}</dt><dd>{v}</dd></div>)}</dl>
      <table>
        <thead><tr><th>Particulars</th><th>Amount (₹)</th><th>Total (₹)</th></tr></thead>
        <tbody>{p.paper.map((l, i) => (l.t === "head" || l.t === "note"
          ? <tr key={i} className={`p-${l.t}`}><td colSpan={3}>{l.label}</td></tr>
          : <tr key={i} className={`p-${l.t}`}><td>{l.label}{l.more && <small>{l.more}</small>}</td><td>{l.v}</td><td>{l.o}</td></tr>))}</tbody>
      </table>
    </div>, document.body);
}
