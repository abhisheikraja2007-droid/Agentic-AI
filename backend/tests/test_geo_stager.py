from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import pystac
import rasterio
from rasterio.transform import from_origin
import rioxarray  # noqa: F401
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.geo_stager import (
    DEFAULT_BANDS,
    GeoStagerError,
    _compute_reflectance_offset,
    _determine_target_crs,
    _load_aoi_geometry,
    _parse_processing_baseline,
    _safe_replace_year,
    _search_grouped_by_solar_day,
    _sha256_json,
    _write_json_atomic,
    _write_multiband_geotiff,
    stage_anniversary_pair,
)

SAMPLE_AOI = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [71.910, 27.535],
                        [71.920, 27.535],
                        [71.920, 27.545],
                        [71.910, 27.545],
                        [71.910, 27.535],
                    ]
                ],
            },
        }
    ],
}


def _make_item(
    item_id: str,
    dt_str: str,
    cloud_cover: float,
    mgrs_tile: str,
    baseline: str = "05.11",
    coords: list[list[list[float]]] | None = None,
) -> pystac.Item:
    geom_coords = coords or [
        [
            [71.80, 27.40],
            [72.10, 27.40],
            [72.10, 27.70],
            [71.80, 27.70],
            [71.80, 27.40],
        ]
    ]
    item = pystac.Item(
        id=item_id,
        geometry={"type": "Polygon", "coordinates": geom_coords},
        bbox=[
            min(p[0] for p in geom_coords[0]),
            min(p[1] for p in geom_coords[0]),
            max(p[0] for p in geom_coords[0]),
            max(p[1] for p in geom_coords[0]),
        ],
        datetime=datetime.fromisoformat(dt_str).replace(tzinfo=timezone.utc),
        properties={
            "eo:cloud_cover": cloud_cover,
            "s2:mgrs_tile": mgrs_tile,
            "s2:processing_baseline": baseline,
            "platform": "sentinel-2b",
        },
    )
    for b in (*DEFAULT_BANDS, "SCL"):
        item.add_asset(b, pystac.Asset(href=f"https://example.com/{item_id}/{b}.tif?se=secret_token"))
    return item


def _make_mock_dataset(
    scl_value: float = 4.0,
    dn_value: float = 2500.0,
    height: int = 120,
    width: int = 120,
    crs: str = "EPSG:32642",
    x0: float = 787000.0,
    y0: float = 3050000.0,
) -> xr.Dataset:
    xs = x0 + np.arange(width) * 10.0 + 5.0
    ys = y0 - np.arange(height) * 10.0 - 5.0
    data_vars = {}
    for b in DEFAULT_BANDS:
        arr = np.full((height, width), dn_value, dtype=np.float32)
        data_vars[b] = (("y", "x"), arr)
    scl_arr = np.full((height, width), scl_value, dtype=np.float32)
    data_vars["SCL"] = (("y", "x"), scl_arr)
    ds = xr.Dataset(data_vars, coords={"y": ys, "x": xs})
    ds = ds.rio.write_crs(crs)
    ds = ds.rio.write_transform(from_origin(x0, y0, 10.0, 10.0))
    return ds


