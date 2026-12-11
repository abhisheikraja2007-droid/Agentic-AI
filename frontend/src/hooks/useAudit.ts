import { useCallback, useRef, useState } from "react";
import {
  getAudit,
  rerunPolygon,
  startAudit,
  submitDecision,
  uploadBrsr,
} from "../api/client";
import type {
  AuditDossier,
  BenchmarkFixtureName,
  ExtractedClaim,
  GeoJsonPolygon,
  UploadBrsrResponse,
} from "../types/audit";

export interface UseAuditResult {
  document: UploadBrsrResponse | null;
  claims: ExtractedClaim[];
  selectedClaimId: string | null;
  audit: AuditDossier | null;
  selectedRevisionVersion: number | null;
  uploading: boolean;
  runningAudit: boolean;
  submittingDecision: boolean;
  error: string | null;
  selectClaim: (claimId: string) => void;
  selectRevision: (version: number) => void;
  handleUploadBrsr: (params: { companyName: string; file?: File; relativePath?: string; useGemini?: boolean }) => Promise<void>;
  handleStartAudit: (opts?: { benchmarkFixture?: BenchmarkFixtureName; allowHostFallback?: boolean; allowNetwork?: boolean }) => Promise<void>;
  handleLaunchBenchmark: (fixture: BenchmarkFixtureName, allowHostFallback?: boolean) => Promise<void>;
  handleRerunPolygon: (geometry: GeoJsonPolygon, notes: string) => Promise<boolean>;
  handleDecision: (decision: "APPROVED" | "REJECTED", analystNotes: string) => Promise<boolean>;
  clearError: () => void;
}

export function useAudit(): UseAuditResult {
  const [document, setDocument] = useState<UploadBrsrResponse | null>(null);
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null);
  const [audit, setAudit] = useState<AuditDossier | null>(null);
  const [selectedRevisionVersion, setSelectedRevisionVersion] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [runningAudit, setRunningAudit] = useState(false);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reqSeqRef = useRef(0);

  const clearError = useCallback(() => setError(null), []);

  const selectClaim = useCallback((claimId: string) => {
    setSelectedClaimId(claimId);
  }, []);

  const selectRevision = useCallback((version: number) => {
    setSelectedRevisionVersion(version);
  }, []);

  const handleUploadBrsr = useCallback(
    async (params: { companyName: string; file?: File; relativePath?: string; useGemini?: boolean }) => {
      setUploading(true);
      setError(null);
      try {
        const res = await uploadBrsr(params);
        setDocument(res);
        setSelectedClaimId(res.claims.length > 0 ? res.claims[0].claim_id : null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to extract BRSR claims.");
      } finally {
        setUploading(false);
      }
    },
    [],
  );

  const handleStartAudit = useCallback(
    async (opts?: { benchmarkFixture?: BenchmarkFixtureName; allowHostFallback?: boolean; allowNetwork?: boolean }) => {
      if (!document || !selectedClaimId) {
        setError("Upload a BRSR report and select a claim before starting an audit.");
        return;
      }
      const seq = ++reqSeqRef.current;
      setRunningAudit(true);
      setError(null);
      try {
        const started = await startAudit({
          document_id: document.document_id,
          claim_id: selectedClaimId,
          benchmark_staging_dir: opts?.benchmarkFixture ?? null,
          allow_host_fallback: opts?.allowHostFallback ?? false,
          allow_network: opts?.allowNetwork ?? true,
        });
        const fresh = await getAudit(started.audit_id);
        if (seq !== reqSeqRef.current) return;
        setAudit(fresh);
        setSelectedRevisionVersion(fresh.audit_version);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setError(err instanceof Error ? err.message : "Failed to run geospatial audit.");
      } finally {
        if (seq === reqSeqRef.current) setRunningAudit(false);
      }
    },
    [document, selectedClaimId],
  );

  const handleLaunchBenchmark = useCallback(
    async (fixture: BenchmarkFixtureName, allowHostFallback = true) => {
      const seq = ++reqSeqRef.current;
      setRunningAudit(true);
      setError(null);
      try {
        let doc = document;
        if (!doc) {
          doc = await uploadBrsr({
            companyName: "Tata Power",
            relativePath: "Tata_Power_Integrated_Annual_Report_2024_25.pdf",
            useGemini: false,
          });
          if (seq !== reqSeqRef.current) return;
          setDocument(doc);
        }
        const preferredType = fixture === "bench_bhadla" ? "captive_solar" : "afforestation";
        const claim = doc.claims.find((c) => c.claim_type === preferredType) ?? doc.claims[0];
        if (!claim) {
          throw new Error("No eligible claims found in benchmark BRSR document.");
        }
        setSelectedClaimId(claim.claim_id);

        const geojsonPathMap: Record<BenchmarkFixtureName, string> = {
          bench_bhadla: "data/benchmark_geojson/bhadla_solar.geojson",
          bench_odisha: "data/benchmark_geojson/odisha_forest_test.geojson",
          bench_mgrs_seam: "data/benchmark_geojson/mgrs_seam_test.geojson",
        };
        const started = await startAudit({
          document_id: doc.document_id,
          claim_id: claim.claim_id,
          explicit_geojson_path: geojsonPathMap[fixture],
          benchmark_staging_dir: fixture,
          allow_host_fallback: allowHostFallback,
          allow_network: false,
        });
        const fresh = await getAudit(started.audit_id);
        if (seq !== reqSeqRef.current) return;
        setAudit(fresh);
        setSelectedRevisionVersion(fresh.audit_version);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setError(err instanceof Error ? err.message : `Failed to launch benchmark ${fixture}.`);
      } finally {
        if (seq === reqSeqRef.current) setRunningAudit(false);
      }
    },
    [document],
  );

  const handleRerunPolygon = useCallback(
    async (geometry: GeoJsonPolygon, notes: string): Promise<boolean> => {
      if (!audit) return false;
      const seq = ++reqSeqRef.current;
      setRunningAudit(true);
      setError(null);
      try {
        const updated = await rerunPolygon(audit.audit_id, { geometry, notes });
        const fresh = await getAudit(updated.audit_id);
        if (seq !== reqSeqRef.current) return false;
        setAudit(fresh);
        setSelectedRevisionVersion(fresh.audit_version);
        return true;
      } catch (err) {
        if (seq !== reqSeqRef.current) return false;
        setError(err instanceof Error ? err.message : "Failed to rerun audit with analyst polygon.");
        return false;
      } finally {
        if (seq === reqSeqRef.current) setRunningAudit(false);
      }
    },
    [audit],
  );

  const handleDecision = useCallback(
    async (decision: "APPROVED" | "REJECTED", analystNotes: string): Promise<boolean> => {
      if (!audit) return false;
      setSubmittingDecision(true);
      setError(null);
      try {
        const updated = await submitDecision(audit.audit_id, {
          decision,
          analyst_notes: analystNotes,
        });
        const fresh = await getAudit(updated.audit_id);
        setAudit(fresh);
        return true;
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to submit analyst decision.");
        return false;
      } finally {
        setSubmittingDecision(false);
      }
    },
    [audit],
  );

  return {
    document,
    claims: document?.claims ?? [],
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
  };
}
