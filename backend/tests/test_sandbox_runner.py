import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import rasterio
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.sandbox_runner import (
    MAX_ATTEMPTS,
    ResourceConfig,
    SandboxSecurityError,
    _build_docker_command,
    build_analysis_script,
    execute_validated_script_host_audit,
    redact_secrets,
    run_sandbox_analysis,
    sha256_text,
    validate_analysis_script,
)


def _write_synthetic_pair(
    staging_dir: Path,
    t1_b02: float = 0.08,
    t1_b03: float = 0.09,
    t1_b04: float = 0.15,
    t1_b08: float = 0.25,
    t1_b11: float = 0.20,
    t2_b02: float = 0.08,
    t2_b03: float = 0.09,
    t2_b04: float = 0.10,
    t2_b08: float = 0.45,
    t2_b11: float = 0.20,
    scl_val: float = 1.0,
    crs: str = "EPSG:32642",
    pixel_size: float = 10.0,
) -> None:
    h, w = 8, 8
    tf = from_origin(787000.0, 3050000.0, pixel_size, pixel_size)
    bands = ("B02", "B03", "B04", "B08", "B11", "SCL_VALID_MASK")

    for fname, vals in [
        ("t1_crop.tif", (t1_b02, t1_b03, t1_b04, t1_b08, t1_b11, scl_val)),
        ("t2_crop.tif", (t2_b02, t2_b03, t2_b04, t2_b08, t2_b11, scl_val)),
    ]:
        arr = np.zeros((6, h, w), dtype=np.float32)
        for i, v in enumerate(vals):
            arr[i, :, :] = v
        with rasterio.open(
            staging_dir / fname,
            "w",
            driver="GTiff",
            height=h,
            width=w,
            count=6,
            dtype="float32",
            crs=crs,
            transform=tf,
            nodata=np.nan,
        ) as dst:
            dst.write(arr)
            for idx, b in enumerate(bands, start=1):
                dst.set_band_description(idx, b)


