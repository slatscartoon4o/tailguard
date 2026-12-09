// The shell: brand, tab navigation, and the wiring that lets a row in the radar open a full audit in
// the workbench, and any [E#] anywhere open the provenance drawer over whatever view is showing.
//
// The LIVE / INSTANT DEMO switch sets the whole app's posture. LIVE is the default: every view hits
// the wire and every receipt is stamped LIVE. INSTANT DEMO swaps the data source for labelled
// SNAPSHOT fixtures so a reviewer on a locked-down network sees the entire four-view product in
// about a second — with SNAPSHOT stamped on every panel so nothing pretends to be a live fetch.

import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { AuditReport, EvidenceReceipt, Health, Presets, RadarRow } from "./types";
import AgentWorkbench from "./components/AgentWorkbench";
import McpPlayground from "./components/McpPlayground";
import ProvenanceDrawer from "./components/ProvenanceDrawer";
import RadarView from "./components/RadarView";
import WalletGuardView from "./components/WalletGuardView";

type Tab = "radar" | "workbench" | "wallet" | "mcp";
type AppMode = "LIVE" | "DEMO";

const TABS: Array<{ key: Tab; label: string }> = [
  { key: "radar", label: "Long-Tail Radar" },
  { key: "workbench", label: "Agent Workbench" },
  { key: "wallet", label: "Wallet Risk Guard" },
  { key: "mcp", label: "MCP Playground" },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("radar");
  const [mode, setMode] = useState<AppMode>("LIVE");
  const [health, setHealth] = useState<Health | null>(null);
  const [presets, setPresets] = useState<Presets | null>(null);
  const [report, setReport] = useState<AuditReport | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [wallet, setWallet] = useState("");
  const [radarRows, setRadarRows] = useState<RadarRow[]>([]);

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
        {/* The posture switch. LIVE is the default; INSTANT DEMO labels everything SNAPSHOT. */}
        <div className="mode-switch" role="group" aria-label="Data mode">
          <button
            className={`mode-btn ${mode === "LIVE" ? "active live" : ""}`}
            onClick={() => setMode("LIVE")}
            title="Live network: every receipt is a real fetch"
          >
            LIVE
          </button>
          <button
            className={`mode-btn ${mode === "DEMO" ? "active demo" : ""}`}
            onClick={() => setMode("DEMO")}
            title="Instant demo from labelled SNAPSHOT fixtures — works with no network"
          >
            INSTANT DEMO
          </button>
        </div>
        {health ? (
          <>
            <span className="badge" title="CoinGecko API tier in use">
              cg · {health.coingecko_tier}
            </span>
            <span className="badge" title="Healthy proxy-pool nodes in the racing set">
              {health.proxy_pool_enabled ? `proxy · ${health.proxy_nodes} nodes` : "direct"}
            </span>
            <span className={`badge dot ${mode === "LIVE" ? "live" : "snapshot"}`}>{mode}</span>
          </>
        ) : (
          <span className="badge snapshot">backend offline?</span>
        )}
      </header>

      <div className="main">
        {tab === "radar" && (
          <RadarView
            presets={presets}
            mode={mode}
            onRows={setRadarRows}
            onAudit={onAuditFromRadar}
          />
        )}
        {tab === "workbench" && (
          <AgentWorkbench
            report={report}
            onReport={setReport}
            onOpenEvidence={openEvidence}
            presets={presets}
            radarRows={radarRows}
          />
        )}
        {tab === "wallet" && (
          <WalletGuardView wallet={wallet} onWallet={setWallet} mode={mode} presets={presets} />
        )}
        {tab === "mcp" && <McpPlayground presets={presets} />}
      </div>

      <ProvenanceDrawer receipt={drawerReceipt} onClose={() => setOpenId(null)} />
    </div>
  );
}
