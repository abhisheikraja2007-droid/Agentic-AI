import contextlib
import math
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.verdict_engine import (
    AuditLedger,
    VerdictInput,
    VerdictValidationError,
    evaluate_verdict,
)


def _base_input(**overrides) -> VerdictInput:
    defaults = dict(
        claim_id="CLM-001",
        claim_type="afforestation",
        claimed_area_ha=10.0,
        claim_age_months=24,
        geometry_confidence="exact_boundary",
        allocation_granularity="site_specific",
        t1_mean_ndvi=0.25,
        t2_mean_ndvi=0.45,
        delta_ndvi=0.20,
        t1_vegetation_area_ha=5.0,
        t2_vegetation_area_ha=9.0,
        vegetation_gain_ha=4.0,
        vegetation_loss_ha=0.0,
        t2_solar_candidate_area_ha=0.0,
        clear_pixel_coverage_pct=98.0,
        temporal_pair_complete=True,
        osm_solar_overlap="UNKNOWN",
        ground_truth_verified=True,
    )
    defaults.update(overrides)
    return VerdictInput(**defaults)


class TestVerdictEngineRules(unittest.TestCase):
    def test_rule_a_buffered_centroid_always_needs_exact_boundary(self) -> None:
        res = evaluate_verdict(_base_input(geometry_confidence="buffered_centroid"))
        self.assertEqual(res.verdict, "NEEDS_EXACT_BOUNDARY")
        self.assertIn("RULE_A_BUFFERED_CENTROID", res.rules_triggered)

    def test_rule_b_early_stage_afforestation_at_17_months(self) -> None:
        res = evaluate_verdict(
            _base_input(claim_type="afforestation", claim_age_months=17, delta_ndvi=0.01, t2_vegetation_area_ha=1.0)
        )
        self.assertEqual(res.verdict, "EARLY_STAGE_MONITORING")
        self.assertIn("RULE_B_EARLY_STAGE_AFFORESTATION", res.rules_triggered)

    def test_rule_b_does_not_trigger_at_18_months(self) -> None:
        res = evaluate_verdict(
            _base_input(claim_type="afforestation", claim_age_months=18, delta_ndvi=0.01, t2_vegetation_area_ha=1.0)
        )
        self.assertNotEqual(res.verdict, "EARLY_STAGE_MONITORING")
        self.assertEqual(res.verdict, "PARTIAL_DISCREPANCY_REVIEW")

    def test_rule_c_aggregated_unsplit_skips_ratio_penalty(self) -> None:
        res = evaluate_verdict(
            _base_input(allocation_granularity="aggregated_unsplit", claimed_area_ha=10000.0, t2_vegetation_area_ha=5.0)
        )
        self.assertEqual(res.verdict, "PARTIAL_DISCREPANCY_REVIEW")
        self.assertIn("RULE_C_AGGREGATED_UNSPLIT", res.rules_triggered)
        self.assertIsNone(res.site_area_ratio)

    def test_rule_d_captive_solar_explicit_false_caps_verified(self) -> None:
        res = evaluate_verdict(
            _base_input(
                claim_type="captive_solar",
                claimed_area_ha=10.0,
                t2_solar_candidate_area_ha=8.0,
                osm_solar_overlap=False,
            )
        )
        self.assertEqual(res.verdict, "PARTIAL_DISCREPANCY_REVIEW")
        self.assertIn("RULE_D_CAPTIVE_SOLAR_NO_OSM_CAP", res.rules_triggered)

    def test_rule_d_captive_solar_unknown_not_treated_as_false(self) -> None:
        res = evaluate_verdict(
            _base_input(
                claim_type="captive_solar",
                claimed_area_ha=10.0,
                t2_solar_candidate_area_ha=8.0,
                osm_solar_overlap="UNKNOWN",
            )
        )
        self.assertEqual(res.verdict, "VERIFIED")
        self.assertEqual(res.evidence.osm_evidence, "UNKNOWN")

    def test_missing_evidence_and_nan_prevent_verified(self) -> None:
        res_nan = evaluate_verdict(_base_input(delta_ndvi=float("nan")))
        self.assertEqual(res_nan.verdict, "INSUFFICIENT_EVIDENCE")

        res_inc = evaluate_verdict(_base_input(temporal_pair_complete=False))
        self.assertEqual(res_inc.verdict, "INSUFFICIENT_EVIDENCE")

        res_cov = evaluate_verdict(_base_input(clear_pixel_coverage_pct=50.0))
        self.assertEqual(res_cov.verdict, "INSUFFICIENT_EVIDENCE")

    def test_negative_areas_rejected(self) -> None:
        with self.assertRaises(VerdictValidationError):
            evaluate_verdict(_base_input(claimed_area_ha=-5.0))
        with self.assertRaises(VerdictValidationError):
            evaluate_verdict(_base_input(t2_vegetation_area_ha=-1.0))
        with self.assertRaises(VerdictValidationError):
            evaluate_verdict(_base_input(claim_age_months=-2))

    def test_determinism_and_precedence(self) -> None:
        inp = _base_input(geometry_confidence="buffered_centroid", allocation_granularity="aggregated_unsplit")
        r1 = evaluate_verdict(inp)
        r2 = evaluate_verdict(inp)
        self.assertEqual(r1, r2)
        self.assertEqual(r1.verdict, "NEEDS_EXACT_BOUNDARY")

    def test_rule_e_phenology_doy_skew_caps_verified_afforestation(self) -> None:
        ok_res = evaluate_verdict(_base_input(inter_annual_doy_skew_days=12))
        self.assertEqual(ok_res.verdict, "VERIFIED")

        skew_res = evaluate_verdict(_base_input(inter_annual_doy_skew_days=55))
        self.assertEqual(skew_res.verdict, "PARTIAL_DISCREPANCY_REVIEW")
        self.assertIn("RULE_E_PHENOLOGY_DOY_SKEW", skew_res.rules_triggered)


