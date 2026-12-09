// The Agent Workbench: the grounded audit in the open. A judge pastes a mint, watches the six steps
// settle live over SSE, and reads a verdict in which every figure is one click from its receipt.
//
// The left column is the control and the run log; the right column is the result. While it runs the
// steps light up in place, so the agent's reasoning is visible rather than arriving all at once.

import { useEffect, useRef, useState } from "react";
import { auditDemoStream, auditStream, downloadText } from "../api";
import type { AgentStep, AuditReport, Presets, RadarRow, RiskProfile } from "../types";
import {
  CoinGeckoAttribution,
  CiteList,
  DataModeBadge,
  Empty,
  ErrorBox,
  Gauge,
  KV,
  Sparkline,
  addr,
  age,
  price,
  sevClass,
  usd,
  verdictAccent,
  verdictGlow,
} from "./ui";

export default function AgentWorkbench({
  report,
  onReport,
  onOpenEvidence,
  presets,
  radarRows,
}: {
  report: AuditReport | null;
  onReport: (r: AuditReport) => void;
  onOpenEvidence: (id: string) => void;
  presets: Presets | null;
  radarRows: RadarRow[];
}) {
  const [mint, setMint] = useState("");
  const [size, setSize] = useState(1000);
  const [profile, setProfile] = useState<RiskProfile>("balanced");
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<AgentStep[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const cancelRef = useRef<(() => void) | null>(null);

  const run = (mintArg?: string) => {
    const target = (mintArg ?? mint).trim();
    if (target.length < 32) {
      setErr("That does not look like a Solana mint address (too short).");
      return;
    }
    cancelRef.current?.();
    setErr(null);
    setRunning(true);
    setSteps([]);
    cancelRef.current = auditStream(target, size, profile, {
      onStep: (s) =>
        setSteps((prev) => {
          const next = prev.filter((p) => p.index !== s.index);
          next.push(s);
          return next.sort((a, b) => a.index - b.index);
        }),
      onReport: (rep) => {
        setRunning(false);
        onReport(rep);
      },
      onError: (m) => {
        setRunning(false);
        setErr(m);
      },
      onDone: () => setRunning(false),
    });
  };

  // The instant demo: the real engine over a labelled fixture. Same six steps replay at ~150 ms
  // apiece, so a reviewer sees the pipeline land and a red BLOCK verdict in about a second, with
  // no network at all. Every receipt it returns is stamped SNAPSHOT.
  const runDemo = () => {
    cancelRef.current?.();
    setErr(null);
    setRunning(true);
    setSteps([]);
    setMint(presets?.demo?.mint ?? mint);
    cancelRef.current = auditDemoStream(size, profile, {
      onStep: (s) =>
        setSteps((prev) => {
          const next = prev.filter((p) => p.index !== s.index);
          next.push(s);
          return next.sort((a, b) => a.index - b.index);
        }),
      onReport: (rep) => {
        setRunning(false);
        onReport(rep);
      },
      onError: (m) => {
        setRunning(false);
        setErr(m);
      },
      onDone: () => setRunning(false),
    });
  };

  // The single most dangerous pool already on the radar: the one whose flags are worst. "Audit top
  // flagged" is the one-click answer to "what should I look at first".
  const flagged = (() => {
    const scored = radarRows
      .filter((r) => r.mint)
      .map((r) => {
        let score = 0;
        if (r.tags.includes("wash-suspect")) score += 3;
        if (r.tags.includes("thin")) score += 2;
        if (r.tags.includes("new")) score += 1;
        if ((r.vol_to_liq_ratio ?? 0) > 25) score += 2;
        return { row: r, score };
      })
      .sort((a, b) => b.score - a.score);
    return scored[0]?.row ?? null;
  })();

  useEffect(() => () => cancelRef.current?.(), []);

  const isSnapshot = report?.data_mode === "SNAPSHOT";

  return (
    <div className="workbench">
      <aside className="wb-side">
        <div>
          <div className="section-title">Audit a token</div>
          <div className="field-group" style={{ marginBottom: 12 }}>
            <label className="field-label">Solana mint</label>
            <input
              className="field mono-input"
              placeholder="paste a mint address…"
              value={mint}
              onChange={(e) => setMint(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && run()}
            />
          </div>

          {presets && (
            <div className="chip-row" style={{ marginBottom: 12 }}>
              {presets.example_mints.map((m) => (
                <button key={m.mint} className="chip" onClick={() => { setMint(m.mint); run(m.mint); }}>
                  {m.symbol}
                </button>
              ))}
            </div>
          )}

          {/* Fast actions: the demo (works with no network) and the radar's worst pool. */}
          <div className="quick-actions">
            <button className="btn danger" onClick={runDemo} disabled={running} title="Run the labelled SNAPSHOT demo — no network needed">
              ▶ {presets?.demo?.label ?? "Demo: Exit-Trap BLOCK"}
            </button>
            <button
              className="btn"
              onClick={() => flagged?.mint && run(flagged.mint)}
              disabled={running || !flagged}
              title={flagged ? `Audit ${flagged.symbol ?? "the top flagged pool"} from the radar` : "Radar not loaded"}
            >
              ⚑ Audit top flagged{flagged ? ` · ${flagged.symbol ?? ""}` : ""}
            </button>
          </div>

          <div className="field-group" style={{ marginBottom: 12 }}>
            <label className="field-label">Proposed trade size (USD)</label>
            <input
              className="field mono-input"
              type="number"
              min={1}
              value={size}
              onChange={(e) => setSize(Number(e.target.value) || 0)}
            />
            <span className="field-hint">The guard decides whether this size is safe, not just whether the token is.</span>
          </div>

          <div className="field-group" style={{ marginBottom: 14 }}>
            <label className="field-label">Risk profile</label>
            <div className="chip-row">
              {(presets?.risk_profiles ?? ["conservative", "balanced", "aggressive"]).map((p) => (
                <button
                  key={p}
                  className={`chip ${profile === p ? "active" : ""}`}
                  onClick={() => setProfile(p)}
                >
                  {p}
                </button>
              ))}
            </div>
          </div>

          <button className="btn primary" style={{ width: "100%" }} onClick={() => run()} disabled={running}>
            {running ? "auditing…" : "Run grounded audit (live)"}
          </button>
        </div>

        <div>
          <div className="section-title">Agent pipeline</div>
          <div className="steps">
            {steps.length === 0 && !running && (
              <div className="faint" style={{ fontSize: 12 }}>
                The six steps will appear here as the agent runs them.
              </div>
            )}
            {steps.map((s) => (
              <div key={s.index} className={`step ${s.status}`}>
                <div className="step-idx">
                  {s.status === "done" ? "✓" : s.status === "failed" ? "!" : s.status === "running" ? "" : s.index}
                </div>
                <div>
                  <div className="step-name">{s.name}</div>
                  <div className="step-detail">{s.detail}</div>
                  {s.citations.length > 0 && (
                    <div className="step-cites">
                      {s.citations.map((c) => (
                        <button
                          key={c}
                          className="cite-chip"
                          onClick={() => onOpenEvidence(c)}
                          title={`Open ${c}`}
                        >
                          [{c}]
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                <div className="step-ms">{s.elapsed_ms != null ? `${(s.elapsed_ms / 1000).toFixed(1)}s` : ""}</div>
              </div>
            ))}
          </div>
        </div>

        <div style={{ marginTop: "auto" }}>
          <CoinGeckoAttribution compact />
        </div>
      </aside>

      <main className="wb-main">
        {err && <ErrorBox message={err} />}
        {!report && !err && (
          <Empty glyph="◇">
            {running
              ? "Auditing — watch the pipeline on the left."
              : "Run an audit to see the grounded verdict, the rules that fired, the exit stress, and the memo. In a hurry, the demo answers in about a second."}
          </Empty>
        )}
        {report && (
          <>
            {isSnapshot && (
              <div className="snapshot-banner">
                <span className="badge dot snapshot">SNAPSHOT · DEMO FIXTURE</span>
                <span>
                  This report is a worked example, not a live fetch — the engine, the rules and the hash
                  receipts are the real ones, the market data is fixed. Switch the header to{" "}
                  <strong>LIVE</strong> for a real audit.
                </span>
              </div>
            )}
            <div className="wb-actions">
              <button
                className="btn ghost"
                onClick={() => downloadText(`${report.symbol ?? report.mint}-memo.md`, report.memo_markdown, "text/markdown")}
              >
                ⤓ Export Markdown
              </button>
              <button
                className="btn ghost"
                onClick={() =>
                  downloadText(
                    `${report.symbol ?? report.mint}-report.json`,
                    JSON.stringify(report, null, 2),
                    "application/json",
                  )
                }
              >
                ⤓ Export JSON
              </button>
            </div>
            <ReportView report={report} onOpenEvidence={onOpenEvidence} />
          </>
        )}
      </main>
    </div>
  );
}

function ReportView({
  report,
  onOpenEvidence,
}: {
  report: AuditReport;
  onOpenEvidence: (id: string) => void;
}) {
  const accent = verdictAccent(report.verdict);
  const closes = report.ohlcv_hourly.map((c) => c.close).filter((n) => n > 0);

  return (
    <div>
      <div className="verdict-hero" style={{ ["--accent-glow" as string]: verdictGlow(report.verdict) }}>
        <Gauge score={report.score} color={accent} />
        <div className="verdict-meta">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <span className={`verdict-label ${`verdict-${report.verdict}`}`}>{report.verdict}</span>
            <DataModeBadge mode={report.data_mode} />
            <span className="pill">{report.risk_profile}</span>
          </div>
          <div className="verdict-sub">
            <strong style={{ color: "var(--text)" }}>{report.symbol ?? "Unknown token"}</strong>
            {report.name ? ` · ${report.name}` : ""} · {(report.grounding_coverage * 100).toFixed(0)}% of checked
            dimensions grounded in a hashed receipt
          </div>
          <div className="kv-row">
            <div className="kv">
              <span className="k">Requested</span>
              <span className="v">{usd(report.trade_size_usd)}</span>
            </div>
            <div className="kv">
              <span className="k">Max safe trade</span>
              <span className="v" style={{ color: accent }}>
                {report.max_safe_trade_usd != null ? usd(report.max_safe_trade_usd) : "—"}
                {report.max_safe_trade_sol != null && (
                  <span className="faint" style={{ fontSize: 12, marginLeft: 6 }}>
                    {report.max_safe_trade_sol.toFixed(3)} SOL
                  </span>
                )}
              </span>
            </div>
            <div className="kv">
              <span className="k">Pool liquidity</span>
              <span className="v">{usd(report.pool?.reserve_usd ?? null, { compact: true })}</span>
            </div>
            <div className="kv">
              <span className="k">Grounding coverage</span>
              <span className="v">
                {(report.grounding_coverage * 100).toFixed(0)}%
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="panels">
        <div className="panel">
          <div className="section-title">On-chain authority</div>
          {report.mint_authority ? (
            <>
              <KV
                k="Mint authority"
                v={addr(report.mint_authority.mint_authority)}
                className={report.mint_authority.mint_authority ? "sev-critical" : "sev-low"}
              />
              <KV
                k="Freeze authority"
                v={addr(report.mint_authority.freeze_authority)}
                className={report.mint_authority.freeze_authority ? "sev-high" : "sev-low"}
              />
              <KV k="Program" v={report.mint_authority.is_token_2022 ? "Token-2022" : "SPL Token"} />
              {report.mint_authority.extensions.length > 0 && (
                <KV k="Extensions" v={report.mint_authority.extensions.join(", ")} className="sev-medium" />
              )}
            </>
          ) : (
            <div className="faint">Authority state could not be read — unverified, not safe.</div>
          )}
        </div>

        <div className="panel">
          <div className="section-title">Holder concentration</div>
          {report.holders ? (
            <>
              <KV k="Top-1" v={`${(report.holders.top1_pct ?? 0).toFixed(1)}%`} />
              <KV k="Top-5" v={`${(report.holders.top5_pct ?? 0).toFixed(1)}%`} />
              <KV k="Top-10" v={`${(report.holders.top10_pct ?? 0).toFixed(1)}%`} />
              <div className="field-hint" style={{ marginTop: 6 }}>
                Largest accounts include pool vaults; read alongside the pool reserve.
              </div>
            </>
          ) : (
            <div className="faint">Concentration unverified (RPC did not answer).</div>
          )}
        </div>

        <div className="panel wide">
          <div className="section-title">Exit stress — SOL → token → SOL round trip by size</div>
          {report.jupiter_stress.length === 0 && <div className="faint">No exit quotes were produced.</div>}
          {report.jupiter_stress.map((s) => {
            const loss = s.round_trip_loss_pct;
            const trapped = !s.sell_ok;
            const barColor = trapped ? "var(--rose)" : loss != null && loss > 15 ? "var(--amber)" : "var(--emerald)";
            const width = trapped ? 100 : Math.min(100, (loss ?? 0) * 4);
            return (
              <div className="stress-row" key={s.size_usd}>
                <span className="num" style={{ fontWeight: 600 }}>{usd(s.size_usd)}</span>
                <span className="loss-bar">
                  <span style={{ width: `${width}%`, background: barColor }} />
                </span>
                <span className="num" style={{ color: barColor, textAlign: "right" }}>
                  {trapped ? "EXIT FAILED" : loss != null ? `${loss.toFixed(2)}% loss` : "—"}
                </span>
                <span style={{ textAlign: "right" }}>
                  {s.erc ? (
                    <button className="cite-chip" onClick={() => onOpenEvidence(s.erc!)} title={`Open ${s.erc}`}>
                      [{s.erc}]
                    </button>
                  ) : (
                    <span className="faint">—</span>
                  )}
                </span>
              </div>
            );
          })}
        </div>

        <div className="panel">
          <div className="section-title">Pool</div>
          {report.pool ? (
            <>
              <KV k="DEX" v={report.pool.dex} />
              <KV k="Liquidity" v={usd(report.pool.reserve_usd, { compact: true })} />
              <KV k="24h volume" v={usd(report.pool.volume_24h_usd, { compact: true })} />
              <KV k="Age" v={age(report.pool.pool_age_hours)} />
              <KV k="Price" v={price(report.pool.price_usd)} />
            </>
          ) : (
            <div className="faint">No pool resolved.</div>
          )}
        </div>

        <div className="panel">
          <div className="section-title">Price (hourly, {closes.length} candles)</div>
          <Sparkline
            points={closes}
            color={report.verdict === "BLOCK_HIGH_RISK" ? "var(--rose)" : "var(--emerald)"}
          />
        </div>

        <div className="panel wide">
          <div className="section-title">Rules ({report.rules.length} fired)</div>
          {report.rules.length === 0 ? (
            <div className="clean-box">
              <div className="big">✓</div>
              <div>No rule fired. Every evaluable dimension came back clean.</div>
              <div className="field-hint" style={{ marginTop: 6 }}>
                Coverage {(report.grounding_coverage * 100).toFixed(0)}% — a coverage below 100% means something
                could not be checked, which is itself a caution.
              </div>
            </div>
          ) : (
            report.rules.map((r) => (
              <div className="rule" key={r.code}>
                <div className="rule-head">
                  <span className={`rule-code ${sevClass(r.severity)}`}>{r.code}</span>
                  <span className={`pill ${sevClass(r.severity)}`}>{r.severity}</span>
                  <span className="rule-penalty">−{r.penalty.toFixed(0)}</span>
                </div>
                <div className="rule-detail">{r.detail}</div>
                <CiteList ids={r.citation_ids} onOpen={onOpenEvidence} />
              </div>
            ))
          )}
        </div>

        <div className="panel wide">
          <div className="section-title">Limitations — what this run could not verify</div>
          {report.limitations.length === 0 ? (
            <div className="faint">Every dimension was verified this run. Nothing was skipped.</div>
          ) : (
            <>
              <div className="field-hint" style={{ marginBottom: 8 }}>
                These are stated, not hidden. A missing check is a gap in knowledge, not a clean bill of health.
                {report.grounding_coverage < 1 && (
                  <span> Coverage reads {(report.grounding_coverage * 100).toFixed(0)}% for that reason.</span>
                )}
              </div>
              {report.limitations.map((l, i) => (
                <div key={i} className="rule" style={{ borderColor: "rgba(251,191,36,0.3)" }}>
                  <div className="rule-head">
                    <span className="rule-code sev-medium">UNVERIFIED</span>
                  </div>
                  <div className="rule-detail" style={{ marginBottom: 0 }}>{l}</div>
                </div>
              ))}
            </>
          )}
        </div>

        <div className="panel wide">
          <div className="section-title">Due-diligence memo</div>
          <Memo text={report.memo_markdown} />
        </div>

        <div className="panel wide">
          <div className="section-title">Evidence ledger ({report.citations.length} receipts)</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 8 }}>
            {report.citations.map((c) => (
              <button
                key={c.id}
                className="tool-item"
                onClick={() => onOpenEvidence(c.id)}
                style={{ textAlign: "left" }}
              >
                <div className="name">
                  [{c.id}] <span className="faint" style={{ fontSize: 11 }}>{c.layer}</span>
                </div>
                <div className="desc">{c.detail ?? c.endpoint}</div>
              </button>
            ))}
          </div>
          <div style={{ marginTop: 12 }}>
            <CoinGeckoAttribution compact />
          </div>
        </div>
      </div>
    </div>
  );
}

// Render the memo, turning [E#] into clickable chips. Splits on the citation pattern so the text
// stays a plain string rather than being parsed as markdown — safer and enough for this format.
function Memo({ text }: { text: string }) {
  const parts = text.split(/(\[E\d+\])/g);
  return (
    <div className="memo">
      {parts.map((p, i) => {
        const m = p.match(/^\[(E\d+)\]$/);
        if (m) return <span key={i} className="e-cite">{p}</span>;
        return <span key={i}>{p}</span>;
      })}
    </div>
  );
}
