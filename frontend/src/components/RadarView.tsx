// Long-Tail Radar: the discovery surface. Trending and new Solana pools, each row a token worth a
// second look, and each row one click from a full grounded audit. The tags (thin / new /
// wash-suspect) are the radar doing its job — flagging the shapes that most often precede a loss.

import { useEffect, useMemo, useState } from "react";
import { api, auditDemoStream, auditStream } from "../api";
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
  mode,
  onRows,
}: {
  onAudit: (report: AuditReport) => void;
  presets: Presets | null;
  mode: "LIVE" | "DEMO";
  onRows: (rows: RadarRow[]) => void;
}) {
  const [kind, setKind] = useState<"trending" | "new">("trending");
  const [data, setData] = useState<RadarResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  const load = (k: "trending" | "new") => {
    if (mode === "DEMO") {
      // The demo radar is a labelled fixture: three coherent pools (one clean, one caution-shaped,
      // one exit-trap rug) so every downstream view has something real-shaped to show offline.
      const demo = demoRadar();
      setData(demo);
      onRows(demo.rows);
      setErr(null);
      return;
    }
    setLoading(true);
    setErr(null);
    api
      .radar(k, 25)
      .then((r) => {
        setData(r);
        onRows(r.rows);
      })
      .catch((e) => setErr(String(e.message ?? e)))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load(kind);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, mode]);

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

      {mode === "DEMO" && (
        <div className="snapshot-banner compact">
          <span className="badge dot snapshot">SNAPSHOT · DEMO FIXTURE</span>
          <span>Three labelled example pools so the radar works with no network. Switch to LIVE for real data.</span>
        </div>
      )}
      {mode === "LIVE" && data && (
        <div className="field-hint" style={{ marginBottom: 8, fontSize: 11 }}>
          {data.rows.length} pools via {data.citations[0]?.layer ?? "CoinGecko"} · live
        </div>
      )}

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
                <RadarTableRow key={r.pool_address} row={r} onAudit={onAudit} mode={mode} />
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
  mode,
}: {
  row: RadarRow;
  onAudit: (r: AuditReport) => void;
  mode: "LIVE" | "DEMO";
}) {
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<AgentStep | null>(null);

  const runAudit = () => {
    if (!row.mint || busy) return;
    setBusy(true);
    // A radar click is exactly the "audit this pool" the cache-reuse path is built for: the row's
    // list fetch and the audit's pool fetch hit the same URL within the TTL, so the audit reuses the
    // captured bytes (and their digest) rather than paying for the same read twice.
    const onStep = (s: AgentStep) => {
      if (s.index === 6) setStep(s);
    };
    const onReport = (rep: AuditReport) => {
      setBusy(false);
      onAudit(rep);
    };
    const onError = () => setBusy(false);
    if (mode === "DEMO") {
      // In demo mode every row audits the labelled fixture, so the radar works with no network.
      auditDemoStream(1000, "balanced", { onStep, onReport, onError });
    } else {
      auditStream(row.mint, 1000, "balanced", { onStep, onReport, onError });
    }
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

// The demo radar, mirrored from the backend fixture profiles so every number agrees with the audit
// a click produces. These are labelled SNAPSHOT by the banner; the numbers are not live.
function demoRadar(): RadarResponse {
  const mk = (
    symbol: string,
    mint: string,
    reserve: number,
    vol: number,
    ageH: number,
    chg1h: number,
    chg24h: number,
    price: number,
    tags: string[],
  ): RadarRow => ({
    pool_address: `${symbol.toLowerCase()}POOL111111111111111111111111111111111`,
    name: `${symbol} / SOL`,
    symbol,
    mint,
    dex: "raydium",
    reserve_usd: reserve,
    volume_24h_usd: vol,
    price_usd: price,
    price_change_1h_pct: chg1h,
    price_change_24h_pct: chg24h,
    pool_age_hours: ageH,
    vol_to_liq_ratio: reserve > 0 ? Number((vol / reserve).toFixed(3)) : null,
    tags,
    // The demo radar carries no fetch receipts, so it must not point at one. A row that showed [E1]
    // with nothing behind it would be exactly the kind of dead citation this product exists to catch.
    provenance_id: null,
  });
  return {
    kind: "trending",
    citations: [],
    rows: [
      mk("RUGX", "RUGXdem0LongTail1111111111111111111111111111", 7_800, 412_000, 31, -1.8, -34.3, 0.0000092,
        ["thin", "wash-suspect"]),
      mk("RUGY", "RUGYdem0SecondRug11111111111111111111111111", 34_000, 272_000, 120, -0.6, -6.4, 0.00000088,
        ["thin"]),
      mk("JUP", "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", 1_390_000, 2_300_000, 15_840, -0.2, 1.4, 0.9, []),
    ],
  };
}
