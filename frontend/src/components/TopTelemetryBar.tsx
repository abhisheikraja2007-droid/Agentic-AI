import React, { useRef, useState } from "react";
import { Activity, Database, FileUp, Play, ShieldAlert, Terminal } from "lucide-react";
import type { HealthState } from "../hooks/useHealth";
import type { AuditDossier, BenchmarkFixtureName } from "../types/audit";
import { formatTimestamp } from "../utils/formatting";
import { StatusBadge, type BadgeTone } from "./StatusBadge";

interface TopTelemetryBarProps {
  health: HealthState;
  audit: AuditDossier | null;
  uploading: boolean;
  runningAudit: boolean;
  onUploadBrsr: (params: { companyName: string; file?: File; relativePath?: string; useGemini?: boolean }) => Promise<void>;
  onLaunchBenchmark: (fixture: BenchmarkFixtureName, allowHostFallback?: boolean) => Promise<void>;
}

const MAX_PDF_BYTES = 60 * 1024 * 1024;

export const TopTelemetryBar: React.FC<TopTelemetryBarProps> = ({
  health,
  audit,
  uploading,
  runningAudit,
  onUploadBrsr,
  onLaunchBenchmark,
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [companyName, setCompanyName] = useState("Tata Power");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [selectedBenchmark, setSelectedBenchmark] = useState<BenchmarkFixtureName>("bench_bhadla");
  const [selectedPresetPdf, setSelectedPresetPdf] = useState<string>("");

  const connTone: BadgeTone =
    health.connectionState === "ONLINE"
      ? "green"
      : health.connectionState === "DEGRADED"
        ? "amber"
        : health.connectionState === "OFFLINE"
          ? "red"
          : "neutral";

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setFileError(null);
    const f = e.target.files?.[0] ?? null;
    if (!f) {
      setSelectedFile(null);
      return;
    }
    if (!f.name.toLowerCase().endsWith(".pdf")) {
      setFileError("Only .pdf files are accepted.");
      setSelectedFile(null);
      return;
    }
    if (f.size > MAX_PDF_BYTES) {
      setFileError("File exceeds 60 MB upload limit.");
      setSelectedFile(null);
      return;
    }
    setSelectedFile(f);
  };

  const handleCustomUpload = async () => {
    if (!selectedFile) return;
    await onUploadBrsr({
      companyName: companyName.trim() || "Corporate Issuer",
      file: selectedFile,
      useGemini: true,
    });
  };

  const handlePresetLoad = async (relPath: string) => {
    setSelectedPresetPdf(relPath);
    if (!relPath) return;
    const company = relPath.includes("ITC") ? "ITC Limited" : "Tata Power";
    setCompanyName(company);
    await onUploadBrsr({
      companyName: company,
      relativePath: relPath,
      useGemini: false,
    });
  };

  const execMode = audit?.execution_provenance?.execution_mode;
  const execLabel =
    execMode === "docker_isolated"
      ? "DOCKER_ISOLATED"
      : execMode === "host_audit_fallback"
        ? "HOST_AUDIT_FALLBACK"
        : execMode === "skipped"
          ? "SKIPPED"
          : null;

  return (
    <header className="telemetry-bar">
      <div className="telemetry-row">
        <div className="brand-block">
          <Terminal size={18} className="accent-amber" aria-hidden="true" />
          <div>
            <h1 className="brand-title">ESG GEO AUDITOR</h1>
            <span className="brand-sub">Analyst Compliance Workstation</span>
          </div>
        </div>

        <div className="subsystem-strip" aria-label="Backend Telemetry">
          <StatusBadge label={health.connectionState} tone={connTone} mono />
          {health.stale && <StatusBadge label="STALE" tone="amber" mono />}
          {health.data && (
            <>
              <span className="subsystem-chip">
                <Database size={12} aria-hidden="true" />
                Ledger: <strong>{health.data.ledger.available ? "OK" : "DOWN"}</strong>
              </span>
              <span className="subsystem-chip">
                <Activity size={12} aria-hidden="true" />
                Checkpointer: <strong>{health.data.checkpoint_store.available ? "OK" : "DOWN"}</strong>
              </span>
              <span className="subsystem-chip">
                Docker: <strong>{health.data.docker.available ? "AVAILABLE" : "UNAVAILABLE"}</strong>
              </span>
              <span className="subsystem-chip">
                Gemini: <strong>{health.data.gemini.configured ? "CONFIGURED" : "NOT_CONFIGURED"}</strong>
              </span>
            </>
          )}
          <span className="telemetry-time mono" title="Last successful health check">
            {health.lastCheckedAt ? formatTimestamp(health.lastCheckedAt) : "Not checked"}
          </span>
        </div>

        {audit && (
          <div className="active-audit-strip">
            <StatusBadge label={audit.audit_id} tone="amber" mono />
            <StatusBadge label={`v${audit.audit_version}`} tone="neutral" mono />
            {execLabel && (
              <StatusBadge
                label={execLabel}
                tone={execLabel === "DOCKER_ISOLATED" ? "green" : execLabel === "HOST_AUDIT_FALLBACK" ? "amber" : "neutral"}
                mono
              />
            )}
          </div>
        )}
      </div>

      <div className="controls-row">
        <div className="control-group">
          <label htmlFor="company-input" className="control-label">
            Issuer
          </label>
          <input
            id="company-input"
            type="text"
            className="text-input"
            value={companyName}
            onChange={(e) => setCompanyName(e.target.value)}
            placeholder="Company name"
          />

          <label htmlFor="preset-brsr-select" className="control-label">
            Repo BRSR
          </label>
          <select
            id="preset-brsr-select"
            className="select-input"
            value={selectedPresetPdf}
            disabled={uploading || runningAudit}
            onChange={(e) => void handlePresetLoad(e.target.value)}
          >
            <option value="">Select repository BRSR…</option>
            <option value="ITC_Report_and_Accounts_2025.pdf">ITC FY 2024-25 (412p)</option>
            <option value="Tata_Power_Integrated_Annual_Report_2024_25.pdf">Tata Power FY 2024-25 (617p)</option>
          </select>

          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,application/pdf"
            className="sr-only"
            id="brsr-file-upload"
            onChange={handleFileChange}
          />
          <button
            type="button"
            className="btn-secondary"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            <FileUp size={14} aria-hidden="true" />
            {selectedFile ? `${selectedFile.name} (${(selectedFile.size / 1024 / 1024).toFixed(1)} MB)` : "Choose PDF"}
          </button>
          {selectedFile && (
            <button
              type="button"
              className="btn-primary"
              disabled={uploading}
              onClick={() => void handleCustomUpload()}
            >
              {uploading ? "Extracting…" : "Upload & Extract"}
            </button>
          )}
          {fileError && (
            <span className="inline-error">
              <ShieldAlert size={13} aria-hidden="true" /> {fileError}
            </span>
          )}
        </div>

        <div className="control-group">
          <label htmlFor="benchmark-select" className="control-label">
            Benchmark
          </label>
          <select
            id="benchmark-select"
            className="select-input"
            value={selectedBenchmark}
            disabled={runningAudit || uploading}
            onChange={(e) => setSelectedBenchmark(e.target.value as BenchmarkFixtureName)}
          >
            <option value="bench_bhadla">bench_bhadla (Solar)</option>
            <option value="bench_odisha">bench_odisha (Forest)</option>
            <option value="bench_mgrs_seam">bench_mgrs_seam (MGRS)</option>
          </select>
          <button
            type="button"
            className="btn-amber"
            disabled={runningAudit || uploading}
            onClick={() => void onLaunchBenchmark(selectedBenchmark, true)}
          >
            <Play size={13} aria-hidden="true" />
            {runningAudit ? "Running…" : "Launch Benchmark"}
          </button>
        </div>
      </div>
    </header>
  );
};
