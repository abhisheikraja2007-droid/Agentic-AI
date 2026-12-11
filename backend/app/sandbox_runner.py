from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable, Literal, Sequence

import overpy
from pyproj import Geod
from shapely.geometry import LineString, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

logger = logging.getLogger(__name__)

DEFAULT_SANDBOX_IMAGE = "esg-geo-sandbox:latest"
DEFAULT_MEMORY_LIMIT = "2g"
DEFAULT_CPU_LIMIT = "2.0"
DEFAULT_TIMEOUT_SEC = 120
MAX_SCRIPT_BYTES = 65536
MAX_ATTEMPTS = 3

ALLOWED_IMPORTS: frozenset[str] = frozenset(
    {
        "json",
        "math",
        "os",
        "pathlib",
        "sys",
        "numpy",
        "rasterio",
        "shapely",
        "pyproj",
        "matplotlib",
        "matplotlib.pyplot",
        "matplotlib.colors",
    }
)

FORBIDDEN_NAMES: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "subprocess",
        "socket",
        "urllib",
        "requests",
        "http",
        "ctypes",
        "shutil",
        "importlib",
        "os.system",
        "os.popen",
    }
)

SECRET_PATTERN = re.compile(
    r"(AIza[0-9A-Za-z_-]{20,}|(?:se|sig|sk)=[0-9A-Za-z%+/=_-]{10,}|GEMINI_API_KEY=\S+)"
)


class SandboxSecurityError(ValueError):
    pass


class SandboxExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class ResourceConfig:
    memory: str = DEFAULT_MEMORY_LIMIT
    cpus: str = DEFAULT_CPU_LIMIT
    timeout_sec: int = DEFAULT_TIMEOUT_SEC


@dataclass(frozen=True)
class AttemptLog:
    attempt_number: int
    exit_code: int
    stdout: str
    stderr: str
    execution_duration_ms: int
    repair_status: str
    script_sha256: str


@dataclass(frozen=True)
class OSMOverlapResult:
    osm_solar_overlap: bool | Literal["UNKNOWN"]
    elements: list[dict[str, Any]]
    intersection_area_ha: float | None
    retrieved_at_utc: str
    query_provenance: dict[str, Any]
    error: str | None = None


@dataclass(frozen=True)
class SandboxResult:
    status: Literal["SUCCESS", "FAILED", "BLOCKED"]
    analysis_id: str
    script_sha256: str
    stdout: str
    stderr: str
    exit_code: int
    execution_duration_ms: int
    output_files: list[str]
    metrics: dict[str, Any]
    retry_count: int
    attempt_logs: list[AttemptLog] = field(default_factory=list)


