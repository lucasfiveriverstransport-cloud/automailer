import { useCallback, useEffect, useState } from "react";
import { useApp } from "../context.js";
import { api, fmt, saveText } from "../lib.js";
import { BusyButton, PageHead } from "../components/ui.jsx";

const day = (ts) => ts.replace("T", " ").slice(0, 16);

export default function HistoryPage({ active }) {
  const { toast, followUp } = useApp();
  const [campaigns, setCampaigns] = useState(null);
  const load = useCallback(async () => {
    try { setCampaigns((await api("/api/history")).campaigns); } catch (e) { toast(e.message, true); }
  }, [toast]);
  useEffect(() => { if (active) load(); }, [active, load]);  // fresh every time the tab is opened

  return (
    <>
      <PageHead title="History" sub="Every send so far. Follow up on one with a click." />
      <div className="card">
        <div className="actions" style={{ justifyContent: "space-between", margin: "0 0 8px" }}>
          <h2 style={{ margin: 0 }}>What has been sent</h2>
          <button className="btn small" type="button" onClick={load}>Refresh</button>
        </div>
        <div id="historyBody">
          {campaigns && !campaigns.length && <p className="empty">Nothing has been sent yet.</p>}
          {campaigns && campaigns.length > 0 && (
            <div className="tablewrap">
              <table>
                <thead>
                  <tr><th>Campaign</th><th className="num">Sent</th><th className="num">Failed attempts</th>
                    <th>First email</th><th>Last email</th><th /></tr>
                </thead>
                <tbody>
                  {campaigns.map((c) => (
                    <tr key={c.campaign}>
                      <td>{c.campaign}</td><td className="num">{fmt(c.sent)}</td><td className="num">{fmt(c.failed)}</td>
                      <td>{day(c.first)}</td><td>{day(c.last)}</td>
                      <td>{c.sent > 0 && <button className="btn small" type="button" onClick={() => followUp(c.campaign)}>Follow up</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div className="actions">
          <BusyButton busyText="Preparing…" onClick={async () => { const r = await api("/api/history/download"); saveText(r.filename, r.csv); }}>
            ⬇ Download every email (opens in Excel)
          </BusyButton>
        </div>
        <p className="hint">Every single email sent or failed is recorded, with its time, campaign and result.</p>
      </div>
    </>
  );
}
