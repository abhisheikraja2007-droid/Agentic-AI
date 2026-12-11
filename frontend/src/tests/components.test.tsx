import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ArtifactViewer } from "../components/ArtifactViewer";
import { ClaimInspectorPane } from "../components/ClaimInspectorPane";
import { HitlDossierPane } from "../components/HitlDossierPane";
import { TopTelemetryBar } from "../components/TopTelemetryBar";
import type { AuditDossier, ExtractedClaim } from "../types/audit";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const SAMPLE_CLAIM: ExtractedClaim = {
  claim_id: "CLM-1",
  company_name: "Tata Power",
  claim_type: "captive_solar",
  quantitative_value: 25,
  quantitative_unit: "MW",
  estimated_hectares: 45,
  estimated_hectares_is_heuristic: true,
  plantation_year: 2022,
  allocation_granularity: "site_specific",
  site_name: "Bhadla Solar Park",
  state: "Rajasthan",
  district: null,
  page_number: 12,
  exact_verbatim_quote: "Commissioned 25 MW captive solar at Bhadla Solar Park.",
  source_extraction_mode: "native_text",
  route_action: "GEOSPATIAL_VERIFICATION",
};

function makeDossier(overrides: Partial<AuditDossier> = {}): AuditDossier {
  return {
    audit_id: "audit_abc123",
    audit_version: 1,
    document_id: "doc_1",
    source_filename: "report.pdf",
    company_name: "Tata Power",
    claim_id: "CLM-1",
    claim_type: "captive_solar",
    claim: SAMPLE_CLAIM,
    geometry_confidence: "exact_boundary",
    resolution_method: "explicit_geojson",
    geometry_provenance: null,
    geometry_revisions: [
      {
        audit_version: 1,
        geometry_confidence: "buffered_centroid",
        resolution_method: "nominatim_buffer",
        geometry: null,
        notes: "Initial",
        created_at: "2026-12-11T10:00:00Z",
      },
      {
        audit_version: 2,
        geometry_confidence: "analyst_drawn_boundary",
        resolution_method: "analyst_redraw",
        geometry: null,
        notes: "Exact polygon",
        created_at: "2026-12-11T10:05:00Z",
      },
    ],
    staging_provenance: {
      date_shift_applied_days: 0,
      provenance: {
        t1: {
          role: "t1",
          stac_item_ids: ["S2_T1"],
          collection: "sentinel-2-l2a",
          acquisition_date: "2023-02-15",
          platforms: ["sentinel-2b"],
          processing_baselines: ["05.09"],
          mean_tile_cloud_cover_pct: 2,
          polygon_clear_pixel_pct: 100,
          utm_epsg: 32642,
          target_crs: "EPSG:32642",
          aoi_geojson_sha256: "a".repeat(64),
          mgrs_tiles: ["42RYR"],
          band_order: ["B02"],
          resolution_m: 10,
          date_shift_days: 0,
        },
        t2: {
          role: "t2",
          stac_item_ids: ["S2_T2"],
          collection: "sentinel-2-l2a",
          acquisition_date: "2025-02-15",
          platforms: ["sentinel-2b"],
          processing_baselines: ["05.11"],
          mean_tile_cloud_cover_pct: 1,
          polygon_clear_pixel_pct: 100,
          utm_epsg: 32642,
          target_crs: "EPSG:32642",
          aoi_geojson_sha256: "a".repeat(64),
          mgrs_tiles: ["42RYR"],
          band_order: ["B02"],
          resolution_m: 10,
          date_shift_days: 0,
        },
      },
    },
    spectral_metrics: {
      t1_mean_ndvi: 0.12,
      t2_mean_ndvi: 0.18,
      delta_ndvi: null,
      t1_vegetation_area_ha: 10,
      t2_vegetation_area_ha: 12,
      vegetation_gain_ha: 2,
      vegetation_loss_ha: 0,
      t2_solar_candidate_area_ha: 3.09,
      clear_pixel_coverage_pct: 100,
      is_heuristic_solar_candidate: true,
    },
    execution_provenance: {
      execution_mode: "host_audit_fallback",
      docker_isolated: false,
      script_sha256: "b".repeat(64),
    },
    artifacts: [{ filename: "t1_true_color.png", url: "/audit/audit_abc123/artifacts/t1_true_color.png" }],
    preliminary_verdict: {
      claim_id: "CLM-1",
      verdict: "PARTIAL_DISCREPANCY_REVIEW",
      confidence: 0.65,
      rules_triggered: ["RULE_D_CAPTIVE_SOLAR_NO_OSM_CAP"],
      reasons: ["OSM overlap is False."],
      site_area_ratio: 0.5,
    },
    final_verdict: null,
    hitl_status: "PENDING_APPROVAL",
    analyst_decision: null,
    analyst_notes: null,
    dossier_hash: "c".repeat(64),
    signature_mode: "integrity_hash_only",
    created_at: "2026-12-11T10:00:00Z",
    updated_at: "2026-12-11T10:05:00Z",
    ...overrides,
  };
}

