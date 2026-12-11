import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api import create_app
from app.orchestrator import (
    AuditError,
    build_audit_graph,
    compute_dossier_hash,
    create_sqlite_checkpointer,
    validate_epsg4326_polygon,
)
from app.sandbox_runner import SandboxResult
from app.verdict_engine import AuditLedger


def _make_sample_pdf(path: Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), text, fontsize=11)
    doc.save(path)
    doc.close()


VALID_POLY = {
    "type": "Polygon",
    "coordinates": [
        [
            [71.905, 27.530],
            [71.935, 27.530],
            [71.935, 27.555],
            [71.905, 27.555],
            [71.905, 27.530],
        ]
    ],
}

VALID_MULTIPOLY = {
    "type": "MultiPolygon",
    "coordinates": [VALID_POLY["coordinates"]],
}


class TestOrchestratorGraphAndRouting(unittest.TestCase):
    def test_01_to_06_dag_structure_and_routing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ledger = AuditLedger(Path(td) / "ledger.db")
            saver, conn = create_sqlite_checkpointer(Path(td) / "ckpt.db")
            try:
                graph = build_audit_graph(saver, ledger, staging_root=Path(td), benchmark_root=Path(td))
                g = graph.get_graph()
                node_ids = set(g.nodes.keys())
                for expected in (
                    "extract_claims",
                    "resolve_geometry",
                    "stage_satellite",
                    "run_sandbox",
                    "evaluate_verdict",
                    "hitl_gate",
                ):
                    self.assertIn(expected, node_ids)

                edges = [(e.source, e.target) for e in g.edges]
                self.assertNotIn(("hitl_gate", "extract_claims"), edges)
                self.assertNotIn(("hitl_gate", "resolve_geometry"), edges)
                self.assertNotIn(("evaluate_verdict", "stage_satellite"), edges)
            finally:
                conn.close()


class TestPolygonValidation(unittest.TestCase):
    def test_31_to_36_polygon_and_multipolygon_validation(self) -> None:
        geom, area, coords = validate_epsg4326_polygon(VALID_POLY)
        self.assertGreater(area, 0)
        self.assertEqual(len(coords), 2)

        mp, mp_area, _ = validate_epsg4326_polygon(VALID_MULTIPOLY)
        self.assertGreater(mp_area, 0)

        with self.assertRaises(AuditError):
            validate_epsg4326_polygon({"type": "Point", "coordinates": [71.9, 27.5]})
        with self.assertRaises(AuditError):
            validate_epsg4326_polygon({"type": "Polygon", "coordinates": [[[200.0, 27.5], [71.9, 27.5], [71.9, 27.6], [200.0, 27.5]]]})
        with self.assertRaises(AuditError):
            validate_epsg4326_polygon(
                {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]],
                }
            )


