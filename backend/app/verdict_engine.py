from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Literal

VerdictState = Literal[
    "VERIFIED",
    "PARTIAL_DISCREPANCY_REVIEW",
    "NEEDS_EXACT_BOUNDARY",
    "EARLY_STAGE_MONITORING",
    "INSUFFICIENT_EVIDENCE",
    "REQUIRES_MANUAL_REVIEW",
]

ClaimType = Literal["afforestation", "captive_solar"]
GeometryConfidence = Literal["exact_boundary", "buffered_centroid", "unknown"]
AllocationGranularity = Literal["site_specific", "aggregated_unsplit", "unknown"]


class VerdictValidationError(ValueError):
    pass


@dataclass(frozen=True)
class VerdictInput:
    claim_id: str
    claim_type: ClaimType
    claimed_area_ha: float | None
    claim_age_months: int | None
    geometry_confidence: GeometryConfidence | None
    allocation_granularity: AllocationGranularity | None
    t1_mean_ndvi: float | None
    t2_mean_ndvi: float | None
    delta_ndvi: float | None
    t1_vegetation_area_ha: float | None
    t2_vegetation_area_ha: float | None
    vegetation_gain_ha: float | None
    vegetation_loss_ha: float | None
    t2_solar_candidate_area_ha: float | None
    clear_pixel_coverage_pct: float | None
    temporal_pair_complete: bool = True
    osm_solar_overlap: bool | Literal["UNKNOWN"] = "UNKNOWN"
    ground_truth_verified: bool = True
    min_clear_coverage_pct: float = 75.0
    inter_annual_doy_skew_days: int | None = None
    max_doy_skew_days: int = 35


@dataclass(frozen=True)
class EvidenceCompleteness:
    satellite_evidence: Literal["COMPLETE", "INCOMPLETE", "INVALID"]
    disclosure_evidence: Literal["COMPLETE", "PARTIAL", "MISSING"]
    geographic_evidence: Literal["EXACT", "UNCERTAIN", "MISSING"]
    osm_evidence: Literal["CONFIRMED", "ABSENT", "UNKNOWN"]


@dataclass(frozen=True)
class VerdictResult:
    claim_id: str
    verdict: VerdictState
    confidence: float
    rules_triggered: list[str]
    reasons: list[str]
    evidence: EvidenceCompleteness
    site_area_ratio: float | None


def _is_finite(val: float | None) -> bool:
    return val is not None and isinstance(val, (int, float)) and math.isfinite(float(val))


def _validate_non_negative(name: str, val: float | int | None) -> None:
    if val is None:
        return
    if not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        return
    if float(val) < 0.0:
        raise VerdictValidationError(f"{name} cannot be negative: {val}")


