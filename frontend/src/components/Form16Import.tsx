// Import Form 16: choose the PDFs, answer what is asked (password, typed salary), then see everything that was read.
import { useEffect, useRef, useState } from "react";
import { errorText } from "../format";
import { itemsApi, type Form16Read, type ItemPayload } from "../itemsApi";
import { readPdf, type Page } from "../pdfText";

type Step = { at: "reading" } | { at: "password"; name: string; wrong: boolean; answer: (v: string | null) => void } | { at: "typed"; files: File[]; pages: Page[][]; bad: Bad[] } | { at: "done"; read: Form16Read; bad: Bad[] };
type Bad = { file: string; text: string };

export default function Form16Import({ p, files, onSheet, onClose }: { p: ItemPayload; files: File[]; onSheet: (p: ItemPayload) => void; onClose: () => void }) {
  const dlg = useRef<HTMLDialogElement>(null);
  const [step, setStep] = useState<Step>({ at: "reading" });
  const [pw, setPw] = useState("");
  const begun = useRef(false);
  const waiting = useRef<((v: string | null) => void) | null>(null);

  const send = async (list: File[], pages: Page[][], bad: Bad[], mode: string) => {
    setStep({ at: "reading" });
    try {
      const fresh = await itemsApi.form16(String(p.return.id), list, pages, mode);
      const all = [...bad, ...fresh.read.problems];
      if (fresh.read.typed) { setStep({ at: "typed", files: list, pages, bad }); return; }
      onSheet(fresh);
      setStep({ at: "done", read: fresh.read, bad: all });
    } catch (e) { setStep({ at: "done", read: { typed: false, problems: [], forms: [], filled: 0 }, bad: [...bad, { file: "", text: errorText(e) }] }); }
  };
  useEffect(() => {
    if (!dlg.current?.open) dlg.current?.showModal();
    if (begun.current) return;
    begun.current = true;
    (async () => {
      const good: File[] = [], pages: Page[][] = [], bad: Bad[] = [];
      for (const f of files) {
        try {
          const got = await readPdf(f, p.client.pan, p.client.born, (wrong) => new Promise((answer) => { waiting.current = answer; setPw(""); setStep({ at: "password", name: f.name, wrong, answer }); }));
          waiting.current = null;
          setStep({ at: "reading" });
          if (got) { good.push(f); pages.push(got); } else bad.push({ file: f.name, text: "Not opened, because no password was given." });
        } catch (e) { bad.push({ file: f.name, text: errorText(e) }); }
      }
      if (good.length) await send(good, pages, bad, ""); else setStep({ at: "done", read: { typed: false, problems: [], forms: [], filled: 0 }, bad });
    })();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const close = () => dlg.current?.close();
  const list = (title: string, x?: string[]) => !!x?.length && <><h3>{title}</h3><ul>{x.map((t) => <li key={t}>{t}</li>)}</ul></>;
  return (
    <dialog ref={dlg} aria-labelledby="f16-title" onCancel={(e) => { if (step.at === "reading") e.preventDefault(); }} onClose={() => { waiting.current?.(null); onClose(); }}>
      {step.at === "reading" && <h2 id="f16-title">Reading Form 16…</h2>}
      {step.at === "password" && <form onSubmit={(e) => { e.preventDefault(); if (pw) step.answer(pw); }}>
        <h2 id="f16-title">This PDF has a password</h2><p>{step.name}</p>{step.wrong && <p className="bad" role="alert">That password did not open it. Try again.</p>}
        <label>Password<input type="password" autoComplete="off" autoFocus value={pw} onChange={(e) => setPw(e.target.value)} /></label>
        <div className="acts"><button className="go">Open</button><button type="button" onClick={() => step.answer(null)}>Skip this file</button></div>
        <p>Many employers use the PAN, or the PAN with the date of birth. The password is not saved.</p></form>}
      {step.at === "typed" && <><h2 id="f16-title">Salary is already in this sheet</h2><p>What should happen to the typed salary and salary TDS?</p>
        <div className="acts"><button className="go" onClick={() => send(step.files, step.pages, step.bad, "replace")}>Replace with Form 16</button>
          <button onClick={() => send(step.files, step.pages, step.bad, "add")}>Keep, this is another employer</button><button onClick={close}>Cancel</button></div></>}
      {step.at === "done" && <>
        <h2 id="f16-title">{step.read.filled ? "Form 16 is filled in the sheet" : "Form 16 was not added"}</h2>
        {step.bad.map((b, i) => <p className="bad" key={i} role="alert">{b.file && `${b.file}: `}{b.text}</p>)}
        <div className="acts"><button className="go" onClick={close}>Done</button></div>
        {step.read.forms?.map((f, i) => <section key={i}><h3>{f.employer}</h3>
          {f.error ? <p className="bad">{f.error} Nothing was changed.</p> : <>
            <p>{f.added.length} rows are filled in the sheet: {f.added.join("; ")}.</p>
            {f.compare.length > 0 && <table><thead><tr><th>Check</th><th>Form 16</th><th>Sheet</th></tr></thead><tbody>{f.compare.map((c) => <tr key={c.label}><td>{c.label}</td><td>{c.form}</td><td className={c.same ? "" : "bad"}>{c.sheet}</td></tr>)}</tbody></table>}
            {list("Problems in the form", f.warnings)}{list("Not found in the PDF, type by hand if needed", f.missing)}{list("Please check", f.notes)}
            <Report rows={f.report} /></>}
        </section>)}</>}
    </dialog>
  );
}

const Report = ({ rows }: { rows: [string, string, string][] }) => <><h3>Everything read from the form: {rows.length} items</h3>
  <table><thead><tr><th>Part</th><th>Item</th><th>Value</th></tr></thead><tbody>{rows.map(([a, b, c], i) => <tr key={i}><td>{a}</td><td>{b}</td><td>{c}</td></tr>)}</tbody></table></>;

export function Form16Items({ form, onClose }: { form: ItemPayload["form16"][number]; onClose: () => void }) {
  const dlg = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (!dlg.current?.open) dlg.current?.showModal(); }, []);
  return <dialog ref={dlg} aria-labelledby="f16-items" onClose={onClose}><h2 id="f16-items">{form.employer}</h2><div className="acts"><button className="go" onClick={() => dlg.current?.close()}>Done</button></div><Report rows={form.report} /></dialog>;
}
