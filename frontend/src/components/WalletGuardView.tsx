// Wallet Risk Guard: the portfolio lens. The question is not "is this one token bad" but "how much
// of what I hold is bad, and how much of it can I actually exit". A BLOCK on a dust position should
// not drown out a CAUTION on the position that is most of the wallet, so the roll-up is USD-weighted.

import { useEffect, useState } from "react";
import { api } from "../api";
import type { Presets, WalletAuditReport } from "../types";
import {
  CoinGeckoAttribution,
  DataModeBadge,
  Empty,
  ErrorBox,
  Spinner,
  addr,
  sevClass,
  shortMint,
  verdictAccent,
} from "./ui";

// A real, public Solana address (a busy exchange-side account) so "sample" fills a value that will
// actually resolve over live RPC. No ownership is claimed — the address is real, the scan is real,
// and whatever it holds is what comes back.
const SAMPLE_WALLET = "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9";

export default function WalletGuardView({
  wallet,
  onWallet,
  mode,
  presets,
}: {
  wallet: string;
  onWallet: (w: string) => void;
  mode: "LIVE" | "DEMO";
  presets: Presets | null;
}) {
  const [input, setInput] = useState(wallet);
  const [report, setReport] = useState<WalletAuditReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = () => {
    const w = input.trim();
    if (w.length < 32) {
      setErr("That does not look like a Solana wallet address (too short).");
      return;
    }
    onWallet(w);
    setLoading(true);
    setErr(null);
    api
      .walletAudit(w, "balanced")
      .then(setReport)
      .catch((e) => setErr(String(e.message ?? e)))
      .finally(() => setLoading(false));
  };

  // The demo portfolio: five holdings split across all three verdicts, rolled up by the production
  // WalletGuard. Labelled SNAPSHOT; works with no network.
  const runDemo = () => {
    setLoading(true);
    setErr(null);
    const demoWallet = presets?.demo?.wallet ?? "DemoWallet111111111111111111111111111111111";
    onWallet(demoWallet);
    setInput(demoWallet);
    api
      .walletDemo()
      .then(setReport)
      .catch((e) => setErr(String(e.message ?? e)))
      .finally(() => setLoading(false));
  };

  const fillSample = () => {
    setInput(SAMPLE_WALLET);
    setErr(null);
  };

  // Switching the header to INSTANT DEMO fills this view with the demo portfolio, so the mode
  // switch means the same thing on every tab: "show me the product working right now".
  useEffect(() => {
    if (mode === "DEMO") runDemo();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  const score = report?.portfolio_risk_score;
  const scoreColor =
    score == null ? "var(--text-dim)" : score >= 60 ? "var(--emerald)" : score >= 35 ? "var(--amber)" : "var(--rose)";

  return (
    <div className="wallet-view">
      <div className="narrow">
        <div className="section-title">Wallet Risk Guard — audits a wallet's long-tail exposure</div>
        <div style={{ display: "flex", gap: 10, marginBottom: 10 }}>
          <input
            className="field mono-input"
            placeholder="paste a Solana wallet address…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && run()}
          />
          <button className="btn primary" onClick={run} disabled={loading} style={{ whiteSpace: "nowrap" }}>
            {loading ? "scanning…" : "Scan wallet"}
          </button>
        </div>

        <div className="quick-actions" style={{ marginBottom: 16 }}>
          <button
            className="btn danger"
            onClick={runDemo}
            disabled={loading}
            title="A labelled SNAPSHOT portfolio with all three verdicts — no network needed"
          >
            ▶ Demo: Mixed Rug Exposure
          </button>
          <button className="btn" onClick={fillSample} disabled={loading} title="Fill a real, public Solana address for a live scan">
            ⌕ Sample public wallet
          </button>
        </div>

        {err && <ErrorBox message={err} />}
        {loading && <Spinner label="Reading holdings, pricing them, auditing the long tail…" />}

        {!report && !loading && !err && (
          <Empty glyph="◈">
            Paste a wallet to see what it holds, which of those tokens are rug-shaped, and a USD-weighted
            portfolio risk score.
          </Empty>
        )}

        {report && (
          <>
            {report.data_mode === "SNAPSHOT" && (
              <div className="snapshot-banner">
                <span className="badge dot snapshot">SNAPSHOT · DEMO FIXTURE</span>
                <span>
                  This portfolio is a worked example, not a live scan — the roll-up arithmetic and the
                  per-token audits are the real engine, the holdings are fixed.
                </span>
              </div>
            )}
            <div className="wallet-summary">
              <div className="stat">
                <div className="label">Portfolio risk score</div>
                <div className="value" style={{ color: scoreColor }}>
                  {score != null ? score.toFixed(1) : "—"}
                </div>
              </div>
              <div className="stat">
                <div className="label">Tokens scanned</div>
                <div className="value">{report.tokens_scanned}</div>
              </div>
              <div className="stat">
                <div className="label">Long-tail audited</div>
                <div className="value">
                  {report.tokens.filter((t) => t.audit_score != null).length}
                </div>
              </div>
            </div>

            <div className="table-wrap block-gap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Token</th>
                    <th>Mint</th>
                    <th>Amount</th>
                    <th>Score</th>
                    <th>Verdict</th>
                    <th>Rules hit</th>
                  </tr>
                </thead>
                <tbody>
                  {report.tokens.map((t, i) => (
                    <tr key={`${t.mint}-${i}`} style={{ cursor: "default" }}>
                      <td className="sym">{t.symbol ?? shortMint(t.mint)}</td>
                      <td className="num faint">{shortMint(t.mint)}</td>
                      <td className="num">
                        {t.amount_ui != null ? t.amount_ui.toLocaleString("en-US", { maximumFractionDigits: 2 }) : "—"}
                      </td>
                      <td className="num">{t.audit_score != null ? t.audit_score.toFixed(0) : "—"}</td>
                      <td
                        className="num"
                        style={{ color: t.verdict ? verdictAccent(t.verdict) : "var(--text-faint)" }}
                      >
                        {t.verdict ?? "priced only"}
                      </td>
                      <td style={{ textAlign: "right", maxWidth: 260 }}>
                        {t.rules_hit.length > 0 ? (
                          <span className="faint" style={{ fontSize: 11, display: "inline-block", whiteSpace: "normal", wordBreak: "break-word", lineHeight: 1.4 }}>
                            {t.rules_hit.join(", ")}
                          </span>
                        ) : (
                          <span className="faint">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="panel" style={{ marginBottom: 16 }}>
              <div className="field-hint">{report.ground_truth_note}</div>
              <div style={{ marginTop: 10, display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span className="pill">{addr(report.wallet_address)}</span>
                <DataModeBadge mode={report.data_mode} />
                <span className="faint" style={{ fontSize: 11 }}>
                  {report.citations.length} receipts
                </span>
              </div>
            </div>

            <div style={{ marginBottom: 18 }}>
              {report.tokens
                .filter((t) => t.verdict === "BLOCK_HIGH_RISK")
                .map((t, i) => (
                  <div key={i} className="rule" style={{ borderColor: "rgba(251,113,133,0.35)" }}>
                    <div className="rule-head">
                      <span className={`rule-code ${sevClass("critical")}`}>{t.symbol ?? shortMint(t.mint)}</span>
                      <span className="pill sev-critical">BLOCK</span>
                    </div>
                    <div className="rule-detail">
                      Hit {t.rules_hit.length} rule(s): {t.rules_hit.join(", ")}
                    </div>
                  </div>
                ))}
            </div>

            <CoinGeckoAttribution />
          </>
        )}
      </div>
    </div>
  );
}
