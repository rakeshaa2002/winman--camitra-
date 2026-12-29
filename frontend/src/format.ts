// Indian number formatting (12,34,567.50). Display only: values arrive as decimal strings and are never summed here.

export function inr(value: string | null | undefined, opts: { paise?: boolean; abs?: boolean } = {}): string {
  if (value === null || value === undefined || value === "") return "";
  let s = String(value).trim();
  let neg = s.startsWith("-");
  if (neg) s = s.slice(1);
  if (opts.abs) neg = false;
  let [int, frac = ""] = s.split(".");
  int = int.replace(/^0+(?=\d)/, "");
  const last3 = int.slice(-3);
  const rest = int.slice(0, -3);
  const grouped = rest ? `${rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",")},${last3}` : last3;
  const showPaise = opts.paise ?? /[1-9]/.test(frac);
  const out = showPaise ? `${grouped}.${(frac + "00").slice(0, 2)}` : grouped;
  return neg ? `-${out}` : out;
}

/** Accepts what people type or paste: "12,34,567", "₹ 1,000.50", "(2,500)", "1.5L" is NOT guessed. */
export function parseTyped(text: string): string | null {
  const t = text.trim().replace(/₹|Rs\.?|INR/gi, "").replace(/,/g, "").replace(/\s/g, "");
  if (t === "" || t === "-") return null;
  const m = /^\((\d+(\.\d+)?)\)$/.exec(t);
  return m ? `-${m[1]}` : t;
}

export const AGE_BAND: Record<string, string> = {
  general: "Below 60", senior: "Senior citizen (60-79)", super_senior: "Super senior (80+)",
};

export const SOURCE_LABEL: Record<string, string> = {
  SEVERAL: "Several", F16: "Form 16", AIS: "AIS", "26AS": "26AS", BOOKS: "Books", MANUAL: "Manual", CHLN: "Challan", PY: "Last year", AUTO: "Auto",
};

export function regimeLabel(r: string | null | undefined) {
  return r === "old" ? "Old regime" : r === "new" ? "New regime (115BAC)" : r || "Not known";
}

export const RESIDENCE: Record<string, string> = { resident: "Resident", rnor: "RNOR", non_resident: "Non-resident" };

/** "2026-07-20" as 20-07-2026 */
export function dmy(iso: string | null | undefined) {
  return iso ? iso.slice(0, 10).split("-").reverse().join("-") : "";
}

/** Today as the date inputs want it. */
export function today() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

/** "2026-12-23T09:41:12Z" as 23-12-2026 15:11, in the time of this computer */
export function dmyTime(iso: string) {
  const d = new Date(iso), two = (n: number) => String(n).padStart(2, "0");
  return `${two(d.getDate())}-${two(d.getMonth() + 1)}-${d.getFullYear()} ${two(d.getHours())}:${two(d.getMinutes())}`;
}

/** The section beside a name, unless the name says it already ("Deduction u/s 80D" needs no second "80D"). */
export function sectionBeside(label: string, section: string | undefined | null) {
  return section && !label.toLowerCase().includes(section.toLowerCase()) ? section : "";
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** A value of a row in words for people: amounts with their separators, everything else as it is. */
export const figure = (v: string, none = "-") => (/^-?\d+(\.\d+)?$/.test(v) ? inr(v) : v || none);

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-04-01" as 01-Apr-2026, the way the tables of a GST return write a day. */
export function dayText(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(iso ?? "");
  return m ? `${m[3]}-${MONTHS[Number(m[2]) - 1]}-${m[1]}` : "";
}

/** A day as people type it: 1-4-2026, 01/04/26, 1 Apr 2026, 010426, or only 1-4: then of the year that ends with `last`. Nothing: not a day. */
export function readDay(text: string, last = ""): string | null {
  const t = text.trim().toLowerCase();
  let d = 0, m = 0, y = 0;
  const iso = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(t), all = /^(\d\d)(\d\d)(\d\d|\d{4})$/.exec(t), some = /^(\d{1,2})[\s./-]+(\d{1,2}|[a-z]{3,9})(?:[\s./-]+(\d{4}|\d\d))?$/.exec(t);
  if (iso) [y, m, d] = iso.slice(1).map(Number);
  else if (all) [d, m, y] = all.slice(1).map(Number);
  else if (some) {
    d = Number(some[1]); y = Number(some[3] ?? 0);
    m = /^\d/.test(some[2]) ? Number(some[2]) : MONTHS.findIndex((x) => some[2].startsWith(x.toLowerCase())) + 1;
    if (!some[3]) { const [ly, lm] = (last || today()).split("-").map(Number); y = m > lm ? ly - 1 : ly; }
  } else return null;
  if (y < 100) y += 2000;
  const on = new Date(Date.UTC(y, m - 1, d));
  if (m < 1 || on.getUTCMonth() !== m - 1 || on.getUTCDate() !== d) return null;
  return on.toISOString().slice(0, 10);
}
