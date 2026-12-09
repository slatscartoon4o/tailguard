// The drawer that makes the ledger legible: click any [E#] and see exactly what was fetched,
// when, from where, with which HTTP status, and the digest of the bytes. This is the product's
// central claim made visible — every number in the report is one click from the raw response.

import type { EvidenceReceipt } from "../types";
import { ago, layerClass } from "./ui";

export default function ProvenanceDrawer({
  receipt,
  onClose,
}: {
  receipt: EvidenceReceipt | null;
  onClose: () => void;
}) {
  if (!receipt) return null;

  return (
    <>
      <div className="drawer-scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label={`Evidence ${receipt.id}`}>
        <div className="drawer-head">
          <span className="id">[{receipt.id}]</span>
          <span className={`layer-tag ${layerClass(receipt.layer)}`}>{receipt.layer}</span>
          <span className={`badge ${receipt.mode === "LIVE" ? "live" : "snapshot"}`}>{receipt.mode}</span>
          <button className="close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>

        <div className="drawer-body">
          {receipt.detail && (
            <div className="receipt-field">
              <span className="k">Used for</span>
              <span className="v" style={{ fontFamily: "var(--sans)", color: "var(--text)" }}>
                {receipt.detail}
              </span>
            </div>
          )}

          <div className="receipt-field">
            <span className="k">Endpoint</span>
            <span className="v">
              <a href={receipt.endpoint} target="_blank" rel="noreferrer noopener">
                {receipt.endpoint}
              </a>
            </span>
          </div>

          <div className="receipt-field">
            <span className="k">Fetched</span>
            <span className="v">
              {receipt.fetched_at_utc} <span className="faint">({ago(receipt.fetched_at_utc)})</span>
            </span>
          </div>

          <div className="receipt-field">
            <span className="k">HTTP</span>
            <span
              className="v"
              style={{ color: receipt.http_status === 200 ? "var(--emerald)" : "var(--rose)" }}
            >
              {receipt.http_status ?? "—"} · {receipt.latency_ms}ms · {receipt.bytes.toLocaleString()} bytes
            </span>
          </div>

          <div className="receipt-field">
            <span className="k">Transport</span>
            <span className="v">{receipt.via_proxy ? "via proxy pool (racing nodes)" : "direct (loopback)"}</span>
          </div>

          <div>
            <div className="section-title" style={{ marginTop: 6 }}>Raw response SHA-256</div>
            <div className="hash-block">{receipt.sha256 || "(empty body)"}</div>
            <div className="field-hint" style={{ marginTop: 6 }}>
              Re-fetch the endpoint and hash the bytes to confirm the figure the report quoted.
            </div>
          </div>

          {receipt.raw_excerpt && Object.keys(receipt.raw_excerpt).length > 0 && (
            <div>
              <div className="section-title" style={{ marginTop: 6 }}>Trimmed payload</div>
              <pre className="json">{JSON.stringify(receipt.raw_excerpt, null, 2)}</pre>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