class TestAPIEndpointsAndHITLLifecycle(unittest.TestCase):
    def _setup_app(self, td: str):
        base = Path(td)
        app = create_app(
            ledger_db_path=base / "ledger.db",
            checkpoint_db_path=base / "ckpt.db",
            staging_root=base / "staging",
            uploads_dir=base / "uploads",
            brsr_dir=base / "brsr",
        )
        return app

    def test_44_45_health_without_docker(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = self._setup_app(td)
            with patch("app.api.subprocess.run", side_effect=FileNotFoundError("no docker")):
                with TestClient(app) as client:
                    r = client.get("/health")
                    self.assertEqual(r.status_code, 200)
                    body = r.json()
                    self.assertEqual(body["status"], "ok")
                    self.assertTrue(body["ledger"]["available"])
                    self.assertTrue(body["checkpoint_store"]["available"])
                    self.assertFalse(body["docker"]["available"])
                    self.assertNotIn("AIza", r.text)

                    r_cors = client.get("/health", headers={"Origin": "http://localhost:5173"})
                    self.assertEqual(r_cors.status_code, 200)
                    self.assertEqual(r_cors.headers.get("access-control-allow-origin"), "http://localhost:5173")

                    r_bad_cors = client.get("/health", headers={"Origin": "http://evil.example.com"})
                    self.assertIsNone(r_bad_cors.headers.get("access-control-allow-origin"))

    def test_46_to_50_upload_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = self._setup_app(td)
            pdf_path = Path(td) / "sample.pdf"
            _make_sample_pdf(
                pdf_path,
                "Company commissioned 25 MW captive solar at Bhadla Solar Park in Rajasthan in 2022. " + " " * 80,
            )
            with TestClient(app) as client:
                with open(pdf_path, "rb") as f:
                    r = client.post(
                        "/audit/upload-brsr",
                        data={"company_name": "DemoSolar", "use_gemini": "false"},
                        files={"file": ("sample.pdf", f, "application/pdf")},
                    )
                self.assertEqual(r.status_code, 200)
                data = r.json()
                self.assertEqual(data["claim_count"], 1)
                self.assertEqual(data["claims"][0]["claim_type"], "captive_solar")

                r_bad = client.post(
                    "/audit/upload-brsr",
                    data={"company_name": "DemoSolar"},
                    files={"file": ("bad.pdf", b"NOT_A_PDF", "application/pdf")},
                )
                self.assertEqual(r_bad.status_code, 422)

                r_trav = client.post(
                    "/audit/upload-brsr",
                    data={"company_name": "DemoSolar", "relative_path": "../secret.pdf"},
                )
                self.assertEqual(r_trav.status_code, 400)

    def test_document_only_and_unresolved_bypass_staging_and_restart_resume(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = self._setup_app(td)
            pdf_path = Path(td) / "doc_only.pdf"
            _make_sample_pdf(
                pdf_path,
                "Achieved 12,500 tCO2e emission reduction across operations in 2023. " + " " * 80,
            )
            with TestClient(app) as client:
                with open(pdf_path, "rb") as f:
                    up = client.post(
                        "/audit/upload-brsr",
                        data={"company_name": "DemoCo", "use_gemini": "false"},
                        files={"file": ("doc_only.pdf", f, "application/pdf")},
                    ).json()
                doc_id = up["document_id"]
                claim_id = up["claims"][0]["claim_id"]

                with patch("app.orchestrator.stage_anniversary_pair") as m_stage:
                    st = client.post(
                        "/audit/start",
                        json={"document_id": doc_id, "claim_id": claim_id, "allow_network": False},
                    )
                    self.assertEqual(st.status_code, 200)
                    m_stage.assert_not_called()
                    dossier = st.json()
                    self.assertEqual(dossier["hitl_status"], "PENDING_APPROVAL")
                    self.assertEqual(dossier["preliminary_verdict"]["verdict"], "INSUFFICIENT_EVIDENCE")
                    audit_id = dossier["audit_id"]

            # Simulate full server restart with new app instance pointing to same SQLite files
            app2 = self._setup_app(td)
            with TestClient(app2) as client2:
                got = client2.get(f"/audit/{audit_id}")
                self.assertEqual(got.status_code, 200)
                self.assertEqual(got.json()["hitl_status"], "PENDING_APPROVAL")

                dec = client2.post(
                    f"/audit/{audit_id}/decision",
                    json={"decision": "APPROVED", "analyst_notes": "Verified document-only check."},
                )
                self.assertEqual(dec.status_code, 200)
                self.assertEqual(dec.json()["hitl_status"], "APPROVED")
                self.assertEqual(dec.json()["analyst_notes"], "Verified document-only check.")

                # Duplicate decision rejected
                dup = client2.post(
                    f"/audit/{audit_id}/decision",
                    json={"decision": "REJECTED", "analyst_notes": "Too late"},
                )
                self.assertEqual(dup.status_code, 409)

    def test_geospatial_rerun_polygon_and_artifact_serving(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = self._setup_app(td)
            pdf_path = Path(td) / "solar.pdf"
            _make_sample_pdf(
                pdf_path,
                "Commissioned 25 MW captive solar at Bhadla Solar Park in Rajasthan in 2022. " + " " * 80,
            )

            def _fake_stage(aoi_geojson, baseline_year, target_date_str, staging_dir, **kwargs):
                out_dir = Path(staging_dir)
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "t1_crop.tif").write_bytes(b"TIF1")
                (out_dir / "t2_crop.tif").write_bytes(b"TIF2")
                manifest = {"status": "STAGED", "provenance": {"t1": {"stac_item_ids": ["S1"]}, "t2": {"stac_item_ids": ["S2"]}}}
                (out_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                return manifest

            def _fake_sandbox(analysis_id, staging_dir, analysis_type="combined", **kwargs):
                out_dir = Path(staging_dir) / "outputs"
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "t1_true_color.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
                return SandboxResult(
                    status="SUCCESS",
                    analysis_id=analysis_id,
                    script_sha256="a" * 64,
                    stdout="ANALYSIS_OK",
                    stderr="",
                    exit_code=0,
                    execution_duration_ms=50,
                    output_files=["metrics.json", "t1_true_color.png"],
                    metrics={
                        "t1_mean_ndvi": 0.12,
                        "t2_mean_ndvi": 0.15,
                        "delta_ndvi": 0.03,
                        "t1_vegetation_area_ha": 5.0,
                        "t2_vegetation_area_ha": 6.0,
                        "vegetation_gain_ha": 1.0,
                        "vegetation_loss_ha": 0.0,
                        "t2_solar_candidate_area_ha": 35.0,
                        "clear_pixel_coverage_pct": 99.0,
                    },
                    retry_count=0,
                )

            with (
                patch("app.orchestrator.stage_anniversary_pair", side_effect=_fake_stage) as m_stage,
                patch("app.orchestrator.run_sandbox_analysis", side_effect=_fake_sandbox),
                patch("app.orchestrator.query_osm_solar_overlap", return_value=MagicMock(osm_solar_overlap=True)),
            ):
                with TestClient(app) as client:
                    with open(pdf_path, "rb") as f:
                        up = client.post(
                            "/audit/upload-brsr",
                            data={"company_name": "SolarCo", "use_gemini": "false"},
                            files={"file": ("solar.pdf", f, "application/pdf")},
                        ).json()
                    st = client.post(
                        "/audit/start",
                        json={
                            "document_id": up["document_id"],
                            "claim_id": up["claims"][0]["claim_id"],
                            "allow_network": False,
                        },
                    )
                    self.assertEqual(st.status_code, 200)
                    audit_id = st.json()["audit_id"]
                    self.assertEqual(st.json()["hitl_status"], "PENDING_APPROVAL")
                    self.assertEqual(m_stage.call_count, 0)

                    rerun = client.post(
                        f"/audit/{audit_id}/rerun-polygon",
                        json={"geometry": VALID_POLY, "notes": "Exact site boundary drawn"},
                    )
                    self.assertEqual(rerun.status_code, 200)
                    r_json = rerun.json()
                    self.assertEqual(r_json["audit_version"], 2)
                    self.assertEqual(r_json["geometry_confidence"], "analyst_drawn_boundary")
                    self.assertEqual(len(r_json["geometry_revisions"]), 2)
                    self.assertEqual(m_stage.call_count, 1)

                    art = client.get(f"/audit/{audit_id}/artifacts/t1_true_color.png")
                    self.assertEqual(art.status_code, 200)
                    self.assertEqual(art.headers["content-type"], "image/png")

                    trav = client.get(f"/audit/{audit_id}/artifacts/../../.env")
                    self.assertIn(trav.status_code, (400, 404))

                    rej = client.post(
                        f"/audit/{audit_id}/decision",
                        json={"decision": "REJECTED", "analyst_notes": "Rejected after review"},
                    )
                    self.assertEqual(rej.status_code, 200)
                    self.assertEqual(rej.json()["hitl_status"], "REJECTED")

    def test_69_dossier_hash_stability(self) -> None:
        d = {"audit_id": "a1", "verdict": "VERIFIED"}
        h1, m1 = compute_dossier_hash(d)
        h2, m2 = compute_dossier_hash(d)
        self.assertEqual(h1, h2)
        self.assertEqual(m1, m2)
