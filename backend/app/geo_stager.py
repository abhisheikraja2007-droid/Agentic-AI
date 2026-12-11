from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import odc.stac
import planetary_computer as pc
import pystac
import pystac_client
import rasterio
import rioxarray
from rasterio.crs import CRS
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform, unary_union
from pyproj import Transformer

logger = logging.getLogger(__name__)

PLANETARY_COMPUTER_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
DEFAULT_COLLECTION = "sentinel-2-l2a"
DEFAULT_BANDS: tuple[str, ...] = ("B02", "B03", "B04", "B08", "B11")
DEFAULT_SHIFT_STEPS_DAYS: tuple[int, ...] = (0, 30, -30, 60, -60, 90, -90)
INVALID_SCL_CLASSES: frozenset[int] = frozenset({0, 1, 3, 8, 9, 10})
SNOW_SCL_CLASS = 11


class GeoStagerError(RuntimeError):
    pass


@dataclass(frozen=True)
class SceneProvenance:
    role: str
    stac_item_ids: list[str]
    collection: str
    acquisition_date: str
    platforms: list[str]
    processing_baselines: list[str]
    mean_tile_cloud_cover_pct: float
    polygon_clear_pixel_pct: float
    utm_epsg: int
    target_crs: str
    aoi_geojson_sha256: str
    mgrs_tiles: list[str]
    band_order: list[str]
    resolution_m: float
    source_asset_ids: list[str]
    reflectance_normalization: str
    clear_pixel_count: int
    total_valid_aoi_pixel_count: int
    date_shift_days: int
    crosses_utm_boundary: bool = False


