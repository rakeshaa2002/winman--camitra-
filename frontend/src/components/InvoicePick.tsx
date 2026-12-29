// "Against Invoice No." of a credit or debit note: the invoices of the customer to choose from, those of earlier periods too.
// A number that is not kept here can be typed as well. The search is done by the server.
import { createContext, useContext, useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { dmy, inr } from "../format";
import { gst } from "../gstApi";
import type { InvoiceOf } from "../gstApi";
import Combo from "./Combo";

/** Which return and table the fields belong to. */
export const Where = createContext<{ ret: number; table: string } | null>(null);

/** The invoices a note can be about, narrowed down by what is typed. */
export function useInvoicesOf(asked: string, gstin: string, noteOn: string): InvoiceOf[] {
  const where = useContext(Where)!;
  return useQuery({ queryKey: ["gst-invoices-of", where.ret, where.table, gstin, noteOn, asked], queryFn: () => gst.invoicesOf(where.ret, where.table, gstin, noteOn, asked), staleTime: 0, gcTime: 0, placeholderData: keepPreviousData }).data?.rows ?? [];
}

export default function InvoicePick({ text, gstin, noteOn, onText, onPick, onLeave, name, label, placeholder, autoFocus }: {
  text: string; /** the customer of the note, if known */ gstin: string; noteOn: string; name: string; label: string; placeholder?: string; autoFocus?: boolean;
  onText: (t: string) => void; onPick: (e: InvoiceOf) => void; onLeave?: () => void;
}) {
  const where = useContext(Where)!;
  const [used, setUsed] = useState(false);
  const [asked, setAsked] = useState("");
  useEffect(() => { if (!used) return; const t = setTimeout(() => setAsked(text.trim()), 200); return () => clearTimeout(t); }, [text, used]);
  const found = useQuery({ queryKey: ["gst-invoices-of", where.ret, where.table, gstin, noteOn, asked], queryFn: () => gst.invoicesOf(where.ret, where.table, gstin, noteOn, asked), enabled: used, staleTime: 0, gcTime: 0, placeholderData: keepPreviousData }).data;
  const rows = found?.rows ?? [];
  return (
    <span className="hsn-pick" onFocus={() => setUsed(true)}>
      <Combo searched name={name} label={label} text={text} placeholder={placeholder} autoFocus={autoFocus} onText={onText} onLeave={onLeave}
             entries={rows.map((r, i) => ({ value: i, label: `${r.no}${r.name ? `, ${r.name}` : ""}`, note: `${dmy(r.date)}, Rs ${inr(r.value)}` }))} onPick={(e) => onPick(rows[Number(e.value)])} />
    </span>
  );
}
