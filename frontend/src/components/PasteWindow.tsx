// "Paste from Excel": the rows are copied in Excel and pasted here. Whether they replace what is in the table or come below
// it is chosen first, and it says what would be replaced.
import { useState } from "react";
import { cut } from "./CellGrid";

export default function PasteWindow({ what, columns, rows, add, onPaste, onClose }: { what: string; columns: string[]; /** how many there are now */ rows: number; add: boolean; onPaste: (lines: string[][], overwrite: boolean) => void; onClose: () => void }) {
  const [text, setText] = useState(""), [over, setOver] = useState(!add);
  const lines = text.trim() ? cut(text) : [];
  const headed = lines.length > 0 && lines[0].filter((h) => columns.some((c) => c.toLowerCase() === h.trim().toLowerCase())).length > 1, n = lines.length - Number(headed);
  return (
    <div className="overlay ask-over" onMouseDown={(e) => e.stopPropagation()}>
      <form className="modal stack paste-window" role="dialog" aria-label="Paste from Excel" style={{ gap: 12 }} onSubmit={(e) => { e.preventDefault(); if (n > 0) onPaste(lines, over); }}
            onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Escape" || e.key === "F12") { e.preventDefault(); onClose(); } }}>
        <h2>Paste from Excel: {what}</h2>
        <div>Copy the rows in Excel, click in the box and press <span className="kbd">Ctrl+V</span>.</div>
        <textarea className="input" name="rows" rows={7} autoFocus spellCheck={false} aria-label="The rows from Excel" value={text} onChange={(e) => setText(e.target.value)} />
        <div className="muted small">Columns, in this order, or with their names in the first line: {columns.join(" | ")}. A value that is not in a dropdown list is marked red and not saved.</div>
        <div className="row" role="radiogroup" aria-label="What happens to the rows that are there">
          <label><input type="radio" name="how" checked={over} onChange={() => setOver(true)} /> Overwrite{rows > 0 ? `: the ${rows} ${rows === 1 ? "entry" : "entries"} there now ${rows === 1 ? "is" : "are"} replaced. What the portal has stays` : ""}</label>
          <label><input type="radio" name="how" checked={!over} onChange={() => setOver(false)} /> Add to existing rows</label></div>
        <div className="row"><span className="muted small grow" role="status">{n > 0 ? `${n} row${n === 1 ? "" : "s"}${headed ? ", and a line with the names of the columns" : ""}` : ""}</span><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={n < 1}>{over && rows > 0 ? "Replace and paste" : "Paste"}</button></div>
      </form>
    </div>
  );
}