class TestAuditLedgerSQLite(unittest.TestCase):
    def test_sqlite_persistence_and_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "audit_ledger.db"
            ledger = AuditLedger(db)
            verdict = evaluate_verdict(_base_input())
            metrics = {
                "t1_mean_ndvi": 0.25,
                "t2_mean_ndvi": 0.45,
                "delta_ndvi": 0.20,
                "t2_vegetation_area_ha": 9.0,
                "vegetation_gain_ha": 4.0,
                "vegetation_loss_ha": 0.0,
                "t2_solar_candidate_area_ha": 0.0,
            }
            manifest = {
                "provenance": {
                    "t1": {"stac_item_ids": ["S2_T1"], "aoi_geojson_sha256": "abc"},
                    "t2": {"stac_item_ids": ["S2_T2"], "aoi_geojson_sha256": "abc"},
                }
            }
            ledger.record_audit_run(
                analysis_id="ANA-1",
                claim_id="CLM-001",
                claim_type="afforestation",
                status="SUCCESS",
                verdict=verdict,
                metrics=metrics,
                manifest=manifest,
                script_sha256="deadbeef" * 8,
                attempt_logs=[
                    {
                        "attempt_number": 1,
                        "exit_code": 0,
                        "stdout": "ANALYSIS_OK",
                        "stderr": "",
                        "execution_duration_ms": 120,
                        "repair_status": "none",
                    }
                ],
            )
            with contextlib.closing(sqlite3.connect(db)) as conn:
                row = conn.execute("SELECT final_verdict FROM analyses WHERE analysis_id='ANA-1'").fetchone()
                self.assertEqual(row[0], "VERIFIED")
                log_count = conn.execute("SELECT COUNT(*) FROM execution_logs WHERE analysis_id='ANA-1'").fetchone()[0]
                self.assertEqual(log_count, 1)