def _sha256_json(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _parse_processing_baseline(raw: Any) -> float:
    if raw is None:
        return 0.0
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning("Unable to parse s2:processing_baseline=%r; defaulting to 0.0", raw)
        return 0.0


def _safe_replace_year(d: date, year: int) -> date:
    try:
        return d.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def _load_aoi_geometry(aoi_geojson: str | Path | dict[str, Any]) -> tuple[dict[str, Any], BaseGeometry]:
    if isinstance(aoi_geojson, (str, Path)):
        raw_text = Path(aoi_geojson).read_text(encoding="utf-8")
        obj = json.loads(raw_text)
    elif isinstance(aoi_geojson, dict):
        obj = aoi_geojson
    else:
        raise GeoStagerError(f"Unsupported AOI type: {type(aoi_geojson).__name__}")

    obj_type = obj.get("type")
    if obj_type == "FeatureCollection":
        features = obj.get("features") or []
        if not features:
            raise GeoStagerError("FeatureCollection contains no features")
        geoms = [shape(f["geometry"]) for f in features if f.get("geometry")]
        geom = unary_union(geoms)
    elif obj_type == "Feature":
        if not obj.get("geometry"):
            raise GeoStagerError("Feature has no geometry")
        geom = shape(obj["geometry"])
    elif obj_type in {"Polygon", "MultiPolygon"}:
        geom = shape(obj)
    else:
        raise GeoStagerError(f"Unsupported GeoJSON type: {obj_type}")

    if geom.is_empty or not geom.is_valid or geom.area <= 0.0:
        raise GeoStagerError("AOI geometry is empty, invalid, or has zero area")

    minx, miny, maxx, maxy = geom.bounds
    if not (-180.0 <= minx <= maxx <= 180.0 and -90.0 <= miny <= maxy <= 90.0):
        raise GeoStagerError(f"AOI coordinates out of WGS84 bounds: {geom.bounds}")

    return obj, geom


def _determine_target_crs(geom_wgs84: BaseGeometry) -> tuple[str, int, bool]:
    minx, _, maxx, _ = geom_wgs84.bounds
    centroid = geom_wgs84.centroid
    z_west = int((minx + 180.0) // 6.0) + 1
    z_east = int((maxx + 180.0) // 6.0) + 1
    z_center = int((centroid.x + 180.0) // 6.0) + 1
    epsg = (32600 if centroid.y >= 0.0 else 32700) + z_center
    return f"EPSG:{epsg}", epsg, (z_west != z_east)


def _extract_mgrs_tile(item: pystac.Item) -> str:
    props = item.properties
    tile = props.get("s2:mgrs_tile")
    if tile:
        return str(tile)
    grid_code = props.get("grid:code")
    if grid_code and "-" in str(grid_code):
        return str(grid_code).split("-")[-1]
    return "UNKNOWN"


def _search_grouped_by_solar_day(
    catalog: pystac_client.Client,
    bbox: Sequence[float],
    center_date: date,
    window_days: int = 20,
    max_cloud_cover: float = 45.0,
    collection: str = DEFAULT_COLLECTION,
) -> list[tuple[str, list[pystac.Item]]]:
    start_d = center_date - timedelta(days=window_days)
    end_d = center_date + timedelta(days=window_days)
    dt_range = f"{start_d.isoformat()}/{end_d.isoformat()}"

    try:
        search = catalog.search(
            collections=[collection],
            bbox=list(bbox),
            datetime=dt_range,
            query={"eo:cloud_cover": {"lt": max_cloud_cover}},
        )
        items = list(search.items())
    except Exception as exc:
        raise GeoStagerError(f"STAC search failed for {collection} ({dt_range}): {exc}") from exc

    if not items:
        return []

    grouped: dict[str, list[pystac.Item]] = {}
    for item in items:
        if item.datetime is None:
            continue
        day_str = item.datetime.date().isoformat()
        grouped.setdefault(day_str, []).append(item)

    def _rank_key(entry: tuple[str, list[pystac.Item]]) -> tuple[float, int, str]:
        day_str, day_items = entry
        clouds = [
            float(it.properties.get("eo:cloud_cover", 100.0))
            for it in day_items
        ]
        mean_cloud = sum(clouds) / len(clouds)
        day_delta = abs((date.fromisoformat(day_str) - center_date).days)
        return (mean_cloud, day_delta, day_str)

    ranked = sorted(grouped.items(), key=_rank_key)
    logger.info(
        "STAC search %s (%s): %d items across %d solar days",
        collection,
        dt_range,
        len(items),
        len(ranked),
    )
    return ranked


def _compute_reflectance_offset(item: pystac.Item, band: str) -> tuple[float, float, str]:
    asset = item.assets.get(band)
    if asset is not None:
        raster_bands = asset.extra_fields.get("raster:bands")
        if isinstance(raster_bands, list) and raster_bands:
            rb = raster_bands[0]
            if "offset" in rb or "scale" in rb:
                scale = float(rb.get("scale", 0.0001))
                offset = float(rb.get("offset", 0.0))
                return scale, offset, "stac_raster_bands_metadata"

    baseline = _parse_processing_baseline(item.properties.get("s2:processing_baseline"))
    offset_dn = -1000.0 if baseline >= 4.0 else 0.0
    return 0.0001, offset_dn * 0.0001, f"s2_baseline_{baseline:.2f}_dn_offset"


def _evaluate_and_mosaic_day(
    items: list[pystac.Item],
    aoi_geom_wgs84: BaseGeometry,
    target_crs: str,
    bands: Sequence[str] = DEFAULT_BANDS,
    resolution: float = 10.0,
    min_clear_ratio: float = 0.75,
    invalid_scl_classes: frozenset[int] = INVALID_SCL_CLASSES,
    include_snow_as_invalid: bool = False,
    target_geobox: Any = None,
) -> tuple[np.ndarray, Affine, Any, dict[str, Any]] | None:
    if not items:
        return None

    item_geoms = [shape(it.geometry) for it in items if it.geometry is not None]
    if not item_geoms:
        raise GeoStagerError("STAC items contain no geometries")

    footprint_union = unary_union(item_geoms)
    if not footprint_union.intersects(aoi_geom_wgs84):
        return None
    coverage_ratio = footprint_union.intersection(aoi_geom_wgs84).area / aoi_geom_wgs84.area
    if coverage_ratio < 0.99:
        logger.info("Skipping day: AOI footprint coverage %.2f%% < 99%%", coverage_ratio * 100.0)
        return None

    for it in items:
        for b in (*bands, "SCL"):
            if b not in it.assets:
                raise GeoStagerError(f"Missing asset {b} in STAC item {it.id}")

    load_kwargs: dict[str, Any] = {
        "bands": [*bands, "SCL"],
        "groupby": "solar_day",
        "dtype": "float32",
        "nodata": np.nan,
        "patch_url": pc.sign,
    }
    if target_geobox is not None:
        load_kwargs["geobox"] = target_geobox
    else:
        minx, miny, maxx, maxy = aoi_geom_wgs84.bounds
        load_kwargs["crs"] = target_crs
        load_kwargs["resolution"] = resolution
        load_kwargs["bbox"] = [minx, miny, maxx, maxy]

    try:
        ds = odc.stac.load(items, **load_kwargs)
    except Exception as exc:
        raise GeoStagerError(f"odc.stac.load failed: {exc}") from exc

    if "time" in ds.dims:
        if ds.sizes["time"] == 0:
            return None
        ds = ds.isel(time=0)

    scl_da = ds["SCL"]
    height, width = scl_da.shape
    if height == 0 or width == 0:
        raise GeoStagerError("Loaded raster has zero dimensions")

    for b in bands:
        if ds[b].shape != (height, width):
            raise GeoStagerError(f"Band {b} shape {ds[b].shape} != SCL shape {(height, width)}")

    transform: Affine = ds.rio.transform()
    transformer = Transformer.from_crs("EPSG:4326", target_crs, always_xy=True)
    aoi_proj = shapely_transform(transformer.transform, aoi_geom_wgs84)

    aoi_mask = geometry_mask(
        [aoi_proj],
        out_shape=(height, width),
        transform=transform,
        invert=True,
        all_touched=False,
    )
    total_aoi_pixels = int(np.count_nonzero(aoi_mask))
    if total_aoi_pixels == 0:
        raise GeoStagerError("AOI mask covers zero pixels at target resolution")

    scl_vals = scl_da.values
    invalid_classes = set(invalid_scl_classes)
    if include_snow_as_invalid:
        invalid_classes.add(SNOW_SCL_CLASS)

    scl_finite = np.isfinite(scl_vals)
    scl_int = np.where(scl_finite, np.rint(scl_vals), 0).astype(np.int32)
    scl_is_invalid = (~scl_finite) | np.isin(scl_int, list(invalid_classes))
    clear_mask = aoi_mask & (~scl_is_invalid)

    clear_pixels = int(np.count_nonzero(clear_mask))
    clear_ratio = clear_pixels / total_aoi_pixels
    if clear_ratio < min_clear_ratio:
        logger.info(
            "Rejecting solar day %s: clear_ratio=%.3f < %.3f",
            items[0].datetime.date().isoformat() if items[0].datetime else "unknown",
            clear_ratio,
            min_clear_ratio,
        )
        return None

    scale, offset, norm_method = _compute_reflectance_offset(items[0], bands[0])
    out_bands: list[np.ndarray] = []
    for b in bands:
        raw_arr = ds[b].values.astype(np.float32, copy=False)
        refl = np.where(clear_mask & np.isfinite(raw_arr), raw_arr * scale + offset, np.nan).astype(np.float32)
        refl = np.where(np.isfinite(refl), np.maximum(refl, np.float32(0.0)), np.nan).astype(np.float32)
        out_bands.append(refl)

    scl_valid_band = np.where(aoi_mask, np.where(clear_mask, 1.0, 0.0), np.nan).astype(np.float32)
    out_bands.append(scl_valid_band)
    stack = np.stack(out_bands, axis=0).astype(np.float32)

    meta = {
        "polygon_clear_pixel_pct": round(clear_ratio * 100.0, 4),
        "clear_pixel_count": clear_pixels,
        "total_valid_aoi_pixel_count": total_aoi_pixels,
        "reflectance_normalization": norm_method,
    }
    return stack, transform, ds.odc.geobox, meta


def _write_multiband_geotiff(
    path: Path,
    data: np.ndarray,
    transform: Affine,
    crs: str,
    band_names: Sequence[str],
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    count, height, width = data.shape
    if count != len(band_names):
        raise GeoStagerError(f"Band count mismatch: {count} != {len(band_names)}")
    if height == 0 or width == 0:
        raise GeoStagerError("Cannot write empty GeoTIFF")

    profile: dict[str, Any] = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": count,
        "dtype": "float32",
        "crs": CRS.from_user_input(crs),
        "transform": transform,
        "nodata": np.nan,
        "compress": "deflate",
    }
    if height >= 256 and width >= 256:
        profile.update({"tiled": True, "blockxsize": 256, "blockysize": 256})

    tmp_path = path.with_suffix(".tif.tmp")
    with rasterio.open(tmp_path, "w", **profile) as dst:
        dst.write(data.astype(np.float32, copy=False))
        for idx, name in enumerate(band_names, start=1):
            dst.set_band_description(idx, name)
    os.replace(tmp_path, path)

    with rasterio.open(path) as src:
        if src.width != width or src.height != height or src.count != count:
            raise GeoStagerError(f"Written GeoTIFF dimension mismatch: {path}")
        if src.crs is None:
            raise GeoStagerError(f"Written GeoTIFF missing CRS: {path}")
        if tuple(src.descriptions) != tuple(band_names):
            raise GeoStagerError(f"Written GeoTIFF band description mismatch: {src.descriptions}")
        arr = src.read()
        if np.isinf(arr).any():
            raise GeoStagerError(f"Written GeoTIFF contains infinite values: {path}")

    return path


def _build_provenance(
    role: str,
    items: list[pystac.Item],
    acq_date: str,
    eval_meta: dict[str, Any],
    utm_epsg: int,
    target_crs: str,
    aoi_sha256: str,
    band_order: Sequence[str],
    resolution_m: float,
    date_shift_days: int,
    crosses_utm_boundary: bool,
    collection: str = DEFAULT_COLLECTION,
) -> SceneProvenance:
    platforms = sorted({str(it.properties.get("platform", "unknown")) for it in items})
    baselines = sorted({str(it.properties.get("s2:processing_baseline", "unknown")) for it in items})
    clouds = [float(it.properties.get("eo:cloud_cover", 0.0)) for it in items]
    mgrs_tiles = sorted({_extract_mgrs_tile(it) for it in items})
    asset_ids = [f"{it.id}:{b}" for it in items for b in band_order if b != "SCL_VALID_MASK"]

    return SceneProvenance(
        role=role,
        stac_item_ids=[it.id for it in items],
        collection=collection,
        acquisition_date=acq_date,
        platforms=platforms,
        processing_baselines=baselines,
        mean_tile_cloud_cover_pct=round(sum(clouds) / max(len(clouds), 1), 4),
        polygon_clear_pixel_pct=float(eval_meta["polygon_clear_pixel_pct"]),
        utm_epsg=utm_epsg,
        target_crs=target_crs,
        aoi_geojson_sha256=aoi_sha256,
        mgrs_tiles=mgrs_tiles,
        band_order=list(band_order),
        resolution_m=float(resolution_m),
        source_asset_ids=asset_ids,
        reflectance_normalization=str(eval_meta["reflectance_normalization"]),
        clear_pixel_count=int(eval_meta["clear_pixel_count"]),
        total_valid_aoi_pixel_count=int(eval_meta["total_valid_aoi_pixel_count"]),
        date_shift_days=int(date_shift_days),
        crosses_utm_boundary=crosses_utm_boundary,
    )


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=False), encoding="utf-8")
    os.replace(tmp_path, path)


def stage_anniversary_pair(
    aoi_geojson: str | Path | dict[str, Any],
    baseline_year: int,
    target_date_str: str,
    staging_dir: str | Path,
    bands: Sequence[str] = DEFAULT_BANDS,
    shift_steps_days: Sequence[int] = DEFAULT_SHIFT_STEPS_DAYS,
    window_days: int = 20,
    max_cloud_cover: float = 45.0,
    min_clear_ratio: float = 0.75,
    resolution_m: float = 10.0,
    overwrite: bool = False,
    stac_url: str = PLANETARY_COMPUTER_STAC_URL,
    catalog: pystac_client.Client | None = None,
) -> dict[str, Any]:
    aoi_obj, aoi_geom = _load_aoi_geometry(aoi_geojson)
    aoi_sha256 = _sha256_json(aoi_obj)

    try:
        target_base_date = date.fromisoformat(target_date_str)
    except ValueError as exc:
        raise GeoStagerError(f"Invalid target_date_str {target_date_str!r}: {exc}") from exc

    if baseline_year >= target_base_date.year:
        raise GeoStagerError(
            f"baseline_year ({baseline_year}) must be earlier than target year ({target_base_date.year})"
        )

    out_dir = Path(staging_dir)
    manifest_path = out_dir / "manifest.json"
    if manifest_path.exists() and not overwrite:
        raise GeoStagerError(f"Staging directory already contains manifest.json: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    target_crs, utm_epsg, crosses_utm = _determine_target_crs(aoi_geom)
    band_order = [*bands, "SCL_VALID_MASK"]
    client = catalog or pystac_client.Client.open(stac_url, modifier=pc.sign_inplace)

    for shift_days in shift_steps_days:
        t2_center = target_base_date + timedelta(days=shift_days)
        t1_center = _safe_replace_year(target_base_date, baseline_year) + timedelta(days=shift_days)

        t2_candidates = _search_grouped_by_solar_day(
            client, aoi_geom.bounds, t2_center, window_days=window_days, max_cloud_cover=max_cloud_cover
        )
        t1_candidates = _search_grouped_by_solar_day(
            client, aoi_geom.bounds, t1_center, window_days=window_days, max_cloud_cover=max_cloud_cover
        )
        if not t2_candidates or not t1_candidates:
            continue

        selected_t2 = None
        for acq_date, day_items in t2_candidates:
            res = _evaluate_and_mosaic_day(
                day_items,
                aoi_geom,
                target_crs,
                bands=bands,
                resolution=resolution_m,
                min_clear_ratio=min_clear_ratio,
            )
            if res is not None:
                selected_t2 = (acq_date, day_items, *res)
                break
        if selected_t2 is None:
            continue

        t2_date, t2_items, t2_stack, t2_transform, t2_geobox, t2_meta = selected_t2

        selected_t1 = None
        for acq_date, day_items in t1_candidates:
            res = _evaluate_and_mosaic_day(
                day_items,
                aoi_geom,
                target_crs,
                bands=bands,
                resolution=resolution_m,
                min_clear_ratio=min_clear_ratio,
                target_geobox=t2_geobox,
            )
            if res is not None:
                selected_t1 = (acq_date, day_items, *res)
                break
        if selected_t1 is None:
            continue

        t1_date, t1_items, t1_stack, t1_transform, _, t1_meta = selected_t1

        if t1_stack.shape != t2_stack.shape or t1_transform != t2_transform:
            raise GeoStagerError("T1 and T2 grid alignment mismatch")

        t1_path = _write_multiband_geotiff(out_dir / "t1_crop.tif", t1_stack, t1_transform, target_crs, band_order)
        t2_path = _write_multiband_geotiff(out_dir / "t2_crop.tif", t2_stack, t2_transform, target_crs, band_order)

        prov_t1 = _build_provenance(
            "t1", t1_items, t1_date, t1_meta, utm_epsg, target_crs, aoi_sha256,
            band_order, resolution_m, shift_days, crosses_utm,
        )
        prov_t2 = _build_provenance(
            "t2", t2_items, t2_date, t2_meta, utm_epsg, target_crs, aoi_sha256,
            band_order, resolution_m, shift_days, crosses_utm,
        )

        manifest = {
            "status": "STAGED",
            "date_shift_applied_days": shift_days,
            "band_order": band_order,
            "t1_file": t1_path.name,
            "t2_file": t2_path.name,
            "provenance": {
                "t1": asdict(prov_t1),
                "t2": asdict(prov_t2),
            },
        }
        _write_json_atomic(manifest_path, manifest)
        logger.info("Staged anniversary pair in %s (t1=%s, t2=%s, shift=%dd)", out_dir, t1_date, t2_date, shift_days)
        return manifest

    raise GeoStagerError(
        f"No valid cloud-free anniversary pair found for target={target_date_str}, baseline_year={baseline_year}"
    )
