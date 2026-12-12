from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
from typing import Any, Literal, Optional, TypedDict
import uuid

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pyproj import Geod
from shapely.geometry import shape

from app.doc_resolver import (
    ExtractedClaim,
    GeometryResolution,
    extract_claims_from_pdf,
    resolve_claim_geometry,
    to_verdict_input,
)
from app.geo_stager import stage_anniversary_pair
from app.sandbox_runner import (
    execute_validated_script_host_audit,
    query_osm_solar_overlap,
    run_sandbox_analysis,
)
from app.verdict_engine import AuditLedger, evaluate_verdict

logger = logging.getLogger(__name__)

APPROVED_BENCHMARK_DIRS: frozenset[str] = frozenset(
    {"bench_bhadla", "bench_odisha", "bench_mgrs_seam"}
)
MAX_POLYGON_COORDS = 10000


class AuditError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class AuditState(TypedDict, total=False):
    audit_id: str
    audit_version: int
    thread_id: str
    document_id: Optional[str]
    source_filename: Optional[str]
    pdf_path: Optional[str]
    company_name: Optional[str]
    claim: Optional[dict[str, Any]]
    claim_id: Optional[str]
    extraction_result: Optional[dict[str, Any]]
    explicit_geojson_path: Optional[str]
    analyst_geometry: Optional[dict[str, Any]]
    geometry_resolution: Optional[dict[str, Any]]
    geometry_confidence: Optional[str]
    route_action: Optional[str]
    benchmark_staging_dir: Optional[str]
    staging_dir: Optional[str]
    staging_manifest: Optional[dict[str, Any]]
    staging_mode: Optional[str]
    allow_host_fallback: bool
    allow_network: bool
    sandbox_result: Optional[dict[str, Any]]
    execution_provenance: Optional[dict[str, Any]]
    spectral_metrics: Optional[dict[str, Any]]
    diagnostic_artifacts: Optional[list[str]]
    osm_solar_overlap: Any
    preliminary_verdict: Optional[dict[str, Any]]
    final_verdict: Optional[str]
    hitl_status: Optional[str]
    analyst_id: Optional[str]
    analyst_decision: Optional[str]
    analyst_notes: Optional[str]
    errors: list[str]
    warnings: list[str]
    started_at: str
    updated_at: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_dossier_hash(dossier: dict[str, Any]) -> tuple[str, str]:
    payload = {k: v for k, v in dossier.items() if k not in {"dossier_hash", "signature_mode"}}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    hmac_key = os.getenv("DOSSIER_HMAC_KEY", "").strip()
    if hmac_key:
        sig = hmac.new(hmac_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
        return sig, "hmac_sha256"
    return hashlib.sha256(canonical).hexdigest(), "integrity_hash_only"


def validate_epsg4326_polygon(geometry: dict[str, Any]) -> tuple[dict[str, Any], float, tuple[float, float]]:
    if not isinstance(geometry, dict):
        raise AuditError("INVALID_GEOMETRY", "Geometry must be a GeoJSON object", 422)
    gtype = geometry.get("type")
    if gtype not in ("Polygon", "MultiPolygon"):
        raise AuditError("INVALID_GEOMETRY", f"Geometry type must be Polygon or MultiPolygon, got {gtype}", 422)

    coords = geometry.get("coordinates")
    if not coords:
        raise AuditError("INVALID_GEOMETRY", "Geometry coordinates are empty", 422)

    def _check_ring(ring: list[Any], count_acc: list[int]) -> None:
        if len(ring) < 4:
            raise AuditError("INVALID_GEOMETRY", "Polygon ring must have at least 4 coordinates", 422)
        if ring[0] != ring[-1]:
            raise AuditError("INVALID_GEOMETRY", "Polygon ring must be closed", 422)
        for pt in ring:
            count_acc[0] += 1
            if count_acc[0] > MAX_POLYGON_COORDS:
                raise AuditError("INVALID_GEOMETRY", f"Polygon exceeds {MAX_POLYGON_COORDS} coordinates", 422)
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                raise AuditError("INVALID_GEOMETRY", "Invalid coordinate tuple", 422)
            lon, lat = float(pt[0]), float(pt[1])
            if not (math.isfinite(lon) and math.isfinite(lat)):
                raise AuditError("INVALID_GEOMETRY", "Non-finite coordinates", 422)
            if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
                raise AuditError("INVALID_GEOMETRY", f"Coordinates out of EPSG:4326 bounds: {(lon, lat)}", 422)

    total_pts = [0]
    if gtype == "Polygon":
        for ring in coords:
            _check_ring(ring, total_pts)
    else:
        for poly in coords:
            for ring in poly:
                _check_ring(ring, total_pts)

    geom = shape(geometry)
    if geom.is_empty or not geom.is_valid or geom.area <= 0.0:
        raise AuditError("INVALID_GEOMETRY", "Polygon is invalid, empty, or self-intersecting", 422)

    geod = Geod(ellps="WGS84")
    area_m2, _ = geod.geometry_area_perimeter(geom)
    area_ha = round(abs(area_m2) / 10000.0, 4)
    c = geom.centroid
    return geometry, area_ha, (round(c.x, 6), round(c.y, 6))


def create_sqlite_checkpointer(db_path: str | Path) -> tuple[SqliteSaver, sqlite3.Connection]:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    saver = SqliteSaver(conn)
    saver.setup()
    return saver, conn


def build_audit_graph(
    checkpointer: Any,
    ledger: AuditLedger,
    staging_root: str | Path = Path("data/staging"),
    benchmark_root: str | Path = Path("data/staging"),
):
    staging_base = Path(staging_root).resolve()
    bench_base = Path(benchmark_root).resolve()

    def node_extract_claims(state: AuditState) -> dict[str, Any]:
        if state.get("claim"):
            claim_obj = ExtractedClaim(**state["claim"])
            return {
                "claim": claim_obj.model_dump(),
                "claim_id": claim_obj.claim_id,
                "route_action": claim_obj.route_action,
                "updated_at": _utc_now(),
            }

        pdf_path = state.get("pdf_path")
        company_name = state.get("company_name") or "UnknownCompany"
        target_claim_id = state.get("claim_id")
        if not pdf_path or not Path(pdf_path).exists():
            raise AuditError("DOCUMENT_NOT_FOUND", f"PDF not found: {pdf_path}", 404)

        ext = extract_claims_from_pdf(pdf_path, company_name=company_name, use_gemini=True, ocr_enabled=True)
        claims = ext.accepted_claims
        if not claims:
            raise AuditError("CLAIM_NOT_FOUND", "No verified claims extracted from PDF", 404)

        if target_claim_id:
            matches = [c for c in claims if c.claim_id == target_claim_id]
            if not matches:
                raise AuditError("CLAIM_NOT_FOUND", f"Claim {target_claim_id} not found in PDF", 404)
            selected = matches[0]
        elif len(claims) == 1:
            selected = claims[0]
        else:
            raise AuditError("CLAIM_NOT_FOUND", "Multiple claims extracted; explicit claim_id is required", 400)

        return {
            "claim": selected.model_dump(),
            "claim_id": selected.claim_id,
            "route_action": selected.route_action,
            "extraction_result": {
                "extraction_mode": ext.extraction_mode,
                "total_page_count": ext.total_page_count,
                "pages_pre_filtered": ext.pages_pre_filtered,
                "ocr_page_count": ext.ocr_page_count,
                "rejected_claim_count": ext.rejected_claim_count,
            },
            "updated_at": _utc_now(),
        }

    def node_resolve_geometry(state: AuditState) -> dict[str, Any]:
        claim_obj = ExtractedClaim(**state["claim"])  # type: ignore[arg-type]
        analyst_geom = state.get("analyst_geometry")
        if analyst_geom is not None:
            valid_geom, area_ha, coords = validate_epsg4326_polygon(analyst_geom)
            analyst_id = (state.get("analyst_id") or "local_analyst").strip() or "local_analyst"
            diags = [f"Validated EPSG:4326 analyst-drawn polygon ({area_ha:.2f} ha) by {analyst_id}."]
            warnings = list(state.get("warnings") or [])
            if claim_obj.estimated_hectares and claim_obj.estimated_hectares > 0:
                ratio = area_ha / claim_obj.estimated_hectares
                diags.append(f"Analyst area-to-claimed ratio: {ratio:.2f}x (claimed/est {claim_obj.estimated_hectares:.2f} ha).")
                if ratio > 3.0 or ratio < 0.2:
                    flag = f"REDRAW_AREA_SKEW_FLAG: analyst polygon ({area_ha:.2f} ha) diverges {ratio:.2f}x from claimed {claim_obj.estimated_hectares:.2f} ha."
                    diags.append(flag)
                    warnings.append(flag)
            res_dict = {
                "geometry": valid_geom,
                "geometry_confidence": "analyst_drawn_boundary",
                "resolution_method": "analyst_redraw",
                "resolved_location_name": claim_obj.site_name or "Analyst Drawn Boundary",
                "resolved_coordinates": list(coords),
                "estimated_area_hectares": area_ha,
                "source_reference": f"analyst:{analyst_id}:{state['audit_id']}:v{state.get('audit_version', 1)}",
                "diagnostics": diags,
            }
            return {
                "geometry_resolution": res_dict,
                "geometry_confidence": "analyst_drawn_boundary",
                "warnings": warnings,
                "updated_at": _utc_now(),
            }

        res = resolve_claim_geometry(
            claim_obj,
            explicit_geojson_path=state.get("explicit_geojson_path"),
            allow_network=bool(state.get("allow_network", True)),
        )
        return {
            "geometry_resolution": res.model_dump(),
            "geometry_confidence": res.geometry_confidence,
            "updated_at": _utc_now(),
        }

    def route_claim(state: AuditState) -> Literal["stage_satellite", "evaluate_verdict"]:
        if state.get("route_action") == "DOCUMENT_ONLY_CHECK":
            return "evaluate_verdict"
        if state.get("geometry_confidence") == "unresolved":
            return "evaluate_verdict"
        return "stage_satellite"

    def node_stage_satellite(state: AuditState) -> dict[str, Any]:
        bench_dir_name = state.get("benchmark_staging_dir")
        if bench_dir_name:
            clean_name = Path(bench_dir_name).name
            if clean_name not in APPROVED_BENCHMARK_DIRS or clean_name != str(bench_dir_name).strip("/\\"):
                raise AuditError("INVALID_GEOMETRY", f"Unapproved benchmark fixture: {bench_dir_name}", 400)
            target_dir = (bench_base / clean_name).resolve()
            if not target_dir.is_relative_to(bench_base) or not (target_dir / "manifest.json").exists():
                raise AuditError("STAC_STAGING_FAILED", f"Benchmark fixture missing: {clean_name}", 404)
            if not (target_dir / "t1_crop.tif").exists() or not (target_dir / "t2_crop.tif").exists():
                raise AuditError("STAC_STAGING_FAILED", f"Benchmark rasters missing: {clean_name}", 404)
            manifest = json.loads((target_dir / "manifest.json").read_text(encoding="utf-8"))
            return {
                "staging_dir": str(target_dir),
                "staging_manifest": manifest,
                "staging_mode": "benchmark_fixture",
                "updated_at": _utc_now(),
            }

        geom_res = state.get("geometry_resolution") or {}
        geom = geom_res.get("geometry")
        if not geom:
            raise AuditError("GEOMETRY_UNRESOLVED", "Cannot stage satellite imagery without geometry", 422)

        claim_obj = ExtractedClaim(**state["claim"])  # type: ignore[arg-type]
        baseline_year = claim_obj.plantation_year or 2023
        target_date = "2025-02-15"
        version = int(state.get("audit_version", 1))
        out_dir = (staging_base / f"{state['audit_id']}_v{version}").resolve()
        if not out_dir.is_relative_to(staging_base):
            raise AuditError("STAC_STAGING_FAILED", "Invalid staging path", 400)

        try:
            manifest = stage_anniversary_pair(
                aoi_geojson={"type": "Feature", "properties": {}, "geometry": geom},
                baseline_year=baseline_year,
                target_date_str=target_date,
                staging_dir=out_dir,
                overwrite=True,
            )
        except Exception as exc:
            raise AuditError("STAC_STAGING_FAILED", f"STAC staging failed: {exc}", 503) from exc

        return {
            "staging_dir": str(out_dir),
            "staging_manifest": manifest,
            "staging_mode": "live_stac",
            "updated_at": _utc_now(),
        }

    def node_run_sandbox(state: AuditState) -> dict[str, Any]:
        staging_dir = state.get("staging_dir")
        if not staging_dir:
            raise AuditError("SANDBOX_EXECUTION_FAILED", "Missing staging_dir", 500)

        claim_obj = ExtractedClaim(**state["claim"])  # type: ignore[arg-type]
        analysis_type: Literal["vegetation", "captive_solar"] = (
            "captive_solar" if claim_obj.claim_type == "captive_solar" else "vegetation"
        )
        sb_res = run_sandbox_analysis(
            analysis_id=f"{state['audit_id']}_v{state.get('audit_version', 1)}",
            staging_dir=staging_dir,
            analysis_type=analysis_type,
        )

        osm_overlap: Any = "UNKNOWN"
        if analysis_type == "captive_solar" and state.get("allow_network", True):
            geom = (state.get("geometry_resolution") or {}).get("geometry")
            if geom:
                osm_overlap = query_osm_solar_overlap(geom).osm_solar_overlap

        if sb_res.status == "SUCCESS":
            return {
                "sandbox_result": {
                    "status": sb_res.status,
                    "script_sha256": sb_res.script_sha256,
                    "exit_code": sb_res.exit_code,
                    "execution_duration_ms": sb_res.execution_duration_ms,
                    "retry_count": sb_res.retry_count,
                },
                "execution_provenance": {
                    "execution_mode": "docker_isolated",
                    "docker_isolated": True,
                    "script_sha256": sb_res.script_sha256,
                },
                "spectral_metrics": sb_res.metrics,
                "diagnostic_artifacts": [f for f in sb_res.output_files if f.endswith(".png")],
                "osm_solar_overlap": osm_overlap,
                "updated_at": _utc_now(),
            }

        if not state.get("allow_host_fallback", False):
            code = "DOCKER_UNAVAILABLE" if sb_res.status == "BLOCKED" else "SANDBOX_EXECUTION_FAILED"
            status_code = 503 if sb_res.status == "BLOCKED" else 500
            raise AuditError(code, f"Sandbox execution {sb_res.status}: {sb_res.stderr}", status_code)

        metrics, files, script_hash, dur_ms = execute_validated_script_host_audit(
            staging_dir=staging_dir,
            analysis_type=analysis_type,
        )
        return {
            "sandbox_result": {
                "status": "HOST_AUDIT_FALLBACK",
                "script_sha256": script_hash,
                "exit_code": 0,
                "execution_duration_ms": dur_ms,
                "retry_count": sb_res.retry_count,
            },
            "execution_provenance": {
                "execution_mode": "host_audit_fallback",
                "docker_isolated": False,
                "fallback_reason": "docker_daemon_unavailable",
                "script_sha256": script_hash,
            },
            "spectral_metrics": metrics,
            "diagnostic_artifacts": [f for f in files if f.endswith(".png")],
            "osm_solar_overlap": osm_overlap,
            "updated_at": _utc_now(),
        }

    def node_evaluate_verdict(state: AuditState) -> dict[str, Any]:
        claim_obj = ExtractedClaim(**state["claim"])  # type: ignore[arg-type]
        geom_res_dict = state.get("geometry_resolution") or {}
        geom_conf = geom_res_dict.get("geometry_confidence") or "unresolved"
        mapped_conf: Any = "exact_boundary" if geom_conf == "analyst_drawn_boundary" else geom_conf

        res_obj = GeometryResolution(
            geometry=geom_res_dict.get("geometry"),
            geometry_confidence=mapped_conf,
            resolution_method=geom_res_dict.get("resolution_method", "none")
            if geom_res_dict.get("resolution_method") in ("explicit_geojson", "osm_overpass", "nominatim_buffer", "none")
            else "explicit_geojson",
            resolved_location_name=geom_res_dict.get("resolved_location_name"),
            resolved_coordinates=tuple(geom_res_dict["resolved_coordinates"]) if geom_res_dict.get("resolved_coordinates") else None,
            estimated_area_hectares=geom_res_dict.get("estimated_area_hectares"),
            source_reference=geom_res_dict.get("source_reference"),
            diagnostics=geom_res_dict.get("diagnostics", []),
        )

        metrics = state.get("spectral_metrics") or {}
        skipped_geo = (state.get("route_action") == "DOCUMENT_ONLY_CHECK") or (geom_conf == "unresolved")
        doy_skew: int | None = None
        prov_manifest = (state.get("staging_manifest") or {}).get("provenance") or {}
        t1_acq = (prov_manifest.get("t1") or {}).get("acquisition_date")
        t2_acq = (prov_manifest.get("t2") or {}).get("acquisition_date")
        if t1_acq and t2_acq:
            try:
                d1 = date.fromisoformat(str(t1_acq))
                d2 = date.fromisoformat(str(t2_acq))
                raw_diff = abs(d2.timetuple().tm_yday - d1.timetuple().tm_yday)
                doy_skew = min(raw_diff, 365 - raw_diff)
            except ValueError:
                doy_skew = None

        v_inp = to_verdict_input(
            claim=claim_obj,
            resolution=res_obj,
            spectral_metrics=metrics,
            osm_solar_overlap=state.get("osm_solar_overlap", "UNKNOWN"),
            analysis_date=date.today(),
            ground_truth_verified=True,
        )
        from dataclasses import replace

        if doy_skew is not None:
            v_inp = replace(v_inp, inter_annual_doy_skew_days=doy_skew)
        if skipped_geo:
            v_inp = replace(v_inp, temporal_pair_complete=False)

        v_res = evaluate_verdict(v_inp)
        prelim_dict = {
            "claim_id": v_res.claim_id,
            "verdict": v_res.verdict,
            "confidence": v_res.confidence,
            "rules_triggered": v_res.rules_triggered,
            "reasons": v_res.reasons,
            "site_area_ratio": v_res.site_area_ratio,
        }

        now = _utc_now()
        record = {
            "audit_id": state["audit_id"],
            "audit_version": int(state.get("audit_version", 1)),
            "thread_id": state["thread_id"],
            "document_id": state.get("document_id"),
            "source_filename": state.get("source_filename"),
            "company_name": state.get("company_name"),
            "claim_id": claim_obj.claim_id,
            "claim_type": claim_obj.claim_type,
            "claim": claim_obj.model_dump(),
            "geometry_confidence": geom_conf,
            "resolution_method": geom_res_dict.get("resolution_method"),
            "geometry_provenance": geom_res_dict,
            "staging_dir": state.get("staging_dir"),
            "staging_manifest": state.get("staging_manifest") or {},
            "spectral_metrics": metrics,
            "execution_provenance": state.get("execution_provenance") or {"execution_mode": "skipped", "docker_isolated": False},
            "artifact_files": state.get("diagnostic_artifacts") or [],
            "preliminary_verdict": prelim_dict,
            "final_verdict": None,
            "hitl_status": "PENDING_APPROVAL",
            "analyst_decision": None,
            "analyst_notes": None,
            "created_at": state.get("started_at", now),
            "updated_at": now,
        }
        d_hash, sig_mode = compute_dossier_hash(record)
        record["dossier_hash"] = d_hash
        record["signature_mode"] = sig_mode
        ledger.save_audit_run(record)
        ledger.save_geometry_revision(
            audit_id=state["audit_id"],
            audit_version=int(state.get("audit_version", 1)),
            geometry_confidence=geom_conf,
            resolution_method=str(geom_res_dict.get("resolution_method") or "none"),
            geometry=geom_res_dict.get("geometry"),
            notes=state.get("analyst_notes"),
        )

        return {
            "preliminary_verdict": prelim_dict,
            "hitl_status": "PENDING_APPROVAL",
            "updated_at": now,
        }

    def node_hitl_gate(state: AuditState) -> dict[str, Any]:
        decision_payload = interrupt(
            {
                "audit_id": state["audit_id"],
                "claim_id": state["claim_id"],
                "preliminary_verdict": state["preliminary_verdict"],
                "hitl_status": "PENDING_APPROVAL",
            }
        )
        decision = str((decision_payload or {}).get("decision", "")).upper()
        notes = str((decision_payload or {}).get("analyst_notes", "")).strip()
        if decision not in ("APPROVED", "REJECTED"):
            raise AuditError("INVALID_ANALYST_DECISION", f"Invalid decision: {decision}", 400)

        prelim = state.get("preliminary_verdict") or {}
        final_verdict = str(prelim.get("verdict")) if decision == "APPROVED" else "REJECTED_BY_ANALYST"
        existing = ledger.get_audit_run(state["audit_id"]) or {}
        existing.update(
            {
                "hitl_status": decision,
                "final_verdict": final_verdict,
                "analyst_decision": decision,
                "analyst_notes": notes,
                "updated_at": _utc_now(),
            }
        )
        d_hash, sig_mode = compute_dossier_hash(existing)
        ledger.update_hitl_decision(
            audit_id=state["audit_id"],
            hitl_status=decision,
            final_verdict=final_verdict,
            analyst_decision=decision,
            analyst_notes=notes,
            dossier_hash=d_hash,
            signature_mode=sig_mode,
        )
        return {
            "hitl_status": decision,
            "final_verdict": final_verdict,
            "analyst_decision": decision,
            "analyst_notes": notes,
            "updated_at": _utc_now(),
        }

    builder = StateGraph(AuditState)
    builder.add_node("extract_claims", node_extract_claims)
    builder.add_node("resolve_geometry", node_resolve_geometry)
    builder.add_node("stage_satellite", node_stage_satellite)
    builder.add_node("run_sandbox", node_run_sandbox)
    builder.add_node("evaluate_verdict", node_evaluate_verdict)
    builder.add_node("hitl_gate", node_hitl_gate)

    builder.add_edge(START, "extract_claims")
    builder.add_edge("extract_claims", "resolve_geometry")
    builder.add_conditional_edges(
        "resolve_geometry",
        route_claim,
        {
            "stage_satellite": "stage_satellite",
            "evaluate_verdict": "evaluate_verdict",
        },
    )
    builder.add_edge("stage_satellite", "run_sandbox")
    builder.add_edge("run_sandbox", "evaluate_verdict")
    builder.add_edge("evaluate_verdict", "hitl_gate")
    builder.add_edge("hitl_gate", END)

    return builder.compile(checkpointer=checkpointer)


def start_audit_workflow(graph: Any, initial_state: AuditState) -> dict[str, Any]:
    config = {"configurable": {"thread_id": initial_state["thread_id"]}, "recursion_limit": 15}
    return graph.invoke(initial_state, config=config)


def resume_audit_decision(
    graph: Any,
    ledger: AuditLedger,
    audit_id: str,
    decision: Literal["APPROVED", "REJECTED"],
    analyst_notes: str = "",
) -> dict[str, Any]:
    existing = ledger.get_audit_run(audit_id)
    if not existing:
        raise AuditError("AUDIT_NOT_FOUND", f"Audit {audit_id} not found", 404)
    if existing["hitl_status"] != "PENDING_APPROVAL":
        raise AuditError(
            "HITL_NOT_PENDING",
            f"Audit {audit_id} is in {existing['hitl_status']} state, not PENDING_APPROVAL",
            409,
        )
    if decision not in ("APPROVED", "REJECTED"):
        raise AuditError("INVALID_ANALYST_DECISION", f"Unsupported decision: {decision}", 400)

    config = {"configurable": {"thread_id": existing["thread_id"]}, "recursion_limit": 15}
    snap = graph.get_state(config)
    if not snap or not getattr(snap, "next", ()):
        raise AuditError("CHECKPOINT_UNAVAILABLE", f"No pending checkpoint interrupt for {audit_id}", 409)

    graph.invoke(Command(resume={"decision": decision, "analyst_notes": analyst_notes}), config=config)
    updated = ledger.get_audit_run(audit_id)
    if not updated:
        raise AuditError("DATABASE_UNAVAILABLE", f"Failed to reload audit {audit_id} after resume", 500)
    return updated


def new_audit_id() -> str:
    return f"audit_{uuid.uuid4().hex[:12]}"