def redact_secrets(text: str) -> str:
    return SECRET_PATTERN.sub("[REDACTED]", text)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_analysis_script(script: str) -> None:
    if not isinstance(script, str) or not script.strip():
        raise SandboxSecurityError("Analysis script is empty")
    if len(script.encode("utf-8")) > MAX_SCRIPT_BYTES:
        raise SandboxSecurityError(f"Script exceeds {MAX_SCRIPT_BYTES} byte limit")

    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        raise SandboxSecurityError(f"Script syntax error: {exc}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if alias.name not in ALLOWED_IMPORTS and root not in ALLOWED_IMPORTS:
                    raise SandboxSecurityError(f"Disallowed import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            if mod not in ALLOWED_IMPORTS and root not in ALLOWED_IMPORTS:
                raise SandboxSecurityError(f"Disallowed import-from: {mod}")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                raise SandboxSecurityError(f"Forbidden identifier: {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in {"system", "popen", "spawn", "fork", "execv", "execl"}:
                raise SandboxSecurityError(f"Forbidden attribute call: {node.attr}")


def build_analysis_script(
    analysis_type: Literal["vegetation", "captive_solar", "combined"] = "combined",
    ndvi_threshold: float = 0.30,
    ndvi_change_threshold: float = 0.10,
    solar_ndbi_min: float = 0.0,
    solar_visible_max: float = 0.12,
) -> str:
    return f'''import json
import math
from pathlib import Path
import numpy as np
import rasterio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap

WORKSPACE = Path("/workspace")
OUT_DIR = Path("/out")
OUT_DIR.mkdir(parents=True, exist_ok=True)

ANALYSIS_TYPE = {analysis_type!r}
NDVI_THRESHOLD = float({ndvi_threshold})
NDVI_CHANGE_THRESHOLD = float({ndvi_change_threshold})
SOLAR_NDBI_MIN = float({solar_ndbi_min})
SOLAR_VISIBLE_MAX = float({solar_visible_max})

def load_raster(path: Path):
    with rasterio.open(path) as src:
        if src.crs is None or not src.crs.is_projected:
            raise ValueError(f"Raster CRS must be projected: {{src.crs}}")
        tf = src.transform
        det = abs(tf.a * tf.e - tf.b * tf.d)
        unit_factor = float(src.crs.linear_units_factor[1])
        pixel_area_m2 = det * (unit_factor ** 2)
        pixel_area_ha = pixel_area_m2 / 10000.0
        data = src.read().astype(np.float32)
        bounds = [src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top]
        desc = tuple(src.descriptions)
        crs_str = src.crs.to_string()
    return data, pixel_area_ha, bounds, desc, crs_str

def safe_index(num: np.ndarray, den: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    out = np.full(num.shape, np.nan, dtype=np.float32)
    ok = valid_mask & np.isfinite(num) & np.isfinite(den) & (np.abs(den) > 1e-6)
    out[ok] = (num[ok] / den[ok]).astype(np.float32)
    return out

def save_true_color(data: np.ndarray, bounds: list, title: str, out_path: Path) -> None:
    rgb = np.stack([data[2], data[1], data[0]], axis=-1)
    rgb = np.clip(rgb / 0.30, 0.0, 1.0)
    mask = np.any(~np.isfinite(rgb), axis=-1)
    rgb = np.where(mask[..., None], 0.08, rgb)
    fig, ax = plt.subplots(figsize=(6, 5), dpi=130)
    ax.imshow(rgb, extent=bounds, origin="upper")
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)

def save_scalar_map(arr: np.ndarray, bounds: list, title: str, cmap_name: str, vmin: float, vmax: float, label: str, out_path: Path) -> None:
    cmap = plt.get_cmap(cmap_name).copy()
    cmap.set_bad(color="#111827")
    fig, ax = plt.subplots(figsize=(6, 5), dpi=130)
    im = ax.imshow(arr, extent=bounds, origin="upper", cmap=cmap, vmin=vmin, vmax=vmax)
    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label(label)
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)

def save_mask_map(mask: np.ndarray, valid_mask: np.ndarray, bounds: list, title: str, colors: list, out_path: Path) -> None:
    vis = np.full(mask.shape, np.nan, dtype=np.float32)
    vis[valid_mask] = 0.0
    vis[valid_mask & mask] = 1.0
    cmap = ListedColormap(colors)
    cmap.set_bad(color="#111827")
    fig, ax = plt.subplots(figsize=(6, 5), dpi=130)
    ax.imshow(vis, extent=bounds, origin="upper", cmap=cmap, vmin=0, vmax=1, interpolation="nearest")
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)

d1, px_ha_1, bounds1, desc1, crs1 = load_raster(WORKSPACE / "t1_crop.tif")
d2, px_ha_2, bounds2, desc2, crs2 = load_raster(WORKSPACE / "t2_crop.tif")

if d1.shape != d2.shape or crs1 != crs2:
    raise ValueError(f"T1/T2 mismatch: {{d1.shape}} {{crs1}} vs {{d2.shape}} {{crs2}}")

aoi1 = np.isfinite(d1[5])
aoi2 = np.isfinite(d2[5])
aoi_mask = aoi1 | aoi2
total_aoi_pixels = int(np.count_nonzero(aoi_mask))

valid1 = (d1[5] == 1.0) & np.isfinite(d1[2]) & np.isfinite(d1[3])
valid2 = (d2[5] == 1.0) & np.isfinite(d2[2]) & np.isfinite(d2[3])
both_valid = valid1 & valid2
valid_pixel_count = int(np.count_nonzero(both_valid))
clear_pct = (valid_pixel_count / total_aoi_pixels * 100.0) if total_aoi_pixels > 0 else 0.0

ndvi1 = safe_index(d1[3] - d1[2], d1[3] + d1[2], valid1)
ndvi2 = safe_index(d2[3] - d2[2], d2[3] + d2[2], valid2)
delta_ndvi_arr = np.where(both_valid, ndvi2 - ndvi1, np.nan).astype(np.float32)

t1_mean_ndvi = float(np.nanmean(ndvi1[valid1])) if np.any(valid1) else float("nan")
t2_mean_ndvi = float(np.nanmean(ndvi2[valid2])) if np.any(valid2) else float("nan")
delta_ndvi = float(t2_mean_ndvi - t1_mean_ndvi) if (math.isfinite(t1_mean_ndvi) and math.isfinite(t2_mean_ndvi)) else float("nan")

veg1 = valid1 & (ndvi1 >= NDVI_THRESHOLD)
veg2 = valid2 & (ndvi2 >= NDVI_THRESHOLD)
gain_mask = both_valid & (delta_ndvi_arr >= NDVI_CHANGE_THRESHOLD) & veg2
loss_mask = both_valid & (delta_ndvi_arr <= -NDVI_CHANGE_THRESHOLD) & veg1

t1_veg_ha = float(np.count_nonzero(veg1) * px_ha_1)
t2_veg_ha = float(np.count_nonzero(veg2) * px_ha_2)
gain_ha = float(np.count_nonzero(gain_mask) * px_ha_2)
loss_ha = float(np.count_nonzero(loss_mask) * px_ha_2)
net_veg_change_ha = float(t2_veg_ha - t1_veg_ha)

valid_swir_1 = valid1 & np.isfinite(d1[4]) & np.isfinite(d1[0]) & np.isfinite(d1[1]) & (d1[0] >= 0.0) & (d1[0] <= 1.5) & (d1[1] >= 0.0) & (d1[1] <= 1.5) & (d1[2] >= 0.0) & (d1[2] <= 1.5)
valid_swir_2 = valid2 & np.isfinite(d2[4]) & np.isfinite(d2[0]) & np.isfinite(d2[1]) & (d2[0] >= 0.0) & (d2[0] <= 1.5) & (d2[1] >= 0.0) & (d2[1] <= 1.5) & (d2[2] >= 0.0) & (d2[2] <= 1.5)

ndbi1 = safe_index(d1[4] - d1[3], d1[4] + d1[3], valid_swir_1)
ndbi2 = safe_index(d2[4] - d2[3], d2[4] + d2[3], valid_swir_2)

solar1 = valid_swir_1 & (ndbi1 > SOLAR_NDBI_MIN) & (d1[0] < SOLAR_VISIBLE_MAX) & (d1[1] < SOLAR_VISIBLE_MAX) & (d1[2] < SOLAR_VISIBLE_MAX)
solar2 = valid_swir_2 & (ndbi2 > SOLAR_NDBI_MIN) & (d2[0] < SOLAR_VISIBLE_MAX) & (d2[1] < SOLAR_VISIBLE_MAX) & (d2[2] < SOLAR_VISIBLE_MAX)
solar_change = (solar2.astype(np.int8) - solar1.astype(np.int8))

t1_solar_ha = float(np.count_nonzero(solar1) * px_ha_1)
t2_solar_ha = float(np.count_nonzero(solar2) * px_ha_2)
solar_change_ha = float(t2_solar_ha - t1_solar_ha)

generated_pngs = []
save_true_color(d1, bounds1, "T1 True Color (B04/B03/B02)", OUT_DIR / "t1_true_color.png")
save_true_color(d2, bounds2, "T2 True Color (B04/B03/B02)", OUT_DIR / "t2_true_color.png")
generated_pngs.extend(["t1_true_color.png", "t2_true_color.png"])

if ANALYSIS_TYPE in ("vegetation", "combined"):
    save_scalar_map(ndvi1, bounds1, "T1 NDVI", "RdYlGn", -0.2, 0.9, "NDVI", OUT_DIR / "t1_ndvi.png")
    save_scalar_map(ndvi2, bounds2, "T2 NDVI", "RdYlGn", -0.2, 0.9, "NDVI", OUT_DIR / "t2_ndvi.png")
    save_scalar_map(delta_ndvi_arr, bounds2, "Delta NDVI (T2 - T1)", "BrBG", -0.4, 0.4, "Delta NDVI", OUT_DIR / "delta_ndvi.png")
    generated_pngs.extend(["t1_ndvi.png", "t2_ndvi.png", "delta_ndvi.png"])

if ANALYSIS_TYPE in ("captive_solar", "combined"):
    save_mask_map(solar1, valid_swir_1, bounds1, "T1 Spectral Solar Candidate", ["#1f2937", "#06b6d4"], OUT_DIR / "t1_solar_candidate.png")
    save_mask_map(solar2, valid_swir_2, bounds2, "T2 Spectral Solar Candidate", ["#1f2937", "#eab308"], OUT_DIR / "t2_solar_candidate.png")
    solar_vis = np.where(valid_swir_1 & valid_swir_2, solar_change.astype(np.float32), np.nan)
    save_scalar_map(solar_vis, bounds2, "Solar Candidate Change (T2 - T1)", "coolwarm", -1.0, 1.0, "Change (-1/0/+1)", OUT_DIR / "solar_candidate_change.png")
    generated_pngs.extend(["t1_solar_candidate.png", "t2_solar_candidate.png", "solar_candidate_change.png"])

metrics = {{
    "analysis_type": ANALYSIS_TYPE,
    "crs": crs1,
    "pixel_area_ha": px_ha_1,
    "valid_pixel_count": valid_pixel_count,
    "total_aoi_pixel_count": total_aoi_pixels,
    "clear_pixel_coverage_pct": round(clear_pct, 4),
    "ndvi_threshold": NDVI_THRESHOLD,
    "ndvi_change_threshold": NDVI_CHANGE_THRESHOLD,
    "t1_mean_ndvi": round(t1_mean_ndvi, 6) if math.isfinite(t1_mean_ndvi) else None,
    "t2_mean_ndvi": round(t2_mean_ndvi, 6) if math.isfinite(t2_mean_ndvi) else None,
    "delta_ndvi": round(delta_ndvi, 6) if math.isfinite(delta_ndvi) else None,
    "t1_vegetation_area_ha": round(t1_veg_ha, 4),
    "t2_vegetation_area_ha": round(t2_veg_ha, 4),
    "vegetation_gain_ha": round(gain_ha, 4),
    "vegetation_loss_ha": round(loss_ha, 4),
    "net_vegetation_change_ha": round(net_veg_change_ha, 4),
    "t1_mean_ndbi": round(float(np.nanmean(ndbi1[valid_swir_1])), 6) if np.any(valid_swir_1) else None,
    "t2_mean_ndbi": round(float(np.nanmean(ndbi2[valid_swir_2])), 6) if np.any(valid_swir_2) else None,
    "t1_solar_candidate_area_ha": round(t1_solar_ha, 4),
    "t2_solar_candidate_area_ha": round(t2_solar_ha, 4),
    "solar_candidate_change_ha": round(solar_change_ha, 4),
    "solar_thresholds": {{"ndbi_min": SOLAR_NDBI_MIN, "visible_max": SOLAR_VISIBLE_MAX}},
    "is_heuristic_solar_candidate": True,
    "generated_pngs": generated_pngs,
}}
tmp_metrics = OUT_DIR / "metrics.json.tmp"
tmp_metrics.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
tmp_metrics.replace(OUT_DIR / "metrics.json")
print("ANALYSIS_OK")
'''


def _build_docker_command(
    staging_dir: Path,
    output_dir: Path,
    script: str,
    image: str,
    resources: ResourceConfig,
) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=128m",
        "--memory",
        resources.memory,
        "--cpus",
        resources.cpus,
        "--user",
        "nobody",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "-v",
        f"{staging_dir.resolve()}:/workspace:ro",
        "-v",
        f"{output_dir.resolve()}:/out:rw",
        "-e",
        "MPLCONFIGDIR=/tmp/matplotlib",
        "-e",
        "HOME=/tmp",
        image,
        "python",
        "-c",
        script,
    ]


def _classify_failure(exit_code: int, stderr: str, timed_out: bool) -> tuple[str, bool]:
    if timed_out:
        return "timeout", False
    low = stderr.lower()
    if "dockerdesktop" in low or "cannot find the file specified" in low or "daemon" in low:
        return "docker_unavailable", False
    if exit_code == 137 or "killed" in low or "memory" in low:
        return "oom", False
    return "script_error", True


def _validate_outputs(output_dir: Path) -> tuple[dict[str, Any], list[str]]:
    metrics_path = output_dir / "metrics.json"
    if not metrics_path.exists():
        raise SandboxExecutionError("Missing metrics.json in output directory")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    pngs = metrics.get("generated_pngs") or []
    verified_files = ["metrics.json"]
    for png_name in pngs:
        p = output_dir / png_name
        if not p.exists() or p.stat().st_size == 0:
            raise SandboxExecutionError(f"Missing or empty PNG: {png_name}")
        verified_files.append(png_name)
    return metrics, verified_files


def run_sandbox_analysis(
    analysis_id: str,
    staging_dir: str | Path,
    analysis_type: Literal["vegetation", "captive_solar", "combined"] = "combined",
    script_content: str | None = None,
    output_dir: str | Path | None = None,
    image: str = DEFAULT_SANDBOX_IMAGE,
    resources: ResourceConfig | None = None,
    repair_callback: Callable[[str, str, str], str] | None = None,
) -> SandboxResult:
    staging_path = Path(staging_dir).resolve()
    if not staging_path.exists() or not (staging_path / "t1_crop.tif").exists() or not (staging_path / "t2_crop.tif").exists():
        raise SandboxExecutionError(f"Staging directory missing t1_crop.tif or t2_crop.tif: {staging_path}")

    out_path = Path(output_dir).resolve() if output_dir else (staging_path / "outputs")
    out_path.mkdir(parents=True, exist_ok=True)
    res_cfg = resources or ResourceConfig()

    current_script = script_content if script_content is not None else build_analysis_script(analysis_type=analysis_type)
    validate_analysis_script(current_script)

    attempt_logs: list[AttemptLog] = []
    gemini_configured = bool(os.getenv("GEMINI_API_KEY"))

    for attempt in range(1, MAX_ATTEMPTS + 1):
        script_hash = sha256_text(current_script)
        cmd = _build_docker_command(staging_path, out_path, current_script, image, res_cfg)
        t0 = time.perf_counter()
        timed_out = False
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=res_cfg.timeout_sec,
                shell=False,
            )
            exit_code = proc.returncode
            stdout = redact_secrets(proc.stdout or "")
            stderr = redact_secrets(proc.stderr or "")
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = -1
            stdout = redact_secrets((exc.stdout or "") if isinstance(exc.stdout, str) else "")
            stderr = f"Execution timed out after {res_cfg.timeout_sec}s"
        except FileNotFoundError as exc:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            attempt_logs.append(
                AttemptLog(attempt, -1, "", f"Docker CLI not found: {exc}", duration_ms, "not_applicable", script_hash)
            )
            return SandboxResult(
                status="BLOCKED",
                analysis_id=analysis_id,
                script_sha256=script_hash,
                stdout="",
                stderr=f"Docker CLI not found: {exc}",
                exit_code=-1,
                execution_duration_ms=duration_ms,
                output_files=[],
                metrics={},
                retry_count=attempt - 1,
                attempt_logs=attempt_logs,
            )

        duration_ms = int((time.perf_counter() - t0) * 1000)

        if exit_code == 0 and not timed_out:
            try:
                metrics, output_files = _validate_outputs(out_path)
                attempt_logs.append(
                    AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, "none", script_hash)
                )
                return SandboxResult(
                    status="SUCCESS",
                    analysis_id=analysis_id,
                    script_sha256=script_hash,
                    stdout=stdout,
                    stderr=stderr,
                    exit_code=0,
                    execution_duration_ms=duration_ms,
                    output_files=output_files,
                    metrics=metrics,
                    retry_count=attempt - 1,
                    attempt_logs=attempt_logs,
                )
            except SandboxExecutionError as val_exc:
                exit_code = 1
                stderr = f"{stderr}\nOutput validation failed: {val_exc}".strip()

        failure_kind, repair_eligible = _classify_failure(exit_code, stderr, timed_out)
        if failure_kind == "docker_unavailable":
            attempt_logs.append(
                AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, "docker_unavailable", script_hash)
            )
            return SandboxResult(
                status="BLOCKED",
                analysis_id=analysis_id,
                script_sha256=script_hash,
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                execution_duration_ms=duration_ms,
                output_files=[],
                metrics={},
                retry_count=attempt - 1,
                attempt_logs=attempt_logs,
            )

        repair_status = "exhausted"
        if attempt < MAX_ATTEMPTS and repair_eligible:
            if repair_callback is not None:
                try:
                    proposed = repair_callback(current_script, stderr, failure_kind)
                    validate_analysis_script(proposed)
                    current_script = proposed
                    repair_status = "repaired_and_validated"
                except Exception as rep_exc:
                    repair_status = f"repair_rejected: {rep_exc}"
                    attempt_logs.append(
                        AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, repair_status, script_hash)
                    )
                    break
            elif not gemini_configured:
                repair_status = "unavailable_no_api_key"
                attempt_logs.append(
                    AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, repair_status, script_hash)
                )
                break
            else:
                repair_status = "no_repair_callback"
                attempt_logs.append(
                    AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, repair_status, script_hash)
                )
                break
        else:
            attempt_logs.append(
                AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, repair_status, script_hash)
            )
            break

        attempt_logs.append(
            AttemptLog(attempt, exit_code, stdout, stderr, duration_ms, repair_status, script_hash)
        )

    last = attempt_logs[-1]
    return SandboxResult(
        status="FAILED",
        analysis_id=analysis_id,
        script_sha256=last.script_sha256,
        stdout=last.stdout,
        stderr=last.stderr,
        exit_code=last.exit_code,
        execution_duration_ms=sum(a.execution_duration_ms for a in attempt_logs),
        output_files=[],
        metrics={},
        retry_count=len(attempt_logs) - 1,
        attempt_logs=attempt_logs,
    )


