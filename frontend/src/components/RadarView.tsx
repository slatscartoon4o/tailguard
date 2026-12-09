// Long-Tail Radar: the discovery surface. Trending and new Solana pools, each row a token worth a
// second look, and each row one click from a full grounded audit. The tags (thin / new /
// wash-suspect) are the radar doing its job — flagging the shapes that most often precede a loss.

import { useEffect, useMemo, useState } from "react";
import { api, auditStream } from "../api";
import type { AgentStep, AuditReport, Presets, RadarResponse, RadarRow } from "../types";
import {
  CoinGeckoAttribution,
  CiteChip,
  Empty,
  ErrorBox,
  Spinner,
  age,
  price,
  shortMint,
  usd,
} from "./ui";

export default function RadarView({
  onAudit,
  presets,
}: {
  onAudit: (report: AuditReport) => void;
  presets: Presets | null;
}) {
  const [kind, setKind] = useState<"trending" | "new">("trending");
  const [data, setData] = useState<RadarResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  const load = (k: "trending" | "new") => {
    setLoading(true);
    setErr(null);
    api
      .radar(k, 25)
      .then(setData)
      .catch((e) => setErr(String(e.message ?? e)))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load(kind);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind]);

  const rows = useMemo(() => {
    const base = data?.rows ?? [];
    if (!query.trim()) return base;
    const q = query.trim().toLowerCase();
    return base.filter(
      (r) =>
        (r.symbol ?? "").toLowerCase().includes(q) ||
        (r.name ?? "").toLowerCase().includes(q) ||
        (r.mint ?? "").toLowerCase().includes(q),
    );
  }, [data, query]);

  return (
    <div className="radar-view">
      <div className="radar-toolbar">
        <div className="tabs" style={{ marginLeft: 0 }}>
          <button
            className={`tab ${kind === "trending" ? "active" : ""}`}
            onClick={() => setKind("trending")}
          >
            Trending
          </button>
          <button className={`tab ${kind === "new" ? "active" : ""}`} onClick={() => setKind("new")}>
            New pools
          </button>
        </div>
        <input
          className="field search mono-input"
          placeholder="filter by symbol, name or mint…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="spacer" style={{ flex: 1 }} />
        <CoinGeckoAttribution />
        <button className="btn" onClick={() => load(kind)} disabled={loading}>
          {loading ? "refreshing…" : "refresh"}
        </button>
      </div>

      {err && <ErrorBox message={err} />}

      {!data && loading && <Spinner label="Loading Solana long-tail pools from CoinGecko…" />}

      {data && (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>Token</th>
                <th>Price</th>
                <th>1h</th>
                <th>24h</th>
                <th>Liquidity</th>
                <th>24h Vol</th>
                <th>Vol/Liq</th>
                <th>Age</th>
                <th>Flags</th>
                <th>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <RadarTableRow key={r.pool_address} row={r} onAudit={onAudit} />
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={10} style={{ textAlign: "center", padding: 30 }}>
                    <Empty glyph="∅">{query ? "No pools match the filter." : "No pools returned."}</Empty>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {presets && (
        <div className="field-hint" style={{ marginTop: 2 }}>
          Quick audits:{" "}
          {presets.example_mints.map((m) => (
            <button
              key={m.mint}
              className="chip"
              style={{ marginLeft: 6 }}
              onClick={() => {
                // Preset quick-audit: run the plain POST audit and hand the report up.
                api
                  .audit(m.mint, 1000, "balanced")
                  .then(onAudit)
                  .catch(() => {
                    /* the workbench surfaces errors on the real path */
                  });
              }}
            >
              {m.symbol}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function RadarTableRow({
  row,
  onAudit,
}: {
  row: RadarRow;
  onAudit: (r: AuditReport) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<AgentStep | null>(null);

  const runAudit = () => {
    if (!row.mint || busy) return;
    setBusy(true);
    auditStream(row.mint, 1000, "balanced", {
      onStep: (s) => {
        if (s.index === 6) setStep(s);
      },
      onReport: (rep) => {
        setBusy(false);
        onAudit(rep);
      },
      onError: () => setBusy(false),
    });
  };

  return (
    <tr onClick={runAudit} title={row.mint ? `Audit ${row.symbol ?? shortMint(row.mint)}` : undefined}>
      <td>
        <span className="sym">{row.symbol ?? "?"}</span>
        <span className="dex-tag">{row.dex ?? ""}</span>
        {step && <span className="faint" style={{ marginLeft: 8, fontSize: 11 }}>{step.detail}</span>}
      </td>
      <td className="num">{price(row.price_usd)}</td>
      <td className={`num ${chgClass(row.price_change_1h_pct)}`}>{fmtChg(row.price_change_1h_pct)}</td>
      <td className={`num ${chgClass(row.price_change_24h_pct)}`}>{fmtChg(row.price_change_24h_pct)}</td>
      <td className="num">{usd(row.reserve_usd, { compact: true })}</td>
      <td className="num">{usd(row.volume_24h_usd, { compact: true })}</td>
      <td className="num">{row.vol_to_liq_ratio != null ? `${row.vol_to_liq_ratio.toFixed(1)}×` : "—"}</td>
      <td className="num">{age(row.pool_age_hours)}</td>
      <td style={{ textAlign: "right" }}>
        {row.tags.map((t) => (
          <span key={t} className={`tag ${t}`}>
            {t}
          </span>
        ))}
        {busy && <span className="spin" style={{ marginLeft: 8 }} />}
      </td>
      <td style={{ textAlign: "right" }}>
        {row.provenance_id && <CiteChip id={row.provenance_id} title="Pool list source" />}
      </td>
    </tr>
  );
}

function fmtChg(n: number | null): string {
  if (n === null || n === undefined) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
}

function chgClass(n: number | null): string {
  if (n === null || n === undefined) return "";
  return n >= 0 ? "chg-up" : "chg-down";
}
