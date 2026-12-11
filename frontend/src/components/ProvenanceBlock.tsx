import React, { useState } from "react";
import { Check, Copy, Fingerprint } from "lucide-react";
import type { AuditDossier } from "../types/audit";
import { formatTimestamp, truncateHash } from "../utils/formatting";
import { StatusBadge } from "./StatusBadge";

interface ProvenanceBlockProps {
  audit: AuditDossier;
}

const HashRow: React.FC<{ label: string; value: string | null | undefined }> = ({ label, value }) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="hash-row">
      <span className="muted">{label}</span>
      <div className="hash-val-wrap">
        <code className="mono" title={value ?? "Unavailable"}>
          {truncateHash(value, 10)}
        </code>
        {value && (
          <button
            type="button"
            className="icon-btn"
            onClick={() => void handleCopy()}
            aria-label={`Copy ${label}`}
            title={value}
          >
            {copied ? <Check size={12} className="text-green" /> : <Copy size={12} />}
          </button>
        )}
      </div>
    </div>
  );
};

export const ProvenanceBlock: React.FC<ProvenanceBlockProps> = ({ audit }) => {
  const t1 = audit.staging_provenance?.provenance?.t1;
  const t2 = audit.staging_provenance?.provenance?.t2;

  return (
    <section className="card-block" aria-label="Cryptographic Provenance Ledger">
      <div className="card-header">
        <div className="pane-title-row">
          <Fingerprint size={15} className="accent-amber" aria-hidden="true" />
          <h3>Provenance Ledger</h3>
        </div>
        <StatusBadge label={audit.signature_mode ?? "integrity_hash_only"} tone="neutral" mono />
      </div>

      <dl className="kv-grid">
        <dt>T1 Acquisition</dt>
        <dd className="mono">{t1?.acquisition_date ?? "N/A"}</dd>
        <dt>T2 Acquisition</dt>
        <dd className="mono">{t2?.acquisition_date ?? "N/A"}</dd>
        <dt>MGRS Tiles</dt>
        <dd className="mono">{t2?.mgrs_tiles?.join(", ") || t1?.mgrs_tiles?.join(", ") || "N/A"}</dd>
        <dt>Date Shift</dt>
        <dd className="mono">
          {audit.staging_provenance?.date_shift_applied_days !== undefined
            ? `${audit.staging_provenance.date_shift_applied_days}d`
            : "N/A"}
        </dd>
        <dt>Execution Mode</dt>
        <dd className="mono">{audit.execution_provenance?.execution_mode ?? "N/A"}</dd>
        <dt>Geometry Source</dt>
        <dd className="mono">{audit.resolution_method ?? "N/A"}</dd>
        <dt>STAC Items</dt>
        <dd className="mono">{t2?.stac_item_ids?.join(", ") || "N/A"}</dd>
        <dt>Updated</dt>
        <dd className="mono">{formatTimestamp(audit.updated_at)}</dd>
      </dl>

      <div className="hash-list">
        <HashRow label="aoi_geojson_sha256" value={t2?.aoi_geojson_sha256 ?? t1?.aoi_geojson_sha256} />
        <HashRow label="script_sha256" value={audit.execution_provenance?.script_sha256} />
        <HashRow label="dossier_hash" value={audit.dossier_hash} />
      </div>
    </section>
  );
};