def evaluate_verdict(inp: VerdictInput) -> VerdictResult:
    _validate_non_negative("claimed_area_ha", inp.claimed_area_ha)
    _validate_non_negative("claim_age_months", inp.claim_age_months)
    _validate_non_negative("t1_vegetation_area_ha", inp.t1_vegetation_area_ha)
    _validate_non_negative("t2_vegetation_area_ha", inp.t2_vegetation_area_ha)
    _validate_non_negative("vegetation_gain_ha", inp.vegetation_gain_ha)
    _validate_non_negative("vegetation_loss_ha", inp.vegetation_loss_ha)
    _validate_non_negative("t2_solar_candidate_area_ha", inp.t2_solar_candidate_area_ha)

    rules_triggered: list[str] = []
    reasons: list[str] = []

    geo_ev: Literal["EXACT", "UNCERTAIN", "MISSING"] = (
        "EXACT"
        if inp.geometry_confidence == "exact_boundary"
        else ("UNCERTAIN" if inp.geometry_confidence == "buffered_centroid" else "MISSING")
    )
    disc_ev: Literal["COMPLETE", "PARTIAL", "MISSING"] = (
        "COMPLETE"
        if (inp.claimed_area_ha is not None and inp.allocation_granularity == "site_specific")
        else ("PARTIAL" if inp.allocation_granularity == "aggregated_unsplit" else "MISSING")
    )
    osm_ev: Literal["CONFIRMED", "ABSENT", "UNKNOWN"] = (
        "CONFIRMED"
        if inp.osm_solar_overlap is True
        else ("ABSENT" if inp.osm_solar_overlap is False else "UNKNOWN")
    )

    core_metrics_ok = (
        _is_finite(inp.t1_mean_ndvi)
        and _is_finite(inp.t2_mean_ndvi)
        and _is_finite(inp.delta_ndvi)
        and _is_finite(inp.clear_pixel_coverage_pct)
    )
    if inp.claim_type == "afforestation":
        core_metrics_ok = core_metrics_ok and _is_finite(inp.t2_vegetation_area_ha)
    elif inp.claim_type == "captive_solar":
        core_metrics_ok = core_metrics_ok and _is_finite(inp.t2_solar_candidate_area_ha)

    if not inp.temporal_pair_complete or not core_metrics_ok:
        sat_ev: Literal["COMPLETE", "INCOMPLETE", "INVALID"] = "INVALID" if not core_metrics_ok else "INCOMPLETE"
        reasons.append("Missing, NaN/Inf, or incomplete satellite temporal pair metrics.")
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="INSUFFICIENT_EVIDENCE",
            confidence=0.15,
            rules_triggered=["GATE_MISSING_OR_INVALID_METRICS"],
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, disc_ev, geo_ev, osm_ev),
            site_area_ratio=None,
        )

    assert inp.clear_pixel_coverage_pct is not None
    if inp.clear_pixel_coverage_pct < inp.min_clear_coverage_pct:
        reasons.append(
            f"Clear pixel coverage {inp.clear_pixel_coverage_pct:.2f}% < {inp.min_clear_coverage_pct:.2f}%."
        )
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="INSUFFICIENT_EVIDENCE",
            confidence=0.25,
            rules_triggered=["GATE_INSUFFICIENT_CLEAR_COVERAGE"],
            reasons=reasons,
            evidence=EvidenceCompleteness("INCOMPLETE", disc_ev, geo_ev, osm_ev),
            site_area_ratio=None,
        )

    sat_ev = "COMPLETE"

    if inp.geometry_confidence in (None, "unknown"):
        reasons.append("Geometry confidence is missing or unknown.")
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="INSUFFICIENT_EVIDENCE",
            confidence=0.30,
            rules_triggered=["GATE_MISSING_GEOMETRY_CONFIDENCE"],
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, disc_ev, "MISSING", osm_ev),
            site_area_ratio=None,
        )

    if inp.allocation_granularity in (None, "unknown"):
        reasons.append("Allocation granularity is missing or unknown.")
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="INSUFFICIENT_EVIDENCE",
            confidence=0.30,
            rules_triggered=["GATE_MISSING_ALLOCATION_GRANULARITY"],
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, "MISSING", geo_ev, osm_ev),
            site_area_ratio=None,
        )

    if inp.geometry_confidence == "buffered_centroid":
        rules_triggered.append("RULE_A_BUFFERED_CENTROID")
        reasons.append("Geometry is a buffered centroid rather than an exact site boundary.")
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="NEEDS_EXACT_BOUNDARY",
            confidence=0.40,
            rules_triggered=rules_triggered,
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, disc_ev, geo_ev, osm_ev),
            site_area_ratio=None,
        )

    if inp.allocation_granularity == "aggregated_unsplit":
        rules_triggered.append("RULE_C_AGGREGATED_UNSPLIT")
        reasons.append("Corporate disclosure is aggregated/unsplit; site-level hectare-ratio penalty skipped.")
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="PARTIAL_DISCREPANCY_REVIEW",
            confidence=0.55,
            rules_triggered=rules_triggered,
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, disc_ev, geo_ev, osm_ev),
            site_area_ratio=None,
        )

    assert inp.delta_ndvi is not None
    if (
        inp.claim_type == "afforestation"
        and inp.claim_age_months is not None
        and inp.claim_age_months < 18
        and (-0.02 <= inp.delta_ndvi <= 0.04)
    ):
        rules_triggered.append("RULE_B_EARLY_STAGE_AFFORESTATION")
        reasons.append(
            f"Afforestation claim age {inp.claim_age_months}m < 18m with delta_ndvi={inp.delta_ndvi:.4f} in [-0.02, 0.04]."
        )
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="EARLY_STAGE_MONITORING",
            confidence=0.65,
            rules_triggered=rules_triggered,
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, disc_ev, geo_ev, osm_ev),
            site_area_ratio=None,
        )

    if not inp.ground_truth_verified:
        rules_triggered.append("GATE_UNVERIFIED_GROUND_TRUTH")
        reasons.append("Benchmark geometry is synthetic/unverified ground truth; requires manual review.")
        return VerdictResult(
            claim_id=inp.claim_id,
            verdict="REQUIRES_MANUAL_REVIEW",
            confidence=0.45,
            rules_triggered=rules_triggered,
            reasons=reasons,
            evidence=EvidenceCompleteness(sat_ev, disc_ev, geo_ev, osm_ev),
            site_area_ratio=None,
        )

    site_ratio: float | None = None
    verdict: VerdictState
    confidence: float

    if inp.claim_type == "afforestation":
        assert inp.t2_vegetation_area_ha is not None
        if inp.claimed_area_ha is not None and inp.claimed_area_ha > 0:
            site_ratio = round(inp.t2_vegetation_area_ha / inp.claimed_area_ha, 4)
            if site_ratio >= 0.70 and inp.delta_ndvi > 0.0:
                verdict = "VERIFIED"
                confidence = 0.85
                reasons.append(f"Measured vegetation ratio {site_ratio:.2f} >= 0.70 with positive delta_ndvi={inp.delta_ndvi:.4f}.")
                if inp.inter_annual_doy_skew_days is not None and inp.inter_annual_doy_skew_days > inp.max_doy_skew_days:
                    rules_triggered.append("RULE_E_PHENOLOGY_DOY_SKEW")
                    verdict = "PARTIAL_DISCREPANCY_REVIEW"
                    confidence = min(confidence, 0.60)
                    reasons.append(
                        f"Inter-annual day-of-year skew ({inp.inter_annual_doy_skew_days}d > {inp.max_doy_skew_days}d) risks seasonal/monsoon phenology bias; verdict capped."
                    )
            else:
                verdict = "PARTIAL_DISCREPANCY_REVIEW"
                confidence = 0.60
                reasons.append(f"Measured vegetation ratio {site_ratio:.2f} or delta_ndvi={inp.delta_ndvi:.4f} requires review.")
        else:
            verdict = "REQUIRES_MANUAL_REVIEW"
            confidence = 0.50
            reasons.append("Claimed area missing for site-specific afforestation comparison.")
    else:
        assert inp.t2_solar_candidate_area_ha is not None
        if inp.claimed_area_ha is not None and inp.claimed_area_ha > 0:
            site_ratio = round(inp.t2_solar_candidate_area_ha / inp.claimed_area_ha, 4)
            if site_ratio >= 0.40:
                verdict = "VERIFIED"
                confidence = 0.82
                reasons.append(f"Spectral solar candidate area ratio {site_ratio:.2f} >= 0.40.")
            else:
                verdict = "PARTIAL_DISCREPANCY_REVIEW"
                confidence = 0.55
                reasons.append(f"Spectral solar candidate area ratio {site_ratio:.2f} < 0.40.")
        elif inp.t2_solar_candidate_area_ha > 0.0:
            verdict = "VERIFIED"
            confidence = 0.78
            reasons.append(f"Detected {inp.t2_solar_candidate_area_ha:.2f} ha spectral solar candidate.")
        else:
            verdict = "PARTIAL_DISCREPANCY_REVIEW"
            confidence = 0.50
            reasons.append("Zero spectral solar candidate area detected.")

        if inp.osm_solar_overlap is False and verdict == "VERIFIED":
            rules_triggered.append("RULE_D_CAPTIVE_SOLAR_NO_OSM_CAP")
            verdict = "PARTIAL_DISCREPANCY_REVIEW"
            confidence = min(confidence, 0.65)
            reasons.append("Captive solar claim has explicit osm_solar_overlap=False; verdict capped at PARTIAL_DISCREPANCY_REVIEW.")

    return VerdictResult(
        claim_id=inp.claim_id,
        verdict=verdict,
        confidence=confidence,
        rules_triggered=rules_triggered,
        reasons=reasons,
        evidence=EvidenceCompleteness(sat_ev, disc_ev, geo_ev, osm_ev),
        site_area_ratio=site_ratio,
    )


