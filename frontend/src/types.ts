// The response contract, mirrored from the backend's Pydantic models. Kept hand-written rather
// than generated so the UI cannot silently accept a field the backend stopped sending: a type here
// without a matching field on the wire is a compile error the first time it is read.

export type Verdict = "APPROVE" | "CAUTION_REDUCE_SIZE" | "BLOCK_HIGH_RISK";
export type RiskLevel = "info" | "low" | "medium" | "high" | "critical";
export type RiskProfile = "conservative" | "balanced" | "aggressive";
export type DataMode = "LIVE" | "SNAPSHOT";

export interface EvidenceReceipt {
  id: string;
  endpoint: string;
  layer: string;
  fetched_at_utc: string;
  http_status: number | null;
  sha256: string;
  bytes: number;
  latency_ms: number;
  via_proxy: boolean;
  mode: DataMode;
  detail: string | null;
  raw_excerpt: Record<string, unknown> | null;
}

export interface PoolMetrics {
  pool_address: string;
  dex: string;
  base_symbol: string | null;
  base_mint: string | null;
  quote_symbol: string | null;
  reserve_usd: number | null;
  volume_24h_usd: number | null;
  price_usd: number | null;
  price_change_1h_pct: number | null;
  price_change_24h_pct: number | null;
  created_at: string | null;
  pool_age_hours: number | null;
  txns_24h_buys: number | null;
  txns_24h_sells: number | null;
}

export interface HolderConcentration {
  top1_pct: number | null;
  top5_pct: number | null;
  top10_pct: number | null;
  holders_counted: number;
  largest_accounts: Array<Record<string, unknown>>;
}

export interface MintAuthorityState {
  mint: string;
  token_program: string | null;
  is_token_2022: boolean;
  mint_authority: string | null;
  freeze_authority: string | null;
  supply_ui: number | null;
  decimals: number | null;
  extensions: string[];
  transfer_fee_bps: number | null;
  permanent_delegate: string | null;
  non_transferable: boolean;
}

export interface RoundTripStress {
  size_usd: number;
  size_sol: number;
  tokens_out: number | null;
  usd_back: number | null;
  round_trip_loss_pct: number | null;
  buy_ok: boolean;
  sell_ok: boolean;
  buy_impact_pct: number | null;
  sell_impact_pct: number | null;
  erc: string | null;
}

export interface RuleFinding {
  code: string;
  title: string;
  severity: RiskLevel;
  penalty: number;
  detail: string;
  citation_ids: string[];
}

export interface AgentStep {
  index: number;
  name: string;
  status: "pending" | "running" | "done" | "failed" | "skipped";
  detail: string;
  citations: string[];
  elapsed_ms: number | null;
}

export interface OHLCVCandle {
  ts: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface AuditReport {
  mint: string;
  symbol: string | null;
  name: string | null;
  data_mode: DataMode;
  risk_profile: RiskProfile;
  trade_size_usd: number;
  score: number;
  verdict: Verdict;
  max_safe_trade_usd: number | null;
  max_safe_trade_sol: number | null;
  steps: AgentStep[];
  pool: PoolMetrics | null;
  mint_authority: MintAuthorityState | null;
  holders: HolderConcentration | null;
  ohlcv_hourly: OHLCVCandle[];
  jupiter_stress: RoundTripStress[];
  rules: RuleFinding[];
  memo_markdown: string;
  citations: EvidenceReceipt[];
  grounding_coverage: number;
  generated_at_utc: string;
  limitations: string[];
}

export interface RadarRow {
  pool_address: string;
  name: string | null;
  symbol: string | null;
  mint: string | null;
  dex: string | null;
  reserve_usd: number | null;
  volume_24h_usd: number | null;
  price_usd: number | null;
  price_change_1h_pct: number | null;
  price_change_24h_pct: number | null;
  pool_age_hours: number | null;
  vol_to_liq_ratio: number | null;
  tags: string[];
  provenance_id: string | null;
}

export interface RadarResponse {
  kind: "trending" | "new";
  rows: RadarRow[];
  citations: EvidenceReceipt[];
}

export interface WalletTokenRisk {
  mint: string;
  symbol: string | null;
  amount_ui: number | null;
  audit_score: number | null;
  verdict: Verdict | null;
  rules_hit: string[];
}

export interface WalletAuditReport {
  wallet_address: string;
  data_mode: DataMode;
  tokens_scanned: number;
  portfolio_risk_score: number | null;
  tokens: WalletTokenRisk[];
  citations: EvidenceReceipt[];
  ground_truth_note: string;
}

export interface Health {
  ok: boolean;
  version: string;
  coingecko_tier: string;
  proxy_pool_enabled: boolean;
  proxy_nodes: number;
  solana_rpc: string;
  data_by: string;
  timestamp: string;
}

export interface Presets {
  version: string;
  coingecko_tier: string;
  data_by: string;
  example_mints: Array<{ mint: string; symbol: string; name: string }>;
  risk_profiles: RiskProfile[];
  default_trade_size_usd: number;
  stress_sizes_usd: number[];
  demo?: {
    mint: string;
    symbol: string;
    wallet: string;
    label: string;
    data_mode: DataMode;
  };
}

export interface McpTool {
  name: string;
  description: string;
  inputSchema: Record<string, unknown>;
}
