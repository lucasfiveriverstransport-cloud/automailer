import { useCallback, useDeferredValue, useEffect, useMemo, useState } from "react";
import { Download, RefreshCw, Repeat } from "lucide-react";
import { BusyButton, Empty, PageHeader, Panel, SearchBox } from "../components/shared";
import { Button } from "../components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { useApp } from "../context";
import { api, errorText, fmt, label, plural, saveText, when } from "../lib/api";
import type { Campaign } from "../lib/types";

// "rate_request | Savannah, GA | Import…" reads better as a place with its details under it
function split(name: string) {
  const [first, ...rest] = name.split(" | ");
  if (!rest.length || !/^[\w-]+$/.test(first)) return { title: name, detail: "" };
  return { title: rest[0], detail: [label(first), ...rest.slice(1)].join(" · ") };
}

export default function HistoryPage({ active }: { active: boolean }) {
  const { st, toast, followUp } = useApp();
  const [campaigns, setCampaigns] = useState<Campaign[] | null>(null);
  const [find, setFind] = useState("");
  const q = useDeferredValue(find.trim().toLowerCase());
  const load = useCallback(async () => {
    try { setCampaigns((await api<{ campaigns: Campaign[] }>("/api/history")).campaigns); } catch (e) { toast(errorText(e), true); }
  }, [toast]);
  useEffect(() => { if (active) load(); }, [active, load]);  // fresh every time the page is opened
  const rows = useMemo(() => (campaigns || []).filter((c) => !q || c.campaign.toLowerCase().includes(q) || label(c.campaign).toLowerCase().includes(q)), [campaigns, q]);
  const sent = (campaigns || []).reduce((n, c) => n + c.sent, 0);

  return (
    <>
      <PageHeader title="History" sub="Every send so far, newest first.">
        <Button type="button" variant="ghost" onClick={load}><RefreshCw />Refresh</Button>
        <BusyButton variant="outline" busyText="Preparing…" onClick={async () => { const r = await api("/api/history/download"); saveText(r.filename, r.csv); }}>
          <Download />Download every email (Excel)
        </BusyButton>
      </PageHeader>
      <Panel flush id="historyBody" title={campaigns ? `${fmt(campaigns.length)} ${plural(campaigns.length, "send", "sends")}` : "Sends"}
        sub={campaigns ? `${fmt(sent)} emails sent in all.` : "Loading…"}
        actions={<SearchBox className="w-64" placeholder="Find a send" aria-label="Find a send" value={find} onChange={(e) => setFind(e.target.value)} />}>
        {campaigns && !rows.length && <Empty className="border-t">{q ? "No send matches." : "Nothing has been sent yet."}</Empty>}
        {rows.length > 0 && (
          <div className="border-t">
            <Table>
              <TableHeader>
                <TableRow><TableHead>Send</TableHead><TableHead className="text-right">Sent</TableHead><TableHead className="text-right">Failed</TableHead>
                  <TableHead>First email</TableHead><TableHead>Last email</TableHead><TableHead /></TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((c) => {
                  const s = split(c.campaign);
                  return (
                    <TableRow key={c.campaign}>
                      <TableCell title={c.campaign}><span className="block font-medium">{s.title}</span>
                        {s.detail && <span className="block text-[13px] wrap-anywhere text-muted-foreground">{s.detail}</span>}</TableCell>
                      <TableCell className="text-right tabular-nums">{fmt(c.sent)}</TableCell>
                      <TableCell className={c.failed ? "text-right font-medium text-destructive tabular-nums" : "text-right text-muted-foreground tabular-nums"}>{fmt(c.failed)}</TableCell>
                      <TableCell className="whitespace-nowrap text-muted-foreground tabular-nums">{when(c.first)}</TableCell>
                      <TableCell className="whitespace-nowrap text-muted-foreground tabular-nums">{when(c.last)}</TableCell>
                      <TableCell className="text-right">{c.sent > 0 && st && (
                        <Button type="button" variant="outline" size="sm" onClick={() => followUp(c.campaign)}><Repeat />Follow up</Button>)}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </Panel>
    </>
  );
}