class AuditLedger:
    def __init__(self, db_path: str | Path = Path("data/audit_ledger.db")) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS analyses (
                    analysis_id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL,
                    claim_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    final_verdict TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS metrics (
                    analysis_id TEXT PRIMARY KEY REFERENCES analyses(analysis_id) ON DELETE CASCADE,
                    t1_mean_ndvi REAL,
                    t2_mean_ndvi REAL,
                    delta_ndvi REAL,
                    vegetation_area_ha REAL,
                    vegetation_gain_ha REAL,
                    vegetation_loss_ha REAL,
                    solar_candidate_area_ha REAL,
                    osm_solar_overlap TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    additional_metrics_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provenance (
                    analysis_id TEXT PRIMARY KEY REFERENCES analyses(analysis_id) ON DELETE CASCADE,
                    t1_manifest_sha256 TEXT NOT NULL,
                    t2_manifest_sha256 TEXT NOT NULL,
                    aoi_sha256 TEXT NOT NULL,
                    script_sha256 TEXT NOT NULL,
                    source_item_ids TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS execution_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_id TEXT NOT NULL REFERENCES analyses(analysis_id) ON DELETE CASCADE,
                    attempt_number INTEGER NOT NULL,
                    exit_code INTEGER NOT NULL,
                    stdout TEXT NOT NULL,
                    stderr TEXT NOT NULL,
                    execution_duration_ms INTEGER NOT NULL,
                    repair_status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    company_name TEXT NOT NULL,
                    source_filename TEXT NOT NULL,
                    pdf_path TEXT NOT NULL,
                    extraction_mode TEXT NOT NULL,
                    diagnostics_json TEXT NOT NULL,
                    claims_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_runs (
                    audit_id TEXT PRIMARY KEY,
                    audit_version INTEGER NOT NULL,
                    thread_id TEXT NOT NULL,
                    document_id TEXT,
                    source_filename TEXT,
                    company_name TEXT,
                    claim_id TEXT NOT NULL,
                    claim_type TEXT NOT NULL,
                    claim_json TEXT NOT NULL,
                    geometry_confidence TEXT,
                    resolution_method TEXT,
                    geometry_provenance_json TEXT,
                    staging_dir TEXT,
                    staging_manifest_json TEXT,
                    spectral_metrics_json TEXT,
                    execution_provenance_json TEXT,
                    artifact_files_json TEXT,
                    preliminary_verdict_json TEXT,
                    final_verdict TEXT,
                    hitl_status TEXT NOT NULL,
                    analyst_decision TEXT,
                    analyst_notes TEXT,
                    dossier_hash TEXT,
                    signature_mode TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS geometry_revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_id TEXT NOT NULL,
                    audit_version INTEGER NOT NULL,
                    geometry_confidence TEXT NOT NULL,
                    resolution_method TEXT NOT NULL,
                    geometry_json TEXT,
                    notes TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_analyses_claim ON analyses(claim_id);
                CREATE INDEX IF NOT EXISTS idx_exec_logs_analysis ON execution_logs(analysis_id);
                CREATE INDEX IF NOT EXISTS idx_audit_runs_claim ON audit_runs(claim_id);
                CREATE INDEX IF NOT EXISTS idx_audit_runs_status ON audit_runs(hitl_status);
                CREATE INDEX IF NOT EXISTS idx_geom_rev_audit ON geometry_revisions(audit_id);
                """
            )
            conn.commit()
        finally:
            conn.close()

    def record_audit_run(
        self,
        analysis_id: str,
        claim_id: str,
        claim_type: str,
        status: str,
        verdict: VerdictResult,
        metrics: dict[str, Any],
        manifest: dict[str, Any],
        script_sha256: str,
        attempt_logs: list[dict[str, Any]],
    ) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        prov = manifest.get("provenance") or {}
        t1_prov = prov.get("t1") or {}
        t2_prov = prov.get("t2") or {}

        t1_sha = hashlib.sha256(json.dumps(t1_prov, sort_keys=True).encode("utf-8")).hexdigest()
        t2_sha = hashlib.sha256(json.dumps(t2_prov, sort_keys=True).encode("utf-8")).hexdigest()
        aoi_sha = str(t2_prov.get("aoi_geojson_sha256") or t1_prov.get("aoi_geojson_sha256") or "")
        item_ids = list(t1_prov.get("stac_item_ids", [])) + list(t2_prov.get("stac_item_ids", []))

        osm_val = verdict.evidence.osm_evidence
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                INSERT OR REPLACE INTO analyses (analysis_id, claim_id, claim_type, created_at, status, final_verdict)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (analysis_id, claim_id, claim_type, now_utc, status, verdict.verdict),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO metrics (
                    analysis_id, t1_mean_ndvi, t2_mean_ndvi, delta_ndvi,
                    vegetation_area_ha, vegetation_gain_ha, vegetation_loss_ha,
                    solar_candidate_area_ha, osm_solar_overlap, confidence, additional_metrics_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis_id,
                    metrics.get("t1_mean_ndvi"),
                    metrics.get("t2_mean_ndvi"),
                    metrics.get("delta_ndvi"),
                    metrics.get("t2_vegetation_area_ha"),
                    metrics.get("vegetation_gain_ha"),
                    metrics.get("vegetation_loss_ha"),
                    metrics.get("t2_solar_candidate_area_ha"),
                    osm_val,
                    verdict.confidence,
                    json.dumps(metrics, sort_keys=True),
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO provenance (
                    analysis_id, t1_manifest_sha256, t2_manifest_sha256,
                    aoi_sha256, script_sha256, source_item_ids, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis_id,
                    t1_sha,
                    t2_sha,
                    aoi_sha,
                    script_sha256,
                    json.dumps(item_ids),
                    now_utc,
                ),
            )
            conn.execute("DELETE FROM execution_logs WHERE analysis_id = ?", (analysis_id,))
            for log in attempt_logs:
                conn.execute(
                    """
                    INSERT INTO execution_logs (
                        analysis_id, attempt_number, exit_code, stdout, stderr, execution_duration_ms, repair_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_id,
                        int(log["attempt_number"]),
                        int(log["exit_code"]),
                        str(log.get("stdout", "")),
                        str(log.get("stderr", "")),
                        int(log.get("execution_duration_ms", 0)),
                        str(log.get("repair_status", "none")),
                    ),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_document(
        self,
        document_id: str,
        company_name: str,
        source_filename: str,
        pdf_path: str,
        extraction_mode: str,
        diagnostics: dict[str, Any],
        claims: list[dict[str, Any]],
    ) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                INSERT OR REPLACE INTO documents (
                    document_id, company_name, source_filename, pdf_path,
                    extraction_mode, diagnostics_json, claims_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    company_name,
                    source_filename,
                    pdf_path,
                    extraction_mode,
                    json.dumps(diagnostics),
                    json.dumps(claims),
                    now_utc,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT document_id, company_name, source_filename, pdf_path,
                       extraction_mode, diagnostics_json, claims_json, created_at
                FROM documents WHERE document_id = ?
                """,
                (document_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "document_id": row[0],
                "company_name": row[1],
                "source_filename": row[2],
                "pdf_path": row[3],
                "extraction_mode": row[4],
                "diagnostics": json.loads(row[5]),
                "claims": json.loads(row[6]),
                "created_at": row[7],
            }
        finally:
            conn.close()

    def save_audit_run(self, record: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                INSERT OR REPLACE INTO audit_runs (
                    audit_id, audit_version, thread_id, document_id, source_filename,
                    company_name, claim_id, claim_type, claim_json,
                    geometry_confidence, resolution_method, geometry_provenance_json,
                    staging_dir, staging_manifest_json, spectral_metrics_json,
                    execution_provenance_json, artifact_files_json,
                    preliminary_verdict_json, final_verdict, hitl_status,
                    analyst_decision, analyst_notes, dossier_hash, signature_mode,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["audit_id"],
                    int(record["audit_version"]),
                    record["thread_id"],
                    record.get("document_id"),
                    record.get("source_filename"),
                    record.get("company_name"),
                    record["claim_id"],
                    record["claim_type"],
                    json.dumps(record.get("claim") or {}),
                    record.get("geometry_confidence"),
                    record.get("resolution_method"),
                    json.dumps(record.get("geometry_provenance") or {}),
                    record.get("staging_dir"),
                    json.dumps(record.get("staging_manifest") or {}),
                    json.dumps(record.get("spectral_metrics") or {}),
                    json.dumps(record.get("execution_provenance") or {}),
                    json.dumps(record.get("artifact_files") or []),
                    json.dumps(record.get("preliminary_verdict") or {}),
                    record.get("final_verdict"),
                    record["hitl_status"],
                    record.get("analyst_decision"),
                    record.get("analyst_notes"),
                    record.get("dossier_hash"),
                    record.get("signature_mode"),
                    record["created_at"],
                    record["updated_at"],
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_audit_run(self, audit_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT audit_id, audit_version, thread_id, document_id, source_filename,
                       company_name, claim_id, claim_type, claim_json,
                       geometry_confidence, resolution_method, geometry_provenance_json,
                       staging_dir, staging_manifest_json, spectral_metrics_json,
                       execution_provenance_json, artifact_files_json,
                       preliminary_verdict_json, final_verdict, hitl_status,
                       analyst_decision, analyst_notes, dossier_hash, signature_mode,
                       created_at, updated_at
                FROM audit_runs WHERE audit_id = ?
                """,
                (audit_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "audit_id": row[0],
                "audit_version": row[1],
                "thread_id": row[2],
                "document_id": row[3],
                "source_filename": row[4],
                "company_name": row[5],
                "claim_id": row[6],
                "claim_type": row[7],
                "claim": json.loads(row[8]),
                "geometry_confidence": row[9],
                "resolution_method": row[10],
                "geometry_provenance": json.loads(row[11]),
                "staging_dir": row[12],
                "staging_manifest": json.loads(row[13]),
                "spectral_metrics": json.loads(row[14]),
                "execution_provenance": json.loads(row[15]),
                "artifact_files": json.loads(row[16]),
                "preliminary_verdict": json.loads(row[17]),
                "final_verdict": row[18],
                "hitl_status": row[19],
                "analyst_decision": row[20],
                "analyst_notes": row[21],
                "dossier_hash": row[22],
                "signature_mode": row[23],
                "created_at": row[24],
                "updated_at": row[25],
            }
        finally:
            conn.close()

    def save_geometry_revision(
        self,
        audit_id: str,
        audit_version: int,
        geometry_confidence: str,
        resolution_method: str,
        geometry: dict[str, Any] | None,
        notes: str | None = None,
    ) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                INSERT INTO geometry_revisions (
                    audit_id, audit_version, geometry_confidence, resolution_method,
                    geometry_json, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    audit_version,
                    geometry_confidence,
                    resolution_method,
                    json.dumps(geometry) if geometry is not None else None,
                    notes,
                    now_utc,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_geometry_revisions(self, audit_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT audit_version, geometry_confidence, resolution_method, geometry_json, notes, created_at
                FROM geometry_revisions WHERE audit_id = ? ORDER BY audit_version ASC, id ASC
                """,
                (audit_id,),
            ).fetchall()
            return [
                {
                    "audit_version": r[0],
                    "geometry_confidence": r[1],
                    "resolution_method": r[2],
                    "geometry": json.loads(r[3]) if r[3] else None,
                    "notes": r[4],
                    "created_at": r[5],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def update_hitl_decision(
        self,
        audit_id: str,
        hitl_status: str,
        final_verdict: str,
        analyst_decision: str,
        analyst_notes: str,
        dossier_hash: str,
        signature_mode: str,
    ) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            cur = conn.execute(
                """
                UPDATE audit_runs
                SET hitl_status = ?, final_verdict = ?, analyst_decision = ?,
                    analyst_notes = ?, dossier_hash = ?, signature_mode = ?, updated_at = ?
                WHERE audit_id = ? AND hitl_status = 'PENDING_APPROVAL'
                """,
                (
                    hitl_status,
                    final_verdict,
                    analyst_decision,
                    analyst_notes,
                    dossier_hash,
                    signature_mode,
                    now_utc,
                    audit_id,
                ),
            )
            if cur.rowcount != 1:
                raise ValueError(f"Audit {audit_id} is not in PENDING_APPROVAL state")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