describe("Workstation UI components", () => {
  it("renders telemetry online/stale state and host fallback badge", () => {
    render(
      <TopTelemetryBar
        health={{
          connectionState: "OFFLINE",
          data: {
            status: "ok",
            service: "esg-geo-auditor",
            ledger: { available: true },
            checkpoint_store: { available: true },
            docker: { available: false },
            gemini: { configured: false },
          },
          lastCheckedAt: "2026-12-11T10:00:00Z",
          stale: true,
          error: "Offline",
        }}
        audit={makeDossier()}
        uploading={false}
        runningAudit={false}
        onUploadBrsr={vi.fn()}
        onLaunchBenchmark={vi.fn()}
      />,
    );
    expect(screen.getByText("OFFLINE")).toBeInTheDocument();
    expect(screen.getByText("STALE")).toBeInTheDocument();
    expect(screen.getByText("HOST_AUDIT_FALLBACK")).toBeInTheDocument();
  });

  it("renders claim queue and exact verbatim quote", () => {
    render(
      <ClaimInspectorPane
        document={{
          document_id: "doc_1",
          company_name: "Tata Power",
          source_filename: "tata.pdf",
          extraction_mode: "offline_deterministic",
          claim_count: 1,
          claims: [SAMPLE_CLAIM],
          diagnostics: {
            pages_total: 617,
            pages_scanned: 617,
            pages_pre_filtered: 223,
            ocr_pages: 0,
            native_text_pages: 617,
            rejected_claims: 0,
            processing_duration_ms: 1000,
          },
        }}
        claims={[SAMPLE_CLAIM]}
        selectedClaimId="CLM-1"
        uploading={false}
        runningAudit={false}
        onSelectClaim={vi.fn()}
        onRunAudit={vi.fn()}
      />,
    );
    expect(screen.getByText("Commissioned 25 MW captive solar at Bhadla Solar Park.")).toBeInTheDocument();
  });

  it("blocks approval on NEEDS_EXACT_BOUNDARY, renders null metrics as N/A, switches revisions, and locks after approval", async () => {
    const onRev = vi.fn();
    const onDecision = vi.fn().mockResolvedValue(true);

    const { rerender } = render(
      <HitlDossierPane
        audit={makeDossier({
          audit_version: 2,
          preliminary_verdict: {
            claim_id: "CLM-1",
            verdict: "NEEDS_EXACT_BOUNDARY",
            confidence: 0.4,
            rules_triggered: ["RULE_A_BUFFERED_CENTROID"],
            reasons: ["Buffered centroid."],
            site_area_ratio: null,
          },
        })}
        selectedRevisionVersion={2}
        runningAudit={false}
        submittingDecision={false}
        onSelectRevision={onRev}
        onSubmitDecision={onDecision}
      />,
    );

    expect(screen.getAllByText("N/A").length).toBeGreaterThanOrEqual(1);
    const approveBtn = screen.getByRole("button", { name: /Approve & Sign Dossier/i });
    expect(approveBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /v1 \(historical\)/i }));
    expect(onRev).toHaveBeenCalledWith(1);

    rerender(
      <HitlDossierPane
        audit={makeDossier({ hitl_status: "APPROVED", final_verdict: "PARTIAL_DISCREPANCY_REVIEW", analyst_notes: "Signed" })}
        selectedRevisionVersion={2}
        runningAudit={false}
        submittingDecision={false}
        onSelectRevision={onRev}
        onSubmitDecision={onDecision}
      />,
    );
    expect(screen.queryByRole("button", { name: /Approve & Sign Dossier/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Signed/)).toBeInTheDocument();
  });

  it("handles artifact allowlist and fetch error in ArtifactViewer", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response("Not found", { status: 404 }));
    render(
      <ArtifactViewer
        auditId="audit_abc123"
        artifacts={[
          { filename: "t1_true_color.png", url: "/audit/audit_abc123/artifacts/t1_true_color.png" },
          { filename: "malicious.exe", url: "/audit/audit_abc123/artifacts/malicious.exe" },
        ]}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText(/unavailable \(HTTP 404\)/i)).toBeInTheDocument();
    });
  });
});
