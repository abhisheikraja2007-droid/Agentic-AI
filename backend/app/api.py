from __future__ import annotations

from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Literal, Optional
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.doc_resolver import extract_claims_from_pdf
from app.orchestrator import (
    AuditError,
    AuditState,
    build_audit_graph,
    create_sqlite_checkpointer,
    new_audit_id,
    resume_audit_decision,
    start_audit_workflow,
    validate_epsg4326_polygon,
)
from app.verdict_engine import AuditLedger

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[2]
MAX_UPLOAD_BYTES = 60 * 1024 * 1024
ALLOWED_ARTIFACT_EXTS: frozenset[str] = frozenset({".png", ".json"})
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class StartAuditRequest(BaseModel):
    document_id: str
    claim_id: str
    explicit_geojson: Optional[dict[str, Any]] = None
    explicit_geojson_path: Optional[str] = None
    benchmark_staging_dir: Optional[str] = None
    allow_host_fallback: bool = False
    allow_network: bool = True


class RerunPolygonRequest(BaseModel):
    geometry: dict[str, Any]
    notes: str = Field(default="Analyst supplied exact site boundary.", max_length=2000)
    analyst_id: str = Field(default="local_analyst", max_length=120)


class DecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    analyst_notes: str = Field(default="", max_length=4000)
    analyst_id: str = Field(default="local_analyst", max_length=120)


