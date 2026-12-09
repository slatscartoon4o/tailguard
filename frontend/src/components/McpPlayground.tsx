// MCP Playground: the same engine, reachable as a tool by any MCP-capable agent. This view lists the
// four tools the stdio server exposes and lets the operator fire one over HTTP and watch the raw
// JSON come back — proof that the agent surface is real, not a diagram in a README.

import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { McpTool } from "../types";
import { CoinGeckoAttribution, Empty, ErrorBox, Spinner } from "./ui";

export default function McpPlayground({ presets }: { presets: import("../types").Presets | null }) {
  const [tools, setTools] = useState<McpTool[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [args, setArgs] = useState("{}");
  const [loading, setLoading] = useState(false);
  const [log, setLog] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .mcpTools()
      .then((r) => {
        setTools(r.tools);
        if (r.tools[0]) setActive(r.tools[0].name);
      })
      .catch((e) => setErr(String(e.message ?? e)));
  }, []);

  const activeTool = useMemo(() => tools.find((t) => t.name === active) ?? null, [tools, active]);

  // A sensible default argument set per tool, so the operator can hit Run without typing a mint.
  useEffect(() => {
    if (!active) return;
    let def: Record<string, unknown> = {};
    if (active === "scan_solana_longtail_radar") def = { kind: "trending", limit: 5 };
    else if (active === "audit_solana_token_grounded" || active === "evaluate_trade_guard")
      def = {
        mint: presets?.example_mints[0]?.mint ?? "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
        trade_size_usd: 1000,
        risk_profile: "balanced",
      };
    else if (active === "audit_solana_wallet_risk")
      def = { wallet_address: "WalletAddress1111111111111111111111111111111111", risk_profile: "balanced" };
    setArgs(JSON.stringify(def, null, 2));
  }, [active, presets]);

  const invoke = () => {
    if (!active) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(args);
    } catch {
      setErr("arguments are not valid JSON");
      return;
    }
    setErr(null);
    setLoading(true);
    setLog((l) => [...l, `→ ${active}(${JSON.stringify(parsed)})`]);
    api
      .mcpInvoke(active, parsed)
      .then((res) => {
        setLog((l) => [...l, JSON.stringify(res, null, 2)]);
      })
      .catch((e) => {
        setErr(String(e.message ?? e));
        setLog((l) => [...l, `✗ ${String(e.message ?? e)}`]);
      })
      .finally(() => setLoading(false));
  };

  return (
    <div className="mcp-view">
      <div className="mcp-layout">
        <aside>
          <div className="section-title">MCP tools</div>
          <div className="tool-list">
            {tools.map((t) => (
              <div
                key={t.name}
                className={`tool-item ${active === t.name ? "active" : ""}`}
                onClick={() => setActive(t.name)}
              >
                <div className="name">{t.name}</div>
                <div className="desc">{t.description}</div>
              </div>
            ))}
          </div>
          <div className="field-hint" style={{ marginTop: 14 }}>
            The same four tools are served over stdio by{" "}
            <code>python -m app.mcp_server</code> for any MCP client. This panel calls them over HTTP.
          </div>
        </aside>

        <main style={{ display: "flex", flexDirection: "column", gap: 14, minHeight: 0 }}>
          {!activeTool && !err && <Empty glyph="⌘">No tools loaded.</Empty>}
          {err && <ErrorBox message={err} />}
          {activeTool && (
            <>
              <div className="panel">
                <div className="section-title">{activeTool.name}</div>
                <div className="field-hint" style={{ marginBottom: 10 }}>
                  {activeTool.description}
                </div>
                <div className="field-group" style={{ marginBottom: 10 }}>
                  <label className="field-label">arguments (JSON)</label>
                  <textarea
                    className="field mono-input"
                    rows={6}
                    value={args}
                    onChange={(e) => setArgs(e.target.value)}
                  />
                </div>
                <button className="btn primary" onClick={invoke} disabled={loading}>
                  {loading ? <Spinner label="invoking…" /> : "Invoke tool"}
                </button>
              </div>

              <div className="panel" style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
                <div className="section-title">Console</div>
                <div className="event-console">
                  {log.length === 0 ? (
                    <span className="faint">Responses will stream here.</span>
                  ) : (
                    log.map((line, i) => (
                      <span key={i} className={line.startsWith("✗") ? "err" : line.startsWith("→") ? "ev" : ""}>
                        {line}
                        {"\n\n"}
                      </span>
                    ))
                  )}
                </div>
                <div style={{ marginTop: 10 }}>
                  <CoinGeckoAttribution compact />
                </div>
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