class TestGeoStagerUnit(unittest.TestCase):
    def test_01_aoi_hash_determinism(self) -> None:
        h1 = _sha256_json({"b": 2, "a": 1})
        h2 = _sha256_json({"a": 1, "b": 2})
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)

    def test_02_invalid_geojson_rejection(self) -> None:
        with self.assertRaises(GeoStagerError):
            _load_aoi_geometry({"type": "Point", "coordinates": [71.9, 27.5]})
        with self.assertRaises(GeoStagerError):
            _load_aoi_geometry({"type": "FeatureCollection", "features": []})

    def test_03_polygon_closure_and_validity(self) -> None:
        _, geom = _load_aoi_geometry(SAMPLE_AOI)
        self.assertTrue(geom.is_valid)
        ring = list(geom.exterior.coords)
        self.assertEqual(ring[0], ring[-1])

    def test_04_05_06_07_stac_grouping_mgrs_and_ranking(self) -> None:
        it1_a = _make_item("S2_D1_T43Q", "2025-02-10T05:30:00", 20.0, "43Q")
        it1_b = _make_item("S2_D1_T44Q", "2025-02-10T05:30:05", 30.0, "44Q")
        it2 = _make_item("S2_D2_T43Q", "2025-02-15T05:30:00", 5.0, "43Q")
        mock_cat = MagicMock()
        mock_cat.search.return_value.items.return_value = [it1_a, it1_b, it2]

        grouped = _search_grouped_by_solar_day(mock_cat, [71.9, 27.5, 72.0, 27.6], date(2025, 2, 12))
        self.assertEqual(len(grouped), 2)
        self.assertEqual(grouped[0][0], "2025-02-15")
        self.assertEqual(grouped[1][0], "2025-02-10")
        self.assertEqual(len(grouped[1][1]), 2)

    def test_08_09_scl_masking_and_clear_ratio(self) -> None:
        items = [_make_item("S2_CLOUDY", "2025-02-15T05:30:00", 10.0, "42R")]
        cloudy_ds = _make_mock_dataset(scl_value=9.0)
        with patch("app.geo_stager.odc.stac.load", return_value=cloudy_ds):
            from app.geo_stager import _evaluate_and_mosaic_day

            _, geom = _load_aoi_geometry(SAMPLE_AOI)
            res = _evaluate_and_mosaic_day(items, geom, "EPSG:32642", min_clear_ratio=0.75)
            self.assertIsNone(res)

    def test_10_reflectance_offset_handling(self) -> None:
        it_new = _make_item("S2_NEW", "2025-02-15T05:30:00", 5.0, "42R", baseline="05.11")
        it_old = _make_item("S2_OLD", "2021-02-15T05:30:00", 5.0, "42R", baseline="03.00")
        s1, o1, _ = _compute_reflectance_offset(it_new, "B04")
        s2, o2, _ = _compute_reflectance_offset(it_old, "B04")
        self.assertAlmostEqual(s1, 0.0001)
        self.assertAlmostEqual(o1, -0.1)
        self.assertAlmostEqual(s2, 0.0001)
        self.assertAlmostEqual(o2, 0.0)
        self.assertEqual(_parse_processing_baseline("05.11"), 5.11)

    def test_11_12_13_geotiff_nodata_float32_and_metadata(self) -> None:
        arr = np.full((6, 16, 16), 0.25, dtype=np.float32)
        arr[:, 0, 0] = np.nan
        tf = from_origin(787000.0, 3050000.0, 10.0, 10.0)
        bands = [*DEFAULT_BANDS, "SCL_VALID_MASK"]
        with tempfile.TemporaryDirectory() as td:
            out_tif = _write_multiband_geotiff(Path(td) / "test.tif", arr, tf, "EPSG:32642", bands)
            with rasterio.open(out_tif) as src:
                self.assertEqual(src.dtypes[0], "float32")
                self.assertEqual(src.crs.to_epsg(), 32642)
                self.assertEqual(tuple(src.descriptions), tuple(bands))
                self.assertTrue(np.isnan(src.read(1)[0, 0]))

    def test_14_15_16_17_18_stage_anniversary_pair_end_to_end(self) -> None:
        t2_item = _make_item("S2_T2_2025", "2025-02-15T05:30:00", 5.0, "42R", baseline="05.11")
        t1_item = _make_item("S2_T1_2023", "2023-02-15T05:30:00", 8.0, "42R", baseline="05.09")

        mock_cat = MagicMock()
        mock_cat.search.side_effect = [
            MagicMock(items=MagicMock(return_value=[t2_item])),
            MagicMock(items=MagicMock(return_value=[t1_item])),
        ]
        ds_t2 = _make_mock_dataset(scl_value=4.0, dn_value=2500.0)
        ds_t1 = _make_mock_dataset(scl_value=4.0, dn_value=2200.0)

        with tempfile.TemporaryDirectory() as td:
            with patch("app.geo_stager.odc.stac.load", side_effect=[ds_t2, ds_t1]):
                manifest = stage_anniversary_pair(
                    aoi_geojson=SAMPLE_AOI,
                    baseline_year=2023,
                    target_date_str="2025-02-15",
                    staging_dir=td,
                    catalog=mock_cat,
                )
            self.assertEqual(manifest["status"], "STAGED")
            self.assertEqual(manifest["band_order"], [*DEFAULT_BANDS, "SCL_VALID_MASK"])
            self.assertNotIn("secret_token", json.dumps(manifest))
            self.assertFalse((Path(td) / "manifest.json.tmp").exists())
            with rasterio.open(Path(td) / "t1_crop.tif") as s1, rasterio.open(Path(td) / "t2_crop.tif") as s2:
                self.assertEqual(s1.crs, s2.crs)
                self.assertEqual(s1.transform, s2.transform)
                self.assertEqual((s1.height, s1.width), (s2.height, s2.width))

    def test_19_leap_year_date_handling(self) -> None:
        self.assertEqual(_safe_replace_year(date(2024, 2, 29), 2023), date(2023, 2, 28))

    def test_20_no_scene_found_exception(self) -> None:
        mock_cat = MagicMock()
        mock_cat.search.return_value.items.return_value = []
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(GeoStagerError):
                stage_anniversary_pair(
                    aoi_geojson=SAMPLE_AOI,
                    baseline_year=2023,
                    target_date_str="2025-02-15",
                    staging_dir=td,
                    shift_steps_days=(0,),
                    catalog=mock_cat,
                )

    def test_utm_boundary_detection(self) -> None:
        seam_path = Path(__file__).resolve().parents[2] / "data" / "benchmark_geojson" / "mgrs_seam_test.geojson"
        _, geom = _load_aoi_geometry(seam_path)
        crs, epsg, crosses = _determine_target_crs(geom)
        self.assertTrue(crosses)
        self.assertIn(epsg, (32643, 32644))
        self.assertEqual(crs, f"EPSG:{epsg}")

    def test_atomic_json_write(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "manifest.json"
            _write_json_atomic(p, {"status": "STAGED"})
            self.assertTrue(p.exists())
            self.assertFalse(p.with_suffix(".json.tmp").exists())