def create_app(
    ledger_db_path: str | Path | None = None,
    checkpoint_db_path: str | Path | None = None,
    staging_root: str | Path | None = None,
    uploads_dir: str | Path | None = None,
    brsr_dir: str | Path | None = None,
) -> FastAPI:
    env_ledger = os.getenv("AUDIT_LEDGER_DB_PATH", "").strip()
    env_ckpt = os.getenv("LANGGRAPH_CHECKPOINT_DB_PATH", "").strip()
    ledger_path = Path(ledger_db_path) if ledger_db_path else (Path(env_ledger) if env_ledger else (ROOT_DIR / "data" / "audit_ledger.db"))
    ckpt_path = Path(checkpoint_db_path) if checkpoint_db_path else (Path(env_ckpt) if env_ckpt else (ROOT_DIR / "data" / "langgraph_checkpoints.db"))
    stage_path = Path(staging_root) if staging_root else (ROOT_DIR / "data" / "staging")
    upload_path = Path(uploads_dir) if uploads_dir else (ROOT_DIR / "data" / "uploads")
    brsr_path = Path(brsr_dir) if brsr_dir else (ROOT_DIR / "data" / "brsr_pdfs")

    @asynccontextmanager
    async def lifespan(app_inst: FastAPI):
        upload_path.mkdir(parents=True, exist_ok=True)
        stage_path.mkdir(parents=True, exist_ok=True)
        ledger = AuditLedger(ledger_path)
        saver, ckpt_conn = create_sqlite_checkpointer(ckpt_path)
        graph = build_audit_graph(
            checkpointer=saver,
            ledger=ledger,
            staging_root=stage_path,
            benchmark_root=stage_path,
        )
        app_inst.state.ledger = ledger
        app_inst.state.checkpointer = saver
        app_inst.state.ckpt_conn = ckpt_conn
        app_inst.state.graph = graph
        app_inst.state.staging_root = stage_path.resolve()
        app_inst.state.uploads_dir = upload_path.resolve()
        app_inst.state.brsr_dir = brsr_path.resolve()
        try:
            yield
        finally:
            ckpt_conn.close()

    app_inst = FastAPI(title="ESG Geo Auditor API", version="0.4.0", lifespan=lifespan)
    raw_origins = os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173")
    allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip() and o.strip() != "*"]
    app_inst.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    def _format_dossier(record: dict[str, Any]) -> dict[str, Any]:
        aid = record["audit_id"]
        artifacts = [
            {"filename": fn, "url": f"/audit/{aid}/artifacts/{fn}"}
            for fn in (record.get("artifact_files") or [])
        ]
        revisions = app_inst.state.ledger.get_geometry_revisions(aid)
        return {
            "audit_id": aid,
            "audit_version": record["audit_version"],
            "document_id": record.get("document_id"),
            "source_filename": record.get("source_filename"),
            "company_name": record.get("company_name"),
            "claim_id": record["claim_id"],
            "claim_type": record["claim_type"],
            "claim": record.get("claim"),
            "geometry_confidence": record.get("geometry_confidence"),
            "resolution_method": record.get("resolution_method"),
            "geometry_provenance": record.get("geometry_provenance"),
            "geometry_revisions": revisions,
            "staging_provenance": record.get("staging_manifest"),
            "spectral_metrics": record.get("spectral_metrics"),
            "execution_provenance": record.get("execution_provenance"),
            "artifacts": artifacts,
            "preliminary_verdict": record.get("preliminary_verdict"),
            "final_verdict": record.get("final_verdict"),
            "hitl_status": record["hitl_status"],
            "analyst_decision": record.get("analyst_decision"),
            "analyst_notes": record.get("analyst_notes"),
            "dossier_hash": record.get("dossier_hash"),
            "signature_mode": record.get("signature_mode"),
            "created_at": record["created_at"],
            "updated_at": record["updated_at"],
        }

    @app_inst.get("/health")
    def health() -> dict[str, Any]:
        ledger_ok = False
        try:
            app_inst.state.ledger.init_schema()
            ledger_ok = True
        except Exception:
            ledger_ok = False

        ckpt_ok = False
        try:
            app_inst.state.ckpt_conn.execute("SELECT 1").fetchone()
            ckpt_ok = True
        except Exception:
            ckpt_ok = False

        docker_ok = False
        try:
            res = subprocess.run(["docker", "info"], capture_output=True, timeout=3, shell=False)
            docker_ok = res.returncode == 0
        except Exception:
            docker_ok = False

        return {
            "status": "ok",
            "service": "esg-geo-auditor",
            "ledger": {"available": ledger_ok},
            "checkpoint_store": {"available": ckpt_ok},
            "docker": {"available": docker_ok},
            "gemini": {"configured": bool(os.getenv("GEMINI_API_KEY", "").strip())},
        }

    @app_inst.post("/audit/upload-brsr")
    async def upload_brsr(
        company_name: str = Form(...),
        file: Optional[UploadFile] = File(default=None),
        relative_path: Optional[str] = Form(default=None),
        use_gemini: bool = Form(default=True),
    ) -> dict[str, Any]:
        if file is None and not relative_path:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PDF", "message": "Provide file or relative_path"})

        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        if file is not None:
            raw = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail={"code": "INVALID_PDF", "message": "PDF exceeds size limit"})
            if not raw.startswith(b"%PDF-"):
                raise HTTPException(status_code=422, detail={"code": "INVALID_PDF", "message": "Invalid PDF signature"})
            orig_name = Path(file.filename or "upload.pdf").name
            safe_name = f"{doc_id}_{re.sub(r'[^A-Za-z0-9_.-]', '_', orig_name)}"
            if not safe_name.lower().endswith(".pdf"):
                safe_name += ".pdf"
            target_pdf = (app_inst.state.uploads_dir / safe_name).resolve()
            if not target_pdf.is_relative_to(app_inst.state.uploads_dir):
                raise HTTPException(status_code=400, detail={"code": "INVALID_PDF", "message": "Invalid upload path"})
            target_pdf.write_bytes(raw)
        else:
            rel = str(relative_path).strip()
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise HTTPException(status_code=400, detail={"code": "INVALID_PDF", "message": "Path traversal rejected"})
            target_pdf = (app_inst.state.brsr_dir / rel).resolve()
            if not target_pdf.is_relative_to(app_inst.state.brsr_dir) or not target_pdf.exists():
                raise HTTPException(status_code=404, detail={"code": "DOCUMENT_NOT_FOUND", "message": "Approved BRSR PDF not found"})

        try:
            ext = extract_claims_from_pdf(target_pdf, company_name=company_name, use_gemini=use_gemini, ocr_enabled=True)
        except Exception as exc:
            logger.exception("BRSR extraction failed for %s", doc_id)
            raise HTTPException(status_code=422, detail={"code": "INVALID_PDF", "message": str(exc)}) from exc

        claims_dicts = [c.model_dump() for c in ext.accepted_claims]
        diagnostics = {
            "pages_total": ext.total_page_count,
            "pages_scanned": ext.pages_scanned,
            "pages_pre_filtered": ext.pages_pre_filtered,
            "ocr_pages": ext.ocr_page_count,
            "native_text_pages": ext.native_text_page_count,
            "rejected_claims": ext.rejected_claim_count,
            "processing_duration_ms": ext.processing_duration_ms,
        }
        app_inst.state.ledger.save_document(
            document_id=doc_id,
            company_name=company_name,
            source_filename=ext.source_pdf_filename,
            pdf_path=str(target_pdf),
            extraction_mode=ext.extraction_mode,
            diagnostics=diagnostics,
            claims=claims_dicts,
        )
        return {
            "document_id": doc_id,
            "company_name": company_name,
            "source_filename": ext.source_pdf_filename,
            "extraction_mode": ext.extraction_mode,
            "claim_count": len(claims_dicts),
            "claims": claims_dicts,
            "diagnostics": diagnostics,
        }

    @app_inst.post("/audit/start")
    def start_audit(req: StartAuditRequest) -> dict[str, Any]:
        doc = app_inst.state.ledger.get_document(req.document_id)
        if not doc:
            raise HTTPException(status_code=404, detail={"code": "DOCUMENT_NOT_FOUND", "message": "Document not found"})
        matches = [c for c in doc["claims"] if c["claim_id"] == req.claim_id]
        if not matches:
            raise HTTPException(status_code=404, detail={"code": "CLAIM_NOT_FOUND", "message": "Claim not found"})

        audit_id = new_audit_id()
        explicit_path = req.explicit_geojson_path
        if explicit_path and not Path(explicit_path).is_absolute() and not Path(explicit_path).exists():
            candidate_root = (ROOT_DIR / explicit_path).resolve()
            if candidate_root.exists():
                explicit_path = str(candidate_root)
        if req.explicit_geojson is not None:
            validate_epsg4326_polygon(req.explicit_geojson)
            gj_path = (app_inst.state.uploads_dir / f"{audit_id}_explicit.geojson").resolve()
            gj_path.write_text(
                json.dumps({"type": "Feature", "properties": {}, "geometry": req.explicit_geojson}),
                encoding="utf-8",
            )
            explicit_path = str(gj_path)

        now = doc["created_at"]
        initial_state: AuditState = {
            "audit_id": audit_id,
            "audit_version": 1,
            "thread_id": audit_id,
            "document_id": req.document_id,
            "source_filename": doc["source_filename"],
            "pdf_path": doc["pdf_path"],
            "company_name": doc["company_name"],
            "claim": matches[0],
            "claim_id": req.claim_id,
            "explicit_geojson_path": explicit_path,
            "benchmark_staging_dir": req.benchmark_staging_dir,
            "allow_host_fallback": req.allow_host_fallback,
            "allow_network": req.allow_network,
            "errors": [],
            "warnings": [],
            "started_at": now,
            "updated_at": now,
        }

        try:
            start_audit_workflow(app_inst.state.graph, initial_state)
        except AuditError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
        except Exception as exc:
            logger.exception("Audit start failed for %s", audit_id)
            raise HTTPException(status_code=500, detail={"code": "INTERNAL_ERROR", "message": "Audit execution failed"}) from exc

        record = app_inst.state.ledger.get_audit_run(audit_id)
        if not record:
            raise HTTPException(status_code=500, detail={"code": "DATABASE_UNAVAILABLE", "message": "Audit record missing"})
        return _format_dossier(record)

    @app_inst.get("/audit/{audit_id}")
    def get_audit(audit_id: str) -> dict[str, Any]:
        record = app_inst.state.ledger.get_audit_run(audit_id)
        if not record:
            raise HTTPException(status_code=404, detail={"code": "AUDIT_NOT_FOUND", "message": "Audit not found"})
        return _format_dossier(record)

    @app_inst.get("/audit/{audit_id}/artifacts/{filename}")
    def get_artifact(audit_id: str, filename: str) -> FileResponse:
        if not SAFE_FILENAME_RE.match(filename) or ".." in filename:
            raise HTTPException(status_code=400, detail={"code": "ARTIFACT_NOT_FOUND", "message": "Invalid artifact filename"})
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_ARTIFACT_EXTS:
            raise HTTPException(status_code=400, detail={"code": "ARTIFACT_NOT_FOUND", "message": "Unsupported artifact type"})

        record = app_inst.state.ledger.get_audit_run(audit_id)
        if not record:
            raise HTTPException(status_code=404, detail={"code": "AUDIT_NOT_FOUND", "message": "Audit not found"})
        if filename not in (record.get("artifact_files") or []):
            raise HTTPException(status_code=404, detail={"code": "ARTIFACT_NOT_FOUND", "message": "Artifact not registered for audit"})

        staging_dir = record.get("staging_dir")
        if not staging_dir:
            raise HTTPException(status_code=404, detail={"code": "ARTIFACT_NOT_FOUND", "message": "No staging directory"})
        outputs_dir = (Path(staging_dir) / "outputs").resolve()
        target = (outputs_dir / filename).resolve()
        if not target.is_relative_to(outputs_dir) or not target.exists():
            raise HTTPException(status_code=404, detail={"code": "ARTIFACT_NOT_FOUND", "message": "Artifact file missing"})

        media = "image/png" if ext == ".png" else "application/json"
        return FileResponse(path=target, media_type=media, filename=filename)

    @app_inst.post("/audit/{audit_id}/rerun-polygon")
    def rerun_polygon(audit_id: str, req: RerunPolygonRequest) -> dict[str, Any]:
        record = app_inst.state.ledger.get_audit_run(audit_id)
        if not record:
            raise HTTPException(status_code=404, detail={"code": "AUDIT_NOT_FOUND", "message": "Audit not found"})
        if record["hitl_status"] != "PENDING_APPROVAL":
            raise HTTPException(status_code=409, detail={"code": "HITL_NOT_PENDING", "message": "Audit is not pending review"})

        try:
            valid_geom, _, _ = validate_epsg4326_polygon(req.geometry)
        except AuditError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc

        st_dir = record.get("staging_dir")
        bench_name = Path(st_dir).name if st_dir and Path(st_dir).name in {"bench_bhadla", "bench_odisha", "bench_mgrs_seam"} else None
        new_version = int(record["audit_version"]) + 1
        new_thread = f"{audit_id}_v{new_version}"
        rerun_state: AuditState = {
            "audit_id": audit_id,
            "audit_version": new_version,
            "thread_id": new_thread,
            "document_id": record.get("document_id"),
            "source_filename": record.get("source_filename"),
            "company_name": record.get("company_name"),
            "claim": record["claim"],
            "claim_id": record["claim_id"],
            "analyst_geometry": valid_geom,
            "analyst_id": req.analyst_id,
            "analyst_notes": f"[{req.analyst_id}] {req.notes}".strip(),
            "benchmark_staging_dir": bench_name,
            "allow_host_fallback": bool(record.get("execution_provenance", {}).get("execution_mode") == "host_audit_fallback"),
            "allow_network": True,
            "errors": [],
            "warnings": [],
            "started_at": record["created_at"],
            "updated_at": record["updated_at"],
        }

        try:
            start_audit_workflow(app_inst.state.graph, rerun_state)
        except AuditError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc

        updated = app_inst.state.ledger.get_audit_run(audit_id)
        if not updated:
            raise HTTPException(status_code=500, detail={"code": "DATABASE_UNAVAILABLE", "message": "Audit record missing"})
        return _format_dossier(updated)

    @app_inst.post("/audit/{audit_id}/decision")
    def submit_decision(audit_id: str, req: DecisionRequest) -> dict[str, Any]:
        try:
            updated = resume_audit_decision(
                graph=app_inst.state.graph,
                ledger=app_inst.state.ledger,
                audit_id=audit_id,
                decision=req.decision,
                analyst_notes=req.analyst_notes,
            )
            return _format_dossier(updated)
        except AuditError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc

    return app_inst


app = create_app()


def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "esg-geo-auditor",
        "gemini": {"configured": bool(os.getenv("GEMINI_API_KEY", "").strip())},
    }
