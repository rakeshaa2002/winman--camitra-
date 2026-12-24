// Of a long table only the rows near the screen are drawn, the rest is empty space: with a thousand invoices each key would
// otherwise take half a second.
import { useEffect, useState } from "react";

export const LONG = 150; // rows: from how many a table is drawn in part
const PART = 40; // and in what steps

/** Gives the first and last row to draw and the height of one. */
export function useNear(table: React.RefObject<HTMLTableElement | null>, rows: number, startHeight = 29) {
  const [near, setNear] = useState({ from: 0, to: 2 * PART, height: startHeight });
  useEffect(() => {
    if (rows <= LONG) return;
    const look = () => {
      const t = table.current;
      if (!t) return;
      const top = t.tBodies[0].getBoundingClientRect().top, height = t.querySelector<HTMLElement>("tr.text-row")?.offsetHeight || startHeight;
      const from = Math.max(0, (Math.floor(-top / height / PART) - 1) * PART), to = (Math.ceil((window.innerHeight - top) / height / PART) + 1) * PART;
      setNear((n) => (n.from === from && n.to === to && n.height === height ? n : { from, to, height }));
    };
    look();
    document.addEventListener("scroll", look, true); // whichever part of the page it is that scrolls
    window.addEventListener("resize", look);
    return () => { document.removeEventListener("scroll", look, true); window.removeEventListener("resize", look); };
  }, [rows, rows > LONG]); // eslint-disable-line react-hooks/exhaustive-deps
  return near;
}

/** The rows to draw, with how many are skipped before each: [{ skip: 120 }, { row: 120 }, ...] */
export function nearRows(count: number, drawn: (i: number) => boolean): ({ row: number } | { skip: number; at: number })[] {
  const out: ({ row: number } | { skip: number; at: number })[] = [];
  for (let i = 0; i < count; i++) {
    if (drawn(i)) { out.push({ row: i }); continue; }
    const from = i;
    while (i + 1 < count && !drawn(i + 1)) i++;
    out.push({ skip: i - from + 1, at: from });
  }
  return out;
}
