// The end of a year: fourteen lines with Done or Open, closing the year, and turning it back. The server finds out what is done.
import { useQuery } from "@tanstack/react-query";
import type { PageProps } from "./Books";
import type { Answer } from "./api";
import { perform } from "./run";
import { Busy, Empty, Ic, pop, why } from "./ui";

interface Line { key: string; text: string; state: "done" | "open" | "no" | "hand"; word: string; said: string; go: string; hand: boolean }
interface Year {
  year: string; years: [string, string][]; rows: Line[]; why: string; can: boolean; partner: boolean; stock: boolean; net: string; who: string; to: string;
  closed: { on: string; by: string; docs: [string, string][] } | null;
}

export default function YearEnd({ here, query }: PageProps) {
  const q = useQuery({ queryKey: ["ac", here.client, "yearend", query.y ?? ""], queryFn: () => here.api.get<Year>("yearend", { y: query.y ?? "" }), placeholderData: (o) => o }), d = q.data;
  if (q.error) return <Empty t="The year end cannot be shown" p={why(q.error)} />;
  if (!d) return <Busy on />;
  const run = (name: string, key = "") => perform(here, (v, ok, token) => here.api.post<Answer>("yearend", { do: name, key, y: d.year, v, ok, token }));
  const mark = (e: HTMLElement, r: Line) => pop(e, [
    ...(r.state === "open" ? [...(r.hand ? [{ text: "Done", do: () => void run("done", r.key) }] : []), { text: "Not needed", do: () => void run("no", r.key) }] : [{ text: "Open again", do: () => void run("unmark", r.key) }]),
    ...(r.key === "stock" && d.stock ? [{ text: "Enter the closing stock", do: () => void run("stock") }] : [])]);
  const left = d.rows.filter((r) => r.state === "open" && r.key !== "lock").length;
  return (
    <>
      <Busy on={q.isFetching} />
      <div className="ph"><h1>Year End</h1>
        <button type="button" className="btn" aria-haspopup="menu" onClick={(e) => pop(e.currentTarget, d.years.map(([k, t]) => ({ text: t, on: k === d.year, do: () => here.go(`yearend?y=${k}`) })))}>{d.year} <Ic n="down" /></button>
        {d.closed ? <span className="chip g">Closed on {d.closed.on}</span> : left === 0 ? <span className="chip g">Ready to close</span> : <span className="chip a">{left === 1 ? "1 line is open" : `${left} lines are open`}</span>}
        <div className="grow" /><button type="button" className="btn" onClick={() => here.go(`final?y=${d.year}`)}>Final Accounts</button>
        {d.closed ? d.partner && <button type="button" className="btn" onClick={() => void run("back")}>Turn back</button>
          : <button type="button" className="btn main" disabled={!!d.why} title={d.why || undefined} onClick={() => void run("close")}>Close the year</button>}</div>
      <div className="pad" style={{ maxWidth: 980 }}>
        {!d.closed && d.why && <p className="note" style={{ marginTop: 0 }}>The year cannot be closed yet: {d.why}.</p>}
        {d.rows.map((r) => (
          <div className="todo yl" key={r.key}><span className={`chip ${r.state === "open" ? "a" : r.state === "no" ? "" : "g"}`}>{r.word}</span><span>{r.text}{r.said && <><br /><small>{r.said}</small></>}</span>
            {r.go && <a role="link" tabIndex={0} onClick={() => here.go(r.go)} onKeyDown={(e) => e.key === "Enter" && here.go(r.go)}>Open</a>}
            {!d.closed && r.key !== "lock" && r.state !== "done" && <button type="button" className="btn sm" aria-haspopup="menu" aria-label={`Mark: ${r.text}`} onClick={(e) => mark(e.currentTarget, r)}>Mark <Ic n="down" /></button>}</div>))}
        {d.closed ? <p className="note">Closed by {d.closed.by}. {d.closed.docs.length ? <>Entries: {d.closed.docs.map(([k, n], i) => <span key={k}>{i ? ", " : ""}<a role="link" tabIndex={0} onClick={() => here.go(`journals/${k}`)} onKeyDown={(e) => e.key === "Enter" && here.go(`journals/${k}`)}>{n}</a></span>)}. </> : "No entry was needed. "}The books are locked. Only the Partner can turn this back, with a reason.</p>
          : <p className="note">Net profit up to now {d.net}. Closing the year moves it to {d.who}, opens the next year with the same balances, and locks this year. Only the Partner can turn it back, with a reason.</p>}
      </div>
    </>
  );
}