def execute_validated_script_host_audit(
    staging_dir: str | Path,
    analysis_type: Literal["vegetation", "captive_solar", "combined"] = "combined",
    output_dir: str | Path | None = None,
) -> tuple[dict[str, Any], list[str], str, int]:
    staging_path = Path(staging_dir).resolve()
    out_path = Path(output_dir).resolve() if output_dir else (staging_path / "outputs")
    out_path.mkdir(parents=True, exist_ok=True)
    script = build_analysis_script(analysis_type=analysis_type)
    validate_analysis_script(script)
    script_hash = sha256_text(script)

    rewritten = (
        script.replace('Path("/workspace")', f"Path({str(staging_path)!r})")
        .replace('Path("/out")', f"Path({str(out_path)!r})")
    )
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-c", rewritten],
        capture_output=True,
        text=True,
        timeout=DEFAULT_TIMEOUT_SEC,
        shell=False,
    )
    duration_ms = int((time.perf_counter() - t0) * 1000)
    if proc.returncode != 0:
        raise SandboxExecutionError(f"Host audit execution failed: {proc.stderr}")
    metrics, files = _validate_outputs(out_path)
    return metrics, files, script_hash, duration_ms


def query_osm_solar_overlap(
    aoi_geojson: str | Path | dict[str, Any],
    timeout_sec: int = 20,
) -> OSMOverlapResult:
    ts = datetime.now(timezone.utc).isoformat()
    if isinstance(aoi_geojson, (str, Path)):
        obj = json.loads(Path(aoi_geojson).read_text(encoding="utf-8"))
    else:
        obj = aoi_geojson

    if obj.get("type") == "FeatureCollection":
        aoi_geom = unary_union([shape(f["geometry"]) for f in obj["features"]])
    elif obj.get("type") == "Feature":
        aoi_geom = shape(obj["geometry"])
    else:
        aoi_geom = shape(obj)

    minx, miny, maxx, maxy = aoi_geom.bounds
    query = (
        f"[out:json][timeout:{timeout_sec}];"
        f"("
        f'nwr["power"="plant"]["plant:source"="solar"]({miny},{minx},{maxy},{maxx});'
        f'nwr["generator:source"="solar"]({miny},{minx},{maxy},{maxx});'
        f");"
        f"out body geom;"
    )
    provenance = {"bbox": [minx, miny, maxx, maxy], "timeout_sec": timeout_sec, "query": query}

    try:
        api = overpy.Overpass()
        res = api.query(query)
    except Exception as exc:
        logger.warning("Overpass OSM query failed: %s", exc)
        return OSMOverlapResult(
            osm_solar_overlap="UNKNOWN",
            elements=[],
            intersection_area_ha=None,
            retrieved_at_utc=ts,
            query_provenance=provenance,
            error=str(exc),
        )

    geod = Geod(ellps="WGS84")
    matched: list[dict[str, Any]] = []
    intersecting_geoms: list[BaseGeometry] = []

    for node in res.nodes:
        pt = shape({"type": "Point", "coordinates": [float(node.lon), float(node.lat)]})
        if aoi_geom.intersects(pt):
            matched.append({"osm_id": f"node/{node.id}", "geometry_type": "Point", "tags": dict(node.tags)})

    for way in res.ways:
        coords = [(float(n.lon), float(n.lat)) for n in way.nodes]
        if len(coords) < 2:
            continue
        geom: BaseGeometry = Polygon(coords) if (len(coords) >= 4 and coords[0] == coords[-1]) else LineString(coords)
        if not geom.is_valid:
            geom = geom.buffer(0)
        if aoi_geom.intersects(geom):
            inter = aoi_geom.intersection(geom)
            intersecting_geoms.append(inter)
            matched.append({"osm_id": f"way/{way.id}", "geometry_type": geom.geom_type, "tags": dict(way.tags)})

    for rel in res.relations:
        matched.append({"osm_id": f"relation/{rel.id}", "geometry_type": "Relation", "tags": dict(rel.tags)})

    total_area_ha = 0.0
    if intersecting_geoms:
        u = unary_union(intersecting_geoms)
        if u.area > 0:
            area_m2, _ = geod.geometry_area_perimeter(u)
            total_area_ha = round(abs(area_m2) / 10000.0, 4)

    return OSMOverlapResult(
        osm_solar_overlap=len(matched) > 0,
        elements=matched,
        intersection_area_ha=total_area_ha,
        retrieved_at_utc=ts,
        query_provenance=provenance,
    )