class TestSandboxRunnerUnit(unittest.TestCase):
    def test_01_to_06_docker_command_security_flags(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td) / "stage"
            out = Path(td) / "out"
            st.mkdir()
            out.mkdir()
            cmd = _build_docker_command(
                st,
                out,
                "print('ok')",
                "esg-geo-sandbox:latest",
                ResourceConfig(memory="2g", cpus="2.0", timeout_sec=120),
            )
            self.assertEqual(cmd[0:3], ["docker", "run", "--rm"])
            self.assertIn("--network", cmd)
            self.assertEqual(cmd[cmd.index("--network") + 1], "none")
            self.assertIn("--read-only", cmd)
            self.assertEqual(cmd[cmd.index("--user") + 1], "nobody")
            self.assertEqual(cmd[cmd.index("--memory") + 1], "2g")
            self.assertEqual(cmd[cmd.index("--cpus") + 1], "2.0")
            self.assertTrue(any(arg.endswith(":/workspace:ro") for arg in cmd))
            self.assertTrue(any(arg.endswith(":/out:rw") for arg in cmd))
            self.assertNotIn("--privileged", cmd)

    def test_07_timeout_handling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(st)
            with patch(
                "app.sandbox_runner.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=5),
            ):
                res = run_sandbox_analysis("a1", st, resources=ResourceConfig(timeout_sec=5))
            self.assertEqual(res.status, "FAILED")
            self.assertEqual(res.exit_code, -1)
            self.assertIn("timed out", res.stderr)

    def test_08_non_zero_exit_handling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(st)
            proc = MagicMock(returncode=1, stdout="", stderr="SyntaxError: bad")
            with patch("app.sandbox_runner.subprocess.run", return_value=proc):
                res = run_sandbox_analysis("a2", st)
            self.assertEqual(res.status, "FAILED")
            self.assertEqual(res.exit_code, 1)

    def test_09_10_script_hash_and_output_validation(self) -> None:
        script = build_analysis_script("vegetation")
        self.assertEqual(len(sha256_text(script)), 64)
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(st)
            proc = MagicMock(returncode=0, stdout="ANALYSIS_OK", stderr="")
            with patch("app.sandbox_runner.subprocess.run", return_value=proc):
                res = run_sandbox_analysis("a3", st)
            self.assertEqual(res.status, "FAILED")
            self.assertIn("Missing metrics.json", res.stderr)

    def test_11_12_three_attempt_max_and_retry_count(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(st)
            proc = MagicMock(returncode=1, stdout="", stderr="NameError: x")
            cb = MagicMock(return_value="import json\nprint('retry')")
            with patch("app.sandbox_runner.subprocess.run", return_value=proc) as m_run:
                res = run_sandbox_analysis("a4", st, repair_callback=cb)
            self.assertEqual(res.status, "FAILED")
            self.assertEqual(m_run.call_count, MAX_ATTEMPTS)
            self.assertEqual(res.retry_count, MAX_ATTEMPTS - 1)
            self.assertEqual(cb.call_count, MAX_ATTEMPTS - 1)

    def test_13_repair_disabled_without_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(st)
            proc = MagicMock(returncode=1, stdout="", stderr="ValueError: boom")
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
                with patch("app.sandbox_runner.subprocess.run", return_value=proc):
                    res = run_sandbox_analysis("a5", st)
            self.assertEqual(res.attempt_logs[0].repair_status, "unavailable_no_api_key")

    def test_14_invalid_script_rejection(self) -> None:
        with self.assertRaises(SandboxSecurityError):
            validate_analysis_script("import subprocess\nsubprocess.run(['ls'])")
        with self.assertRaises(SandboxSecurityError):
            validate_analysis_script("eval('1+1')")

    def test_15_secret_redaction(self) -> None:
        raw = "token AIzaSyDummyKey12345678901234567890 and se=2026-12-11T00:00:00Z"
        red = redact_secrets(raw)
        self.assertNotIn("AIzaSy", red)
        self.assertNotIn("2026-12-11", red)


class TestSpectralMathDeterministic(unittest.TestCase):
    def test_ndvi_ndbi_area_gain_loss_and_solar_mask(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(
                st,
                t1_b02=0.06,
                t1_b03=0.06,
                t1_b04=0.10,
                t1_b08=0.18,
                t1_b11=0.35,
                t2_b02=0.06,
                t2_b03=0.06,
                t2_b04=0.10,
                t2_b08=0.45,
                t2_b11=0.20,
                pixel_size=20.0,
            )
            metrics, files, script_hash, _ = execute_validated_script_host_audit(st, analysis_type="combined")
            self.assertEqual(len(script_hash), 64)
            self.assertIn("metrics.json", files)
            self.assertAlmostEqual(metrics["pixel_area_ha"], 0.04, places=4)
            self.assertAlmostEqual(metrics["t1_mean_ndvi"], 0.285714, places=3)
            self.assertAlmostEqual(metrics["t2_mean_ndvi"], 0.636364, places=3)
            self.assertAlmostEqual(metrics["delta_ndvi"], 0.350649, places=3)
            self.assertAlmostEqual(metrics["t1_vegetation_area_ha"], 0.0, places=4)
            self.assertAlmostEqual(metrics["t2_vegetation_area_ha"], 64 * 0.04, places=4)
            self.assertAlmostEqual(metrics["vegetation_gain_ha"], 64 * 0.04, places=4)
            self.assertAlmostEqual(metrics["vegetation_loss_ha"], 0.0, places=4)
            self.assertAlmostEqual(metrics["t1_solar_candidate_area_ha"], 64 * 0.04, places=4)
            self.assertAlmostEqual(metrics["t2_solar_candidate_area_ha"], 0.0, places=4)

    def test_zero_denominator_and_nan_scl_masking(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td)
            _write_synthetic_pair(st, t1_b04=0.0, t1_b08=0.0, t2_b04=0.0, t2_b08=0.0, scl_val=0.0)
            metrics, _, _, _ = execute_validated_script_host_audit(st, analysis_type="vegetation")
            self.assertEqual(metrics["valid_pixel_count"], 0)
            self.assertIsNone(metrics["t1_mean_ndvi"])
            self.assertIsNone(metrics["delta_ndvi"])
