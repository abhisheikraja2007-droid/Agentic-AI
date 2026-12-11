import React from "react";
import { History } from "lucide-react";
import type { GeometryRevision } from "../types/audit";
import { formatTimestamp } from "../utils/formatting";
import { StatusBadge } from "./StatusBadge";

interface RevisionHistoryProps {
  revisions: GeometryRevision[];
  activeVersion: number;
  selectedVersion: number | null;
  onSelectRevision: (version: number) => void;
}

export const RevisionHistory: React.FC<RevisionHistoryProps> = ({
  revisions,
  activeVersion,
  selectedVersion,
  onSelectRevision,
}) => {
  if (revisions.length === 0) return null;

  return (
    <section className="card-block" aria-label="Geometry Revision History">
      <div className="card-header">
        <div className="pane-title-row">
          <History size={15} className="accent-amber" aria-hidden="true" />
          <h3>Revision History</h3>
        </div>
        <StatusBadge label={`${revisions.length} rev`} tone="neutral" mono />
      </div>

      <div className="revision-list">
        {revisions.map((rev) => {
          const isSelected = (selectedVersion ?? activeVersion) === rev.audit_version;
          const isLatest = rev.audit_version === activeVersion;
          return (
            <button
              key={`${rev.audit_version}-${rev.created_at}`}
              type="button"
              className={`revision-item ${isSelected ? "revision-active" : ""}`}
              onClick={() => onSelectRevision(rev.audit_version)}
            >
              <div className="revision-top">
                <span className="mono">
                  v{rev.audit_version} {isLatest ? "(active)" : "(historical)"}
                </span>
                <StatusBadge label={rev.geometry_confidence} tone={isLatest ? "amber" : "neutral"} mono />
              </div>
              <div className="revision-bot">
                <span className="muted">{rev.resolution_method}</span>
                <span className="mono muted">{formatTimestamp(rev.created_at)}</span>
              </div>
              {rev.notes && <p className="revision-note">{rev.notes}</p>}
            </button>
          );
        })}
      </div>
    </section>
  );
};
