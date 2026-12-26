// The words of a PDF and where they stand, for the server's Form 16 reader. The reader of PDFs (vendor/pdf-lib.js, supplied with the
// sheet) is loaded only when a file is chosen. A password is used here and nowhere kept or sent.
import libUrl from "./vendor/pdf-lib.js?url";

export type Page = { width: number; height: number; items: { s: string; x: number; y: number; w: number }[] };
type Text = { str?: string; transform: number[]; width: number };
type Lib = { getDocument: (o: object) => { promise: Promise<{ numPages: number; getPage: (n: number) => Promise<{
  view: number[]; getViewport: (o: { scale: number }) => { width: number; height: number }; getTextContent: () => Promise<{ items: Text[] }> }> }> } };
declare global { interface Window { PdfLib?: Lib } }
let loading: Promise<Lib> | null = null;

function library(): Promise<Lib> {
  loading ??= new Promise<Lib>((ok, no) => {
    const s = document.createElement("script");
    s.src = libUrl;
    s.onload = () => (window.PdfLib ? ok(window.PdfLib) : no(new Error("The PDF reader did not load. Reload the page and try again.")));
    s.onerror = () => { loading = null; no(new Error("The PDF reader did not load. Check the connection and try again.")); };
    document.head.append(s);
  });
  return loading;
}

async function pages(lib: Lib, data: Uint8Array, password?: string): Promise<Page[]> { // as in the supplied form16-reader.js
  const doc = await lib.getDocument({ data, password, isEvalSupported: false, verbosity: 0 }).promise, out: Page[] = [];
  for (let n = 1; n <= doc.numPages; n++) {
    const p = await doc.getPage(n), v = p.getViewport({ scale: 1 }), t = await p.getTextContent();
    out.push({ width: v.width, height: v.height, items: t.items.filter((i) => i.str && Math.abs(i.transform[1]) < 0.01)
      .map((i) => ({ s: i.str!, x: i.transform[4] - (p.view[0] || 0), y: i.transform[5] - (p.view[1] || 0), w: i.width })) });
  }
  return out;
}

/** null: the person did not give the password. ask(wrong) asks for it. */
export async function readPdf(file: File, pan: string, born: string, ask: (wrong: boolean) => Promise<string | null>): Promise<Page[] | null> {
  const lib = await library(), bytes = await file.arrayBuffer(), dob = born.split("-").reverse().join(""), low = pan.toLowerCase();
  let tries: (string | undefined)[] = [undefined, ...new Set([pan, low, pan + dob, low + dob, dob].filter(Boolean))], wrong = false;
  for (;;) {
    for (const pw of tries) {
      try { return await pages(lib, new Uint8Array(bytes.slice(0)), pw); }
      catch (e) { if ((e as Error)?.name !== "PasswordException") throw new Error("This file could not be opened as a PDF."); }
    }
    const typed = await ask(wrong);
    if (typed === null) return null;
    tries = [typed];
    wrong = true;
  }
}
