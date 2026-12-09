// Small presentational primitives shared across views. Kept dumb: they format, they do not fetch.

import type { DataMode, EvidenceReceipt, RiskLevel, Verdict } from "../types";

// ---- number formatting ----------------------------------------------------

export function usd(n: number | null | undefined, opts?: { compact?: boolean }): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  if (opts?.compact) {
    const abs = Math.abs(n);
    if (abs >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
    if (abs >= 1e3) return `$${(n / 1e3).toFixed(1)}K`;
    return `$${n.toFixed(0)}`;
  }
  return `$${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}

export function price(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  if (n >= 1) return `$${n.toFixed(4)}`;
  if (n >= 0.0001) return `$${n.toFixed(6)}`;
  return `$${n.toExponential(2)}`;
}

export function pct(n: number | null | undefined, digits = 2): string {
  if (n === null || n === undefined) return "—";
  return `${n.toFixed(digits)}%`;
}

export function age(hours: number | null | undefined): string {
  if (hours === null || hours === undefined) return "—";
  if (hours < 1) return `${Math.round(hours * 60)}m`;
  if (hours < 48) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

export function shortMint(mint: string | null | undefined): string {
  if (!mint) return "—";
  return mint.length > 12 ? `${mint.slice(0, 4)}…${mint.slice(-4)}` : mint;
}

export function addr(a: string | null | undefined): string {
  if (!a) return "renounced";
  return a.length > 14 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a;
}

export function ago(utc: string): string {
  const t = Date.parse(utc.endsWith("Z") ? utc : utc + "Z");
  if (Number.isNaN(t)) return utc;
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

// ---- severity / verdict styling -------------------------------------------

export function sevClass(sev: RiskLevel): string {
  return `sev-${sev}`;
}

export function verdictClass(v: Verdict | null | undefined): string {
  return v ? `verdict-${v}` : "";
}

export function verdictAccent(v: Verdict): string {
  if (v === "APPROVE") return "var(--emerald)";
  if (v === "CAUTION_REDUCE_SIZE") return "var(--amber)";
  return "var(--rose)";
}

export function verdictGlow(v: Verdict): string {
  if (v === "APPROVE") return "var(--emerald-glow)";
  if (v === "CAUTION_REDUCE_SIZE") return "var(--amber-glow)";
  return "var(--rose-glow)";
}

export function layerClass(layer: string): string {
  if (layer.startsWith("coingecko")) return "coingecko";
  if (layer.startsWith("solana")) return "solana-rpc";
  if (layer === "jupiter") return "jupiter";
  return "geckoterminal";
}

// ---- components -----------------------------------------------------------

export function CiteChip({
  id,
  onClick,
  title,
}: {
  id: string;
  onClick?: (id: string) => void;
  title?: string;
}) {
  return (
    <button
      type="button"
      className="cite-chip"
      title={title ?? `Open evidence ${id}`}
      onClick={(e) => {
        e.stopPropagation();
        onClick?.(id);
      }}
    >
      [{id}]
    </button>
  );
}

export function CiteList({
  ids,
  onOpen,
}: {
  ids: string[];
  onOpen?: (id: string) => void;
}) {
  return (
    <span className="rule-cites">
      {ids.map((id) => (
        <CiteChip key={id} id={id} onClick={onOpen} />
      ))}
    </span>
  );
}

export function DataModeBadge({ mode }: { mode: DataMode }) {
  return (
    <span className={`badge dot ${mode === "LIVE" ? "live" : "snapshot"}`}>
      {mode}
    </span>
  );
}

// The attribution every data view must show (hackathon rule + honesty).
export function CoinGeckoAttribution({ compact = false }: { compact?: boolean }) {
  return (
    <span className="attribution">
      <span className="cg-dot" />
      Data by{" "}
      <a href="https://www.coingecko.com/en/api" target="_blank" rel="noreferrer noopener">
        CoinGecko API
      </a>
      {!compact && <span className="faint">· on-chain via Solana JSON-RPC · exit pricing via Jupiter</span>}
    </span>
  );
}

export function KV({ k, v, className }: { k: string; v: React.ReactNode; className?: string }) {
  return (
    <div className="kv-line">
      <span className="k">{k}</span>
      <span className={`v ${className ?? ""}`}>{v}</span>
    </div>
  );
}

export function Gauge({ score, color }: { score: number; color: string }) {
  const clamped = Math.max(0, Math.min(100, score));
  return (
    <div
      className="gauge"
      style={{ ["--pct" as string]: clamped, ["--gauge-color" as string]: color }}
    >
      <div style={{ display: "grid", placeItems: "center" }}>
        <span className="score" style={{ color }}>
          {Math.round(clamped)}
        </span>
        <span className="of">/ 100</span>
      </div>
    </div>
  );
}

export function Empty({ glyph, children }: { glyph?: string; children: React.ReactNode }) {
  return (
    <div className="empty">
      <div>
        {glyph && <div className="glyph">{glyph}</div>}
        <div>{children}</div>
      </div>
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="loading-line">
      <span className="spin" />
      {label}
    </span>
  );
}

export function ErrorBox({ message }: { message: string }) {
  return <div className="error-box">{message}</div>;
}

// A tiny inline SVG sparkline for a price series, so the workbench reads the trend at a glance
// without pulling in a chart library for one chart.
export function Sparkline({
  points,
  color = "var(--emerald)",
  height = 120,
}: {
  points: number[];
  color?: string;
  height?: number;
}) {
  if (points.length < 2) {
    return <div className="chart-box faint" style={{ display: "grid", placeItems: "center" }}>no series</div>;
  }
  const w = 600;
  const h = height;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const pad = 6;
  const xs = (i: number) => (i / (points.length - 1)) * (w - pad * 2) + pad;
  const ys = (v: number) => h - pad - ((v - min) / span) * (h - pad * 2);
  const d = points.map((v, i) => `${i === 0 ? "M" : "L"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`).join(" ");
  const area = `${d} L${xs(points.length - 1)},${h - pad} L${xs(0)},${h - pad} Z`;
  const gid = `sg-${color.replace(/[^a-z]/gi, "")}`;
  return (
    <svg className="chart-box" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ height }}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.28" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#${gid})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="1.6" strokeLinejoin="round" />
    </svg>
  );
}

export function ReceiptLine({ r }: { r: EvidenceReceipt }) {
  return (
    <div className="kv-line">
      <span className="k">
        <span className="cite-chip" style={{ marginRight: 6, cursor: "default" }}>{r.id}</span>
        <span className={`layer-tag ${layerClass(r.layer)}`}>{r.layer}</span>
      </span>
      <span className="v faint" style={{ fontFamily: "var(--mono)" }}>
        {r.http_status} · {r.latency_ms}ms · {r.sha256.slice(0, 10)}
      </span>
    </div>
  );
}
