// Which columns are needed at all: Yes or No for IGST, Cess and Reverse Charge, at one scope. The narrower scope holds.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { errorText } from "../format";
import { gst } from "../gstApi";
import type { SettingRow, Settings, SettingScope } from "../types";
import { SettingRows } from "./SettingsTable";

export default function GstSettings({ scope, client, ret, locked }: { scope: SettingScope; client?: number; ret?: number; locked?: boolean }) {
  const qc = useQueryClient();
  const of = { client, ret };
  const key = ["gst-settings", scope, client ?? ret ?? 0];
  const q = useQuery({ queryKey: key, queryFn: () => gst.settings(scope, of) });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  if (!q.data) return <div className={q.error ? "alert err" : "muted"}>{q.error ? errorText(q.error) : "Loading…"}</div>;
  const save = async (r: SettingRow, value: string | null) => {
    setBusy(r.key); setError("");
    try {
      const now = await gst.putSetting(scope, of, r, value);
      qc.invalidateQueries({ queryKey: ["gst-settings"] }); // the narrower scopes read this one
      qc.setQueryData<Settings>(key, now);
      qc.invalidateQueries({ queryKey: ["gst-screen"] });
    } catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  return <SettingRows data={q.data} can={q.data.can_change && !locked} busy={busy} error={error} onSave={save} />;
}
