import React from "react";
import { FileText, Play, Quote } from "lucide-react";
import type { ExtractedClaim, UploadBrsrResponse } from "../types/audit";
import { LoadingState } from "./LoadingState";
import { StatusBadge, type BadgeTone } from "./StatusBadge";

interface ClaimInspectorPaneProps {
  document: UploadBrsrResponse | null;
  claims: ExtractedClaim[];
  selectedClaimId: string | null;
  uploading: boolean;
  runningAudit: boolean;
  onSelectClaim: (claimId: string) => void;
  onRunAudit: () => void;
}

function claimTone(type: string): BadgeTone {
  if (type === "captive_solar") return "amber";
  if (type === "afforestation" || type === "deforestation_prevention") return "green";
  if (type === "emission_reduction") return "cyan";
  return "neutral";
}

export const ClaimInspectorPane: React.FC<ClaimInspectorPaneProps> = ({
  document,
  claims,
  selectedClaimId,
  uploading,
  runningAudit,
  onSelectClaim,
  onRunAudit,
}) => {
  const selectedClaim = claims.find((c) => c.claim_id === selectedClaimId) ?? null;

  return (
    <aside className="pane left-pane" aria-label="Claim Queue and Citation Inspector">
      <div className="pane-header">
        <div className="pane-title-row">
          <FileText size={15} className="accent-amber" aria-hidden="true" />
          <h2>Claim Queue</h2>
        </div>
        {document && (
          <StatusBadge label={`${claims.length} claims`} tone="neutral" mono />
        )}
      </div>

      {uploading && <LoadingState message="Extracting BRSR claims…" />}

      {!document && !uploading && (
        <div className="empty-state">
          <p>No BRSR document loaded.</p>
          <p className="muted">Upload a PDF or select a repository BRSR report above to inspect verbatim claims.</p>
        </div>
      )}

      {document && (
        <div className="doc-meta-strip">
          <span className="mono">{document.source_filename}</span>
          <span className="muted">
            {document.diagnostics.pages_total}p · {document.diagnostics.pages_pre_filtered} filtered · {document.extraction_mode}
          </span>
        </div>
      )}

      <div className="claim-list" role="listbox" aria-label="Extracted Claims">
        {claims.map((c) => {
          const active = c.claim_id === selectedClaimId;
          return (
            <button
              key={c.claim_id}
              type="button"
              role="option"
              aria-selected={active}
              className={`claim-item ${active ? "claim-item-active" : ""}`}
              onClick={() => onSelectClaim(c.claim_id)}
            >
              <div className="claim-item-top">
                <span className="mono claim-id">{c.claim_id}</span>
                <StatusBadge label={c.claim_type.toUpperCase()} tone={claimTone(c.claim_type)} />
              </div>
              <div className="claim-item-mid">
                <strong>
                  {c.quantitative_value.toLocaleString()} {c.quantitative_unit}
                </strong>
                <span className="muted">p.{c.page_number} · {c.source_extraction_mode}</span>
              </div>
              <div className="claim-item-bot">
                <span className="muted">{c.allocation_granularity}</span>
                <span className="mono route-tag">{c.route_action}</span>
              </div>
            </button>
          );
        })}
      </div>

      {selectedClaim && (
        <section className="citation-box" aria-label="Verbatim Citation Inspector">
          <div className="citation-header">
            <Quote size={14} className="accent-amber" aria-hidden="true" />
            <span>Verbatim Citation · p.{selectedClaim.page_number}</span>
            <StatusBadge label={selectedClaim.source_extraction_mode} tone="neutral" mono />
          </div>
          <blockquote className="verbatim-quote">{selectedClaim.exact_verbatim_quote}</blockquote>

          <dl className="kv-grid">
            <dt>Site</dt>
            <dd>{selectedClaim.site_name ?? "Not specified"}</dd>
            <dt>State / District</dt>
            <dd>
              {[selectedClaim.district, selectedClaim.state].filter(Boolean).join(", ") || "Not specified"}
            </dd>
            <dt>Plantation Year</dt>
            <dd>{selectedClaim.plantation_year ?? "N/A"}</dd>
            <dt>Est. Hectares</dt>
            <dd>
              {selectedClaim.estimated_hectares !== null
                ? `${selectedClaim.estimated_hectares} ha${selectedClaim.estimated_hectares_is_heuristic ? " (heuristic)" : ""}`
                : "N/A"}
            </dd>
            <dt>Route</dt>
            <dd className="mono">{selectedClaim.route_action}</dd>
          </dl>

          <button
            type="button"
            className="btn-amber full-width"
            disabled={runningAudit}
            onClick={onRunAudit}
          >
            <Play size={14} aria-hidden="true" />
            {runningAudit
              ? "Executing Audit…"
              : selectedClaim.route_action === "DOCUMENT_ONLY_CHECK"
                ? "Run Document-Only Audit"
                : "Run Geospatial Audit"}
          </button>
        </section>
      )}
    </aside>
  );
};
