import React from "react";
import { ClaimInspectorPane } from "./components/ClaimInspectorPane";
import { ErrorState } from "./components/ErrorState";
import { GeoMapWorkspace } from "./components/GeoMapWorkspace";
import { HitlDossierPane } from "./components/HitlDossierPane";
import { TopTelemetryBar } from "./components/TopTelemetryBar";
import { useAudit } from "./hooks/useAudit";
import { useHealth } from "./hooks/useHealth";

export function App(): React.ReactElement {
  const health = useHealth(8000);
  const {
    document,
    claims,
    selectedClaimId,
    audit,
    selectedRevisionVersion,
    uploading,
    runningAudit,
    submittingDecision,
    error,
    selectClaim,
    selectRevision,
    handleUploadBrsr,
    handleStartAudit,
    handleLaunchBenchmark,
    handleRerunPolygon,
    handleDecision,
    clearError,
  } = useAudit();

  return (
    <div className="workstation-shell">
      <TopTelemetryBar
        health={health}
        audit={audit}
        uploading={uploading}
        runningAudit={runningAudit}
        onUploadBrsr={handleUploadBrsr}
        onLaunchBenchmark={handleLaunchBenchmark}
      />

      {error && <ErrorState message={error} onDismiss={clearError} />}

      <div className="workstation-grid">
        <ClaimInspectorPane
          document={document}
          claims={claims}
          selectedClaimId={selectedClaimId}
          uploading={uploading}
          runningAudit={runningAudit}
          onSelectClaim={selectClaim}
          onRunAudit={() => void handleStartAudit({ allowHostFallback: true })}
        />

        <GeoMapWorkspace
          audit={audit}
          selectedRevisionVersion={selectedRevisionVersion}
          runningAudit={runningAudit}
          onRerunPolygon={handleRerunPolygon}
        />

        <HitlDossierPane
          audit={audit}
          selectedRevisionVersion={selectedRevisionVersion}
          runningAudit={runningAudit}
          submittingDecision={submittingDecision}
          onSelectRevision={selectRevision}
          onSubmitDecision={handleDecision}
        />
      </div>
    </div>
  );
}

export default App;
