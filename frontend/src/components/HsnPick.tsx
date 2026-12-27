// The HSN (or SAC, for a service) is chosen from the list of the GST network: digits or words narrow it down. The search is
// done by the server, because the list has more than twenty thousand codes.
import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { gst } from "../gstApi";
import type { ListEntry } from "../gstApi";
import Combo from "./Combo";

export default function HsnPick({ text, service, onText, onPick, onLeave, name = "hsn_code", label, placeholder, autoFocus, className }: {
  text: string; /** only services, or only goods; not said: both */ service?: boolean; name?: string; label: string; placeholder?: string; autoFocus?: boolean; className?: string;
  onText: (t: string) => void; onPick: (code: string, said: string, service: boolean) => void; onLeave?: () => void;
}) {
  const [asked, setAsked] = useState<string | null>(null); // nothing is asked for until the field is used
  const [used, setUsed] = useState(false);
  useEffect(() => { if (!used) return; const t = setTimeout(() => setAsked(text.trim()), 200); return () => clearTimeout(t); }, [text, used]);
  const found = useQuery({ queryKey: ["gst-hsn", asked, service], queryFn: () => gst.hsn(asked!, service), enabled: asked !== null, staleTime: Infinity, placeholderData: keepPreviousData }).data;
  const entries: ListEntry[] = found?.rows ?? [];
  return (
    <span className="hsn-pick" onFocus={() => setUsed(true)}>
      <Combo searched name={name} label={label} className={className} text={text} entries={entries} placeholder={placeholder} autoFocus={autoFocus} onText={onText} onLeave={onLeave}
             onPick={(e) => onPick(String(e.value), e.label, !!e.is_service)} />
    </span>
  );
}
