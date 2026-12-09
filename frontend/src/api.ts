// All network access, in one place, so the app has a single seam to point at the backend and a
// single place to surface a failed request. Every call either resolves with parsed data or throws
// an Error carrying the backend's message — the UI decides what to show, but it never sees a raw
// Response.

import type {
  AuditReport,
  Health,
  McpTool,
  Presets,
  RadarResponse,
  WalletAuditReport,
} from "./types";

const BASE = ""; // same origin: Vite proxies in dev, FastAPI serves the build in prod

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, {
    headers: { "content-type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") detail = body.detail;
      else if (body && typeof body.error === "string") detail = body.error;
    } catch {
      /* non-JSON error body: keep the status line */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  healthz: () => req<Health>("/healthz"),
  presets: () => req<Presets>("/api/presets"),

  radar: (kind: "trending" | "new", limit = 20) =>
    req<RadarResponse>(`/api/radar/pools?kind=${kind}&limit=${limit}`),

  search: (q: string) =>
    req<{ query: string; count: number; pools: RadarResponse["rows"]; citation: unknown }>(
      `/api/search?q=${encodeURIComponent(q)}`,
    ),

  audit: (mint: string, tradeSizeUsd: number, riskProfile: string) =>
    req<AuditReport>("/api/agent/audit", {
      method: "POST",
      body: JSON.stringify({ mint, trade_size_usd: tradeSizeUsd, risk_profile: riskProfile }),
    }),

  walletAudit: (wallet: string, riskProfile: string) =>
    req<WalletAuditReport>("/api/wallet/audit", {
      method: "POST",
      body: JSON.stringify({ wallet_address: wallet, risk_profile: riskProfile }),
    }),

  mcpTools: () => req<{ tools: McpTool[] }>("/api/mcp/tools"),

  mcpInvoke: (name: string, args: Record<string, unknown>) =>
    req<Record<string, unknown>>("/api/mcp/invoke", {
      method: "POST",
      body: JSON.stringify({ name, arguments: args }),
    }),
};

// The SSE audit, exposed as an async iterable so a component can await each event in a loop. Uses
// the browser's native EventSource; the caller gets start / step / report / error callbacks.
export function auditStream(
  mint: string,
  tradeSizeUsd: number,
  riskProfile: string,
  handlers: {
    onStart?: (d: { mint: string; trade_size_usd: number; risk_profile: string }) => void;
    onStep?: (d: import("./types").AgentStep) => void;
    onReport?: (d: AuditReport) => void;
    onError?: (message: string) => void;
    onDone?: () => void;
  },
): () => void {
  const url = `/api/agent/audit/stream?mint=${encodeURIComponent(mint)}` +
    `&trade_size_usd=${tradeSizeUsd}&risk_profile=${riskProfile}`;
  const es = new EventSource(url);
  let closed = false;

  const close = () => {
    if (!closed) {
      closed = true;
      es.close();
      handlers.onDone?.();
    }
  };

  es.addEventListener("start", (e) => {
    handlers.onStart?.(JSON.parse((e as MessageEvent).data));
  });
  es.addEventListener("step", (e) => {
    handlers.onStep?.(JSON.parse((e as MessageEvent).data));
  });
  es.addEventListener("report", (e) => {
    handlers.onReport?.(JSON.parse((e as MessageEvent).data));
    close();
  });
  es.addEventListener("error", (e) => {
    // An EventSource error with data is a server-sent error event; without data it is a transport
    // failure (the server closed the stream). Distinguish so the UI does not say "failed" on a
    // normal close.
    const data = (e as MessageEvent).data;
    if (data) {
      try {
        handlers.onError?.(JSON.parse(data).message ?? "audit failed");
      } catch {
        handlers.onError?.("audit failed");
      }
    }
    close();
  });

  return close;
}
