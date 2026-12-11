import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
sys.path.insert(0, str(BACKEND_DIR))


def _wait_ready(url: str, timeout_sec: float = 20.0) -> httpx.Response:
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code < 500:
                return r
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Service at {url} not ready within {timeout_sec}s: {last_err}")


class TestPhase6FullStackE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        tmp = Path(cls._tmpdir.name)
        cls.ledger_db = tmp / "e2e_ledger.db"
        cls.ckpt_db = tmp / "e2e_ckpt.db"

        env = os.environ.copy()
        env["AUDIT_LEDGER_DB_PATH"] = str(cls.ledger_db)
        env["LANGGRAPH_CHECKPOINT_DB_PATH"] = str(cls.ckpt_db)

        cls.api_port = 18000
        cls.fe_port = 15173
        cls.api_base = f"http://127.0.0.1:{cls.api_port}"
        cls.fe_base = f"http://127.0.0.1:{cls.fe_port}"

        cls.backend_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.api:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(cls.api_port),
            ],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        cls.frontend_proc = subprocess.Popen(
            [npm_cmd, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(cls.fe_port)],
            cwd=str(FRONTEND_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        _wait_ready(f"{cls.api_base}/health", timeout_sec=25.0)
        _wait_ready(cls.fe_base, timeout_sec=25.0)

        with httpx.Client(base_url=cls.api_base, timeout=120.0) as client:
            up = client.post(
                "/audit/upload-brsr",
                data={
                    "company_name": "Tata Power",
                    "relative_path": "Tata_Power_Integrated_Annual_Report_2024_25.pdf",
                    "use_gemini": "false",
                },
            )
            assert up.status_code == 200, up.text
            cls.upload_data = up.json()

    @classmethod
    def tearDownClass(cls) -> None:
        for proc in (getattr(cls, "backend_proc", None), getattr(cls, "frontend_proc", None)):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        if hasattr(cls, "_tmpdir"):
            cls._tmpdir.cleanup()

    def test_00_live_frontend_and_cors_health(self) -> None:
        fe_res = httpx.get(self.fe_base, timeout=5.0)
        self.assertEqual(fe_res.status_code, 200)
        h_res = httpx.get(f"{self.api_base}/health", headers={"Origin": "http://localhost:5173"}, timeout=5.0)
        self.assertEqual(h_res.status_code, 200)
        self.assertEqual(h_res.headers.get("access-control-allow-origin"), "http://localhost:5173")
        self.assertTrue(h_res.json()["ledger"]["available"])
        self.assertTrue(h_res.json()["checkpoint_store"]["available"])

    def test_01_journey_1_bhadla_solar_e2e(self) -> None:
        solar_claim = next(c for c in self.upload_data["claims"] if c["claim_type"] == "captive_solar")
        with httpx.Client(base_url=self.api_base, timeout=120.0) as client:
            st = client.post(
                "/audit/start",
                json={
                    "document_id": self.upload_data["document_id"],
                    "claim_id": solar_claim["claim_id"],
                    "explicit_geojson_path": str(ROOT_DIR / "data/benchmark_geojson/bhadla_solar.geojson"),
                    "benchmark_staging_dir": "bench_bhadla",
                    "allow_host_fallback": True,
                    "allow_network": False,
                },
            )
            self.assertEqual(st.status_code, 200, st.text)
            dossier = st.json()
            aid = dossier["audit_id"]
            self.assertEqual(dossier["hitl_status"], "PENDING_APPROVAL")
            self.assertIn("t1", dossier["staging_provenance"]["provenance"])
            self.assertIsNotNone(dossier["dossier_hash"])
            self.assertGreaterEqual(len(dossier["artifacts"]), 1)

            art_name = dossier["artifacts"][0]["filename"]
            art_res = client.get(f"/audit/{aid}/artifacts/{art_name}")
            self.assertEqual(art_res.status_code, 200)
            self.assertTrue(art_res.content.startswith(b"\x89PNG"))

            dec = client.post(
                f"/audit/{aid}/decision",
                json={"decision": "APPROVED", "analyst_notes": "Phase 6 Journey 1 approved"},
            )
            self.assertEqual(dec.status_code, 200, dec.text)
            self.assertEqual(dec.json()["hitl_status"], "APPROVED")

    def test_02_journey_2_odisha_monsoon_fallback_e2e(self) -> None:
        affor_claim = next(c for c in self.upload_data["claims"] if c["claim_type"] == "afforestation")
        with httpx.Client(base_url=self.api_base, timeout=120.0) as client:
            st = client.post(
                "/audit/start",
                json={
                    "document_id": self.upload_data["document_id"],
                    "claim_id": affor_claim["claim_id"],
                    "explicit_geojson_path": str(ROOT_DIR / "data/benchmark_geojson/odisha_forest_test.geojson"),
                    "benchmark_staging_dir": "bench_odisha",
                    "allow_host_fallback": True,
                    "allow_network": False,
                },
            )
            self.assertEqual(st.status_code, 200, st.text)
            dossier = st.json()
            self.assertEqual(dossier["staging_provenance"]["date_shift_applied_days"], -60)
            delta_res = client.get(f"/audit/{dossier['audit_id']}/artifacts/delta_ndvi.png")
            self.assertEqual(delta_res.status_code, 200)
            self.assertTrue(delta_res.content.startswith(b"\x89PNG"))

    def test_03_journey_3_buffered_centroid_to_analyst_polygon_e2e(self) -> None:
        from app.api import create_app
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            local_app = create_app(
                ledger_db_path=base / "l.db",
                checkpoint_db_path=base / "c.db",
                staging_root=ROOT_DIR / "data" / "staging",
                uploads_dir=base / "u",
                brsr_dir=ROOT_DIR / "data" / "brsr_pdfs",
            )
            solar_claim = next(c for c in self.upload_data["claims"] if c["claim_type"] == "captive_solar")
            mock_buf = type(
                "G",
                (),
                {
                    "geometry_confidence": "buffered_centroid",
                    "model_dump": lambda self: {
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[71.905, 27.530], [71.935, 27.530], [71.935, 27.555], [71.905, 27.555], [71.905, 27.530]]],
                        },
                        "geometry_confidence": "buffered_centroid",
                        "resolution_method": "nominatim_buffer",
                        "resolved_location_name": "Bhadla Centroid",
                        "resolved_coordinates": [71.92, 27.54],
                        "estimated_area_hectares": 800.0,
                        "source_reference": "nominatim:mock",
                        "diagnostics": ["Buffered centroid"],
                    },
                },
            )()
            with TestClient(local_app) as tc:
                up = tc.post(
                    "/audit/upload-brsr",
                    data={
                        "company_name": "Tata Power",
                        "relative_path": "Tata_Power_Integrated_Annual_Report_2024_25.pdf",
                        "use_gemini": "false",
                    },
                ).json()
                with patch("app.orchestrator.resolve_claim_geometry", return_value=mock_buf):
                    st = tc.post(
                        "/audit/start",
                        json={
                            "document_id": up["document_id"],
                            "claim_id": solar_claim["claim_id"],
                            "benchmark_staging_dir": "bench_bhadla",
                            "allow_host_fallback": True,
                        },
                    ).json()
                self.assertEqual(st["preliminary_verdict"]["verdict"], "NEEDS_EXACT_BOUNDARY")
                self.assertEqual(st["geometry_confidence"], "buffered_centroid")

                rerun = tc.post(
                    f"/audit/{st['audit_id']}/rerun-polygon",
                    json={
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[71.905, 27.530], [71.935, 27.530], [71.935, 27.555], [71.905, 27.555], [71.905, 27.530]]],
                        },
                        "notes": "Analyst exact boundary",
                    },
                ).json()
                self.assertEqual(rerun["audit_version"], 2)
                self.assertEqual(rerun["geometry_confidence"], "analyst_drawn_boundary")
                self.assertEqual(len(rerun["geometry_revisions"]), 2)
                self.assertEqual(rerun["hitl_status"], "PENDING_APPROVAL")

                dec = tc.post(
                    f"/audit/{st['audit_id']}/decision",
                    json={"decision": "APPROVED", "analyst_notes": "Approved after exact polygon"},
                ).json()
                self.assertEqual(dec["hitl_status"], "APPROVED")

    def test_04_journey_4_emission_reduction_bypass_e2e(self) -> None:
        emis_claim = next(c for c in self.upload_data["claims"] if c["claim_type"] == "emission_reduction")
        with httpx.Client(base_url=self.api_base, timeout=30.0) as client:
            st = client.post(
                "/audit/start",
                json={
                    "document_id": self.upload_data["document_id"],
                    "claim_id": emis_claim["claim_id"],
                    "allow_network": False,
                },
            )
            self.assertEqual(st.status_code, 200, st.text)
            dossier = st.json()
            self.assertEqual(dossier["execution_provenance"]["execution_mode"], "skipped")
            self.assertEqual(dossier["artifacts"], [])
            self.assertEqual(dossier["spectral_metrics"], {})

            dec = client.post(
                f"/audit/{dossier['audit_id']}/decision",
                json={"decision": "APPROVED", "analyst_notes": "Document-only check approved"},
            )
            self.assertEqual(dec.status_code, 200)
            self.assertEqual(dec.json()["hitl_status"], "APPROVED")

        conn = sqlite3.connect(self.ledger_db)
        try:
            row = conn.execute(
                "SELECT hitl_status FROM audit_runs WHERE audit_id = ?",
                (dossier["audit_id"],),
            ).fetchone()
            self.assertEqual(row[0], "APPROVED")
        finally:
            conn.close()
