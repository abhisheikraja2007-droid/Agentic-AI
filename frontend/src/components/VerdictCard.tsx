import React from "react";
import { ShieldCheck } from "lucide-react";
import type { AuditDossier } from "../types/audit";
import { describeRuleCode, formatMetric } from "../utils/formatting";
import { StatusBadge, type BadgeTone } from "./StatusBadge";

interface VerdictCardProps {
  audit: AuditDossier;
}

function verdictTone(verdict: string | undefined): BadgeTone {
  if (verdict === "VERIFIED") return "green";
  if (verdict === "NEEDS_EXACT_BOUNDARY" || verdict === "PARTIAL_DISCREPANCY_REVIEW" || verdict === "EARLY_STAGE_MONITORING") {
    return "amber";
  }
  if (verdict === "INSUFFICIENT_EVIDENCE" || verdict === "REQUIRES_MANUAL_REVIEW") return "red";
  return "neutral";
}

export const VerdictCard: React.FC<VerdictCardProps> = ({ audit }) => {
  const prelim = audit.preliminary_verdict;
  const m = audit.spectral_metrics;

  return (
    <section className="card-block" aria-label="Deterministic Verdict and Metrics">
      <div className="card-header">
        <div className="pane-title-row">
          <ShieldCheck size={15} className="accent-amber" aria-hidden="true" />
          <h3>Deterministic Verdict</h3>
        </div>
        <StatusBadge label={audit.hitl_status} tone={audit.hitl_status === "APPROVED" ? "green" : audit.hitl_status === "REJECTED" ? "red" : "amber"} mono />
      </div>

      {prelim ? (
        <>
          <div className="verdict-banner">
            <StatusBadge label={prelim.verdict} tone={verdictTone(prelim.verdict)} mono />
            <span className="mono confidence-pill">
              Confidence: {prelim.confidence.toFixed(2)}
            </span>
          </div>

          {prelim.rules_triggered.length > 0 && (
            <div className="rule-list">
              <span className="section-label">Triggered Guardrails</span>
              {prelim.rules_triggered.map((code) => (
                <div key={code} className="rule-item">
                  <span className="mono rule-code">{code}</span>
                  <span className="muted">{describeRuleCode(code)}</span>
                </div>
              ))}
            </div>
          )}

          {prelim.reasons.length > 0 && (
            <ul className="reason-list">
              {prelim.reasons.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p className="muted">Preliminary verdict unavailable.</p>
      )}

      <div className="metrics-section">
        <span className="section-label">Derived Spectral Metrics</span>
        <dl className="kv-grid">
          <dt>T1 / T2 Mean NDVI</dt>
          <dd className="mono">
            {formatMetric(m?.t1_mean_ndvi, 4)} / {formatMetric(m?.t2_mean_ndvi, 4)}
          </dd>
          <dt>Delta NDVI</dt>
          <dd className="mono">{formatMetric(m?.delta_ndvi, 4)}</dd>
          <dt>Vegetation Area (T1 → T2)</dt>
          <dd className="mono">
            {formatMetric(m?.t1_vegetation_area_ha, 2, "ha")} → {formatMetric(m?.t2_vegetation_area_ha, 2, "ha")}
          </dd>
          <dt>Veg Gain / Loss</dt>
          <dd className="mono">
            +{formatMetric(m?.vegetation_gain_ha, 2, "ha")} / -{formatMetric(m?.vegetation_loss_ha, 2, "ha")}
          </dd>
          <dt>Solar Candidate (T2)</dt>
          <dd className="mono">
            {formatMetric(m?.t2_solar_candidate_area_ha, 2, "ha")}
            {m?.is_heuristic_solar_candidate ? " (heuristic)" : ""}
          </dd>
          <dt>Clear Pixel Coverage</dt>
          <dd className="mono">{formatMetric(m?.clear_pixel_coverage_pct, 2, "%")}</dd>
          <dt>Site Area Ratio</dt>
          <dd className="mono">{formatMetric(prelim?.site_area_ratio, 2)}</dd>
        </dl>
      </div>
    </section>
  );
};
