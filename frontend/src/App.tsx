// The shell: brand, tab navigation, and the wiring that lets a row in the radar open a full audit in
// the workbench, and any [E#] anywhere open the provenance drawer over whatever view is showing.

import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { AuditReport, EvidenceReceipt, Health, Presets } from "./types";
import AgentWorkbench from "./components/AgentWorkbench";
import McpPlayground from "./components/McpPlayground";
import ProvenanceDrawer from "./components/ProvenanceDrawer";
import RadarView from "./components/RadarView";
import WalletGuardView from "./components/WalletGuardView";
import { DataModeBadge } from "./components/ui";

type Tab = "radar" | "workbench" | "wallet" | "mcp";

const TABS: Array<{ key: Tab; label: string }> = [
  { key: "radar", label: "Long-Tail Radar" },
  { key: "workbench", label: "Agent Workbench" },
  { key: "wallet", label: "Wallet Risk Guard" },
  { key: "mcp", label: "MCP Playground" },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("radar");
  const [health, setHealth] = useState<Health | null>(null);
  const [presets, setPresets] = useState<Presets | null>(null);
  const [report, setReport] = useState<AuditReport | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [wallet, setWallet] = useState("");

  useEffect(() => {
    api.healthz().then(setHealth).catch(() => setHealth(null));
    api.presets().then(setPresets).catch(() => setPresets(null));
  }, []);

  // The receipts available to the drawer come from whichever view produced them: the live report,
  // or (on the radar) the row's list source. Keep a lookup so [E#] resolves anywhere it is clicked.
  const receipts = useMemo(() => {
    const map = new Map<string, EvidenceReceipt>();
    if (report) for (const c of report.citations) map.set(c.id, c);
    return map;
  }, [report]);

  const openEvidence = (id: string) => setOpenId(id);

  const onAuditFromRadar = (rep: AuditReport) => {
    setReport(rep);
    setTab("workbench");
  };

  const drawerReceipt = openId ? receipts.get(openId) ?? null : null;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="mark">◤</span>
          TailGuard
          <span className="sub">grounded long-tail due diligence</span>
        </div>
        <nav className="tabs">
          {TABS.map((t) => (
            <button
              key={t.key}
              className={`tab ${tab === t.key ? "active" : ""}`}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </nav>
        <div className="spacer" />
        {health ? (
          <>
            <span className="badge" title="CoinGecko API tier in use">
              cg · {health.coingecko_tier}
            </span>
            <span className="badge" title="Healthy proxy-pool nodes in the racing set">
              {health.proxy_pool_enabled ? `proxy · ${health.proxy_nodes} nodes` : "direct"}
            </span>
            <DataModeBadge mode="LIVE" />
          </>
        ) : (
          <span className="badge snapshot">backend offline?</span>
        )}
      </header>

      <div className="main">
        {tab === "radar" && (
          <RadarView
            presets={presets}
            onAudit={onAuditFromRadar}
          />
        )}
        {tab === "workbench" && (
          <AgentWorkbench
            report={report}
            onReport={setReport}
            onOpenEvidence={openEvidence}
            presets={presets}
          />
        )}
        {tab === "wallet" && <WalletGuardView wallet={wallet} onWallet={setWallet} />}
        {tab === "mcp" && <McpPlayground presets={presets} />}
      </div>

      <ProvenanceDrawer receipt={drawerReceipt} onClose={() => setOpenId(null)} />
    </div>
  );
}
