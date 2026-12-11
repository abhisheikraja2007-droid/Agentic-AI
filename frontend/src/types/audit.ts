export interface SubsystemHealth {
  available: boolean;
}

export interface GeminiHealth {
  configured: boolean;
}

export interface HealthResponse {
  status: string;
  service: string;
  ledger: SubsystemHealth;
  checkpoint_store: SubsystemHealth;
  docker: SubsystemHealth;
  gemini: GeminiHealth;
}

export type HealthConnectionState = "CONNECTING" | "ONLINE" | "DEGRADED" | "OFFLINE";

export type ClaimType =
  | "afforestation"
  | "deforestation_prevention"
  | "captive_solar"
  | "emission_reduction"
  | (string & {});

export type QuantitativeUnit = "hectares" | "MW" | "trees" | "tCO2e" | (string & {});
export type AllocationGranularity = "site_specific" | "aggregated_unsplit" | (string & {});
export type ExtractionMode = "native_text" | "ocr" | (string & {});
export type RouteAction = "GEOSPATIAL_VERIFICATION" | "DOCUMENT_ONLY_CHECK" | (string & {});

export interface ExtractedClaim {
  claim_id: string;
  company_name: string;
  claim_type: ClaimType;
  quantitative_value: number;
  quantitative_unit: QuantitativeUnit;
  estimated_hectares: number | null;
  estimated_hectares_is_heuristic?: boolean;
  plantation_year: number | null;
  allocation_granularity: AllocationGranularity;
  site_name: string | null;
  state: string | null;
  district: string | null;
  page_number: number;
  exact_verbatim_quote: string;
  source_extraction_mode: ExtractionMode;
  route_action: RouteAction;
}

export interface UploadBrsrDiagnostics {
  pages_total: number;
  pages_scanned: number;
  pages_pre_filtered: number;
  ocr_pages: number;
  native_text_pages: number;
  rejected_claims: number;
  processing_duration_ms: number;
}

export interface UploadBrsrResponse {
  document_id: string;
  company_name: string;
  source_filename: string;
  extraction_mode: string;
  claim_count: number;
  claims: ExtractedClaim[];
  diagnostics: UploadBrsrDiagnostics;
}

export interface GeoJsonPolygon {
  type: "Polygon";
  coordinates: number[][][];
}

export interface GeoJsonMultiPolygon {
  type: "MultiPolygon";
  coordinates: number[][][][];
}

export type GeoJsonGeometry = GeoJsonPolygon | GeoJsonMultiPolygon;

export type GeometryConfidence =
  | "exact_boundary"
  | "osm_polygon"
  | "buffered_centroid"
  | "analyst_drawn_boundary"
  | "unresolved"
  | (string & {});

export type HitlStatus =
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "SUPERSEDED"
  | "FAILED"
  | (string & {});

export type Verdict =
  | "VERIFIED"
  | "PARTIAL_DISCREPANCY_REVIEW"
  | "NEEDS_EXACT_BOUNDARY"
  | "EARLY_STAGE_MONITORING"
  | "INSUFFICIENT_EVIDENCE"
  | "REQUIRES_MANUAL_REVIEW"
  | (string & {});

export interface GeometryProvenance {
  geometry: GeoJsonGeometry | null;
  geometry_confidence: GeometryConfidence;
  resolution_method: string;
  resolved_location_name: string | null;
  resolved_coordinates: [number, number] | null;
  estimated_area_hectares: number | null;
  source_reference: string | null;
  diagnostics: string[];
}

export interface GeometryRevision {
  audit_version: number;
  geometry_confidence: GeometryConfidence;
  resolution_method: string;
  geometry: GeoJsonGeometry | null;
  notes: string | null;
  created_at: string;
}

export interface SceneProvenanceItem {
  role: string;
  stac_item_ids: string[];
  collection: string;
  acquisition_date: string;
  platforms: string[];
  processing_baselines: string[];
  mean_tile_cloud_cover_pct: number;
  polygon_clear_pixel_pct: number;
  utm_epsg: number;
  target_crs: string;
  aoi_geojson_sha256: string;
  mgrs_tiles: string[];
  band_order: string[];
  resolution_m: number;
  date_shift_days: number;
}

export interface StagingProvenance {
  status?: string;
  date_shift_applied_days?: number;
  band_order?: string[];
  t1_file?: string;
  t2_file?: string;
  provenance?: {
    t1?: SceneProvenanceItem;
    t2?: SceneProvenanceItem;
  };
}

export interface SpectralMetrics {
  analysis_type?: string;
  crs?: string;
  pixel_area_ha?: number;
  valid_pixel_count?: number;
  total_aoi_pixel_count?: number;
  clear_pixel_coverage_pct?: number | null;
  t1_mean_ndvi?: number | null;
  t2_mean_ndvi?: number | null;
  delta_ndvi?: number | null;
  t1_vegetation_area_ha?: number | null;
  t2_vegetation_area_ha?: number | null;
  vegetation_gain_ha?: number | null;
  vegetation_loss_ha?: number | null;
  net_vegetation_change_ha?: number | null;
  t1_mean_ndbi?: number | null;
  t2_mean_ndbi?: number | null;
  t1_solar_candidate_area_ha?: number | null;
  t2_solar_candidate_area_ha?: number | null;
  solar_candidate_change_ha?: number | null;
  is_heuristic_solar_candidate?: boolean;
  generated_pngs?: string[];
}

export interface ExecutionProvenance {
  execution_mode: "docker_isolated" | "host_audit_fallback" | "skipped" | (string & {});
  docker_isolated: boolean;
  fallback_reason?: string;
  script_sha256?: string;
}

export interface ArtifactMetadata {
  filename: string;
  url: string;
}

export interface PreliminaryVerdict {
  claim_id: string;
  verdict: Verdict;
  confidence: number;
  rules_triggered: string[];
  reasons: string[];
  site_area_ratio: number | null;
}

export interface AuditDossier {
  audit_id: string;
  audit_version: number;
  document_id: string | null;
  source_filename: string | null;
  company_name: string | null;
  claim_id: string;
  claim_type: ClaimType;
  claim: ExtractedClaim | null;
  geometry_confidence: GeometryConfidence | null;
  resolution_method: string | null;
  geometry_provenance: GeometryProvenance | null;
  geometry_revisions: GeometryRevision[];
  staging_provenance: StagingProvenance | null;
  spectral_metrics: SpectralMetrics | null;
  execution_provenance: ExecutionProvenance | null;
  artifacts: ArtifactMetadata[];
  preliminary_verdict: PreliminaryVerdict | null;
  final_verdict: string | null;
  hitl_status: HitlStatus;
  analyst_decision: string | null;
  analyst_notes: string | null;
  dossier_hash: string | null;
  signature_mode: string | null;
  created_at: string;
  updated_at: string;
}

export type BenchmarkFixtureName = "bench_bhadla" | "bench_odisha" | "bench_mgrs_seam";

export interface AuditStartRequest {
  document_id: string;
  claim_id: string;
  explicit_geojson?: GeoJsonGeometry | null;
  explicit_geojson_path?: string | null;
  benchmark_staging_dir?: BenchmarkFixtureName | null;
  allow_host_fallback?: boolean;
  allow_network?: boolean;
}

export interface RerunPolygonRequest {
  geometry: GeoJsonPolygon;
  notes?: string;
}

export interface AuditDecisionRequest {
  decision: "APPROVED" | "REJECTED";
  analyst_notes: string;
}

export interface ApiErrorDetail {
  code?: string;
  message?: string;
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
  }
}
