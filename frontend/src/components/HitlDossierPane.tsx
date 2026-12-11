import React, { useState } from "react";
import { CheckCircle2, ClipboardCheck, XCircle } from "lucide-react";
import type { AuditDossier } from "../types/audit";
import { ProvenanceBlock } from "./ProvenanceBlock";
import { RevisionHistory } from "./RevisionHistory";
import { StatusBadge } from "./StatusBadge";
import { VerdictCard } from "./VerdictCard";

interface HitlDossierPaneProps {
  audit: AuditDossier | null;
  selectedRevisionVersion: number | null;
  runningAudit: boolean;
  submittingDecision: boolean;
  onSelectRevision: (version: number) => void;
  onSubmitDecision: (decision: "APPROVED" | "REJECTED", analystNotes: string) => Promise<boolean>;
}

export const HitlDossierPane: React.FC<HitlDossierPaneProps> = ({
  audit,
  selectedRevisionVersion,
  runningAudit,
  submittingDecision,
  onSelectRevision,
  onSubmitDecision,
}) => {
  const [notes, setNotes] = useState("");

  if (!audit) {
    return (
      <aside className="pane right-pane" aria-label="Verdict and HITL Sign-Off">
        <div className="pane-header">
          <div className="pane-title-row">
            <ClipboardCheck size={15} className="accent-amber" aria-hidden="true" />
            <h2>Dossier &amp; HITL</h2>
          </div>
        </div>
        <div className="empty-state">
          <p>No active audit dossier.</p>
          <p className="muted">Start an audit or launch a benchmark to review deterministic verdicts and sign off.</p>
        </div>
      </aside>
    );
  }

  const isPending = audit.hitl_status === "PENDING_APPROVAL";
  const needsExact = audit.preliminary_verdict?.verdict === "NEEDS_EXACT_BOUNDARY";
  const canApprove = isPending && !needsExact && !runningAudit && !submittingDecision;
  const canReject = isPending && !runningAudit && !submittingDecision;

  return (
    <aside className="pane right-pane" aria-label="Verdict and HITL Sign-Off">
      <div className="pane-header">
        <div className="pane-title-row">
          <ClipboardCheck size={15} className="accent-amber" aria-hidden="true" />
          <h2>Dossier &amp; HITL</h2>
        </div>
        <StatusBadge label={`v${audit.audit_version}`} tone="neutral" mono />
      </div>

      <VerdictCard audit={audit} />

      <RevisionHistory
        revisions={audit.geometry_revisions}
        activeVersion={audit.audit_version}
        selectedVersion={selectedRevisionVersion}
        onSelectRevision={onSelectRevision}
      />

      <ProvenanceBlock audit={audit} />

      <section className="card-block hitl-box" aria-label="Analyst Sign-Off">
        <div className="card-header">
          <h3>Analyst Sign-Off</h3>
          <StatusBadge
            label={audit.hitl_status}
            tone={audit.hitl_status === "APPROVED" ? "green" : audit.hitl_status === "REJECTED" ? "red" : "amber"}
            mono
          />
        </div>

        {isPending ? (
          <>
            {needsExact && (
              <p className="inline-warn">
                Approval is blocked until an exact site boundary is drawn and re-evaluated.
              </p>
            )}
            <label htmlFor="analyst-notes" className="control-label">
              Analyst Review Notes
            </label>
            <textarea
              id="analyst-notes"
              className="notes-textarea"
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Document verification evidence or discrepancy notes…"
            />
            <div className="hitl-actions">
              <button
                type="button"
                className="btn-approve"
                disabled={!canApprove}
                onClick={() => void onSubmitDecision("APPROVED", notes)}
              >
                <CheckCircle2 size={14} aria-hidden="true" />
                {submittingDecision ? "Submitting…" : "Approve & Sign Dossier"}
              </button>
              <button
                type="button"
                className="btn-reject"
                disabled={!canReject}
                onClick={() => void onSubmitDecision("REJECTED", notes)}
              >
                <XCircle size={14} aria-hidden="true" />
                Reject Flag
              </button>
            </div>
          </>
        ) : (
          <div className="decision-locked">
            <p>
              <strong>Final Verdict:</strong> <span className="mono">{audit.final_verdict ?? audit.hitl_status}</span>
            </p>
            <p className="muted">
              <strong>Notes:</strong> {audit.analyst_notes || "None recorded"}
            </p>
          </div>
        )}
      </section>
    </aside>
  );
};
