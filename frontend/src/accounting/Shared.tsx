// One document for the person who has its link. No login, and nothing else of the books.
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { HereContext, type Block, type Here } from "./api";
import "./accounting.css";
import { Blocks } from "./Blocks";
import { Body, type ReportData } from "./Reports";
import { Busy, Empty, Ic, why } from "./ui";

export default function Shared() {
  const { token = "" } = useParams();
  const q = useQuery({ queryKey: ["ac-shared", token], retry: false, queryFn: async () => { const r = await fetch(`/api/accounting/shared/${encodeURIComponent(token)}`), d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail ?? "This link does not work."); return d as { title: string; client: string; blocks?: Block[]; report?: ReportData }; } });
  useEffect(() => { if (q.data) document.title = `${q.data.title}, ${q.data.client}`; }, [q.data]);
  return (
    <HereContext.Provider value={{ go: () => undefined } as unknown as Here}>
      <div className="ac" style={{ minHeight: "100vh", background: "var(--bg)" }}>
        {q.error ? <Empty t="This document cannot be shown" p={why(q.error)} /> : !q.data ? <Busy on /> : <><div className="ph"><h1>{q.data.title}</h1><span className="grey">{q.data.client}</span><div className="grow" /><button type="button" className="btn" onClick={() => print()}><Ic n="print" />Print or save as PDF</button></div>{q.data.report ? <div className="pad"><div className="rep"><Body d={q.data.report} /></div></div> : <Blocks blocks={q.data.blocks ?? []} />}</>}
      </div>
    </HereContext.Provider>
  );
}
