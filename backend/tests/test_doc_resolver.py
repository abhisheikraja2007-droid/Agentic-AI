from datetime import date
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import fitz
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.doc_resolver import (
    ExtractedClaim,
    LocationResolutionError,
    PageContent,
    SOLAR_HECTARES_PER_MW,
    TesseractUnavailableError,
    _resolve_tesseract_cmd,
    classify_claim,
    extract_claims_deterministic,
    extract_claims_from_pdf,
    extract_claims_with_gemini,
    extract_pdf_pages,
    extract_quantitative_value,
    filter_relevant_pages,
    resolve_claim_geometry,
    resolve_explicit_geojson,
    resolve_nominatim_buffer,
    resolve_osm_polygon,
    to_verdict_input,
    validate_verbatim_quote,
)
from app.verdict_engine import evaluate_verdict


def _make_text_pdf(path: Path, pages_text: list[str]) -> None:
    doc = fitz.open()
    for txt in pages_text:
        page = doc.new_page()
        page.insert_text((50, 72), txt, fontsize=11)
    doc.save(path)
    doc.close()


def _make_image_only_pdf(path: Path, text: str) -> None:
    img = Image.new("RGB", (900, 200), color="white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=32)
    draw.text((30, 70), text, fill="black", font=font)
    img_path = path.with_suffix(".png")
    img.save(img_path)
    doc = fitz.open()
    page = doc.new_page(width=900, height=200)
    page.insert_image(fitz.Rect(0, 0, 900, 200), filename=str(img_path))
    doc.save(path)
    doc.close()
    img_path.unlink()


def _sample_claim(**overrides) -> ExtractedClaim:
    defaults = dict(
        claim_id="TEST-P1-001",
        company_name="TestCorp",
        claim_type="captive_solar",
        quantitative_value=25.0,
        quantitative_unit="MW",
        estimated_hectares=45.0,
        estimated_hectares_is_heuristic=True,
        plantation_year=2022,
        allocation_granularity="site_specific",
        site_name="Bhadla Solar Park",
        state="Rajasthan",
        district="Jodhpur",
        page_number=1,
        exact_verbatim_quote="Commissioned 25 MW captive solar at Bhadla Solar Park in Rajasthan in 2022.",
        source_extraction_mode="native_text",
        route_action="GEOSPATIAL_VERIFICATION",
    )
    defaults.update(overrides)
    return ExtractedClaim(**defaults)


class TestPDFIngestionAndOCR(unittest.TestCase):
    def test_01_02_native_text_and_1_based_pages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "native.pdf"
            _make_text_pdf(pdf, ["A" * 120, "B" * 120])
            total, pages = extract_pdf_pages(pdf, ocr_enabled=False)
            self.assertEqual(total, 2)
            self.assertEqual([p.page_number for p in pages], [1, 2])
            self.assertEqual(pages[0].extraction_mode, "native_text")

    def test_03_04_06_ocr_fallback_on_image_page(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "scanned.pdf"
            _make_image_only_pdf(pdf, "Afforestation 250 hectares in Odisha")
            total, pages = extract_pdf_pages(pdf, ocr_enabled=True)
            self.assertEqual(total, 1)
            self.assertEqual(pages[0].page_number, 1)
            self.assertEqual(pages[0].extraction_mode, "ocr")
            self.assertIn("250", pages[0].text)

    def test_05_missing_tesseract_raises_clear_error(self) -> None:
        with patch.dict(os.environ, {"TESSERACT_CMD": r"C:\nonexistent\tesseract.exe"}, clear=False):
            with self.assertRaises(TesseractUnavailableError):
                _resolve_tesseract_cmd()

    def test_07_08_keyword_prefilter_preserves_page_numbers(self) -> None:
        pages = [
            PageContent(1, "Financial balance sheet revenue profit", "native_text"),
            PageContent(2, "Principle 6 afforestation 120 hectares", "native_text"),
            PageContent(3, "Board of directors remuneration", "native_text"),
        ]
        filtered = filter_relevant_pages(pages)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].page_number, 2)

    def test_hybrid_header_plus_image_table_ocr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            img = Image.new("RGB", (800, 600), color="white")
            draw = ImageDraw.Draw(img)
            font = ImageFont.load_default(size=34)
            draw.text((40, 220), "Afforestation of 420 hectares completed.", fill="black", font=font)
            img_path = Path(td) / "tbl.png"
            img.save(img_path)

            pdf = Path(td) / "hybrid.pdf"
            doc = fitz.open()
            page = doc.new_page(width=800, height=800)
            header = "Annual Sustainability Report 2024-25 — Section C Principle 6 Environmental Performance Table Header Reference Note."
            self.assertGreaterEqual(len(header), 100)
            page.insert_text((30, 40), header, fontsize=11)
            page.insert_image(fitz.Rect(0, 120, 800, 760), filename=str(img_path))
            doc.save(pdf)
            doc.close()

            res = extract_claims_from_pdf(pdf, "HybridCo", use_gemini=False, ocr_enabled=True)
            self.assertEqual(res.ocr_page_count, 1)
            self.assertEqual(len(res.accepted_claims), 1)
            self.assertEqual(res.accepted_claims[0].quantitative_value, 420.0)
            self.assertEqual(res.accepted_claims[0].source_extraction_mode, "ocr")


class TestClaimExtraction(unittest.TestCase):
    def test_09_to_12_classifications(self) -> None:
        self.assertEqual(classify_claim("Afforestation of 500 hectares completed."), "afforestation")
        self.assertEqual(classify_claim("Protected forest area under avoided deforestation of 200 ha."), "deforestation_prevention")
        self.assertEqual(classify_claim("Installed 25 MW captive solar power plant."), "captive_solar")
        self.assertEqual(classify_claim("Achieved 12,500 tCO2e emission reduction."), "emission_reduction")
        self.assertIsNone(classify_claim("Spent Rs. 50 crore on tree plantation expenditure."))

    def test_13_to_16_quantitative_units(self) -> None:
        self.assertEqual(extract_quantitative_value("1,250 hectares planted"), (1250.0, "hectares"))
        self.assertEqual(extract_quantitative_value("2.5 MW solar capacity"), (2.5, "MW"))
        self.assertEqual(extract_quantitative_value("50,000 trees planted"), (50000.0, "trees"))
        self.assertEqual(extract_quantitative_value("12,500 tCO2e avoided"), (12500.0, "tCO2e"))

    def test_17_to_22_deterministic_rules_and_routing(self) -> None:
        pages = [
            PageContent(
                4,
                "Company commissioned 10 MW captive solar at Bhadla Solar Park in Rajasthan. "
                "Across India, 500 hectares of afforestation was completed. "
                "Achieved 4,000 tCO2e emission reduction.",
                "native_text",
            )
        ]
        claims, rej = extract_claims_deterministic(pages, "DemoCo")
        self.assertEqual(len(rej), 0)
        self.assertEqual(len(claims), 3)

        solar, affor, emis = claims
        self.assertEqual(solar.estimated_hectares, round(10.0 * SOLAR_HECTARES_PER_MW, 4))
        self.assertTrue(solar.estimated_hectares_is_heuristic)
        self.assertIsNone(solar.plantation_year)
        self.assertEqual(solar.allocation_granularity, "site_specific")
        self.assertEqual(solar.route_action, "GEOSPATIAL_VERIFICATION")

        self.assertEqual(affor.allocation_granularity, "aggregated_unsplit")
        self.assertIsNone(affor.site_name)

        self.assertEqual(emis.route_action, "DOCUMENT_ONLY_CHECK")

    def test_planned_vs_commissioned_disambiguation(self) -> None:
        pages = [
            PageContent(
                1,
                "Solar expansion has 50 MW planned, 12 MW commissioned at Bhadla Solar Park in Rajasthan. "
                "The company plans to install 100 MW captive solar by 2030.",
                "native_text",
            )
        ]
        claims, rej = extract_claims_deterministic(pages, "DemoCo")
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].quantitative_value, 12.0)
        self.assertEqual(len(rej), 1)
        self.assertIn("REJECTED_PROPOSED_TARGET", rej[0])


class TestVerbatimAndGeminiFallback(unittest.TestCase):
    def test_23_to_28_verbatim_validation(self) -> None:
        src = "The company planted   1,200   hectares\nof native forest in 2023."
        self.assertTrue(validate_verbatim_quote(src, "The company planted 1,200 hectares of native forest in 2023."))
        self.assertFalse(validate_verbatim_quote(src, "The company planted 1200 ha of trees in 2023."))
        self.assertFalse(validate_verbatim_quote(src, "Completely invented quote."))
        self.assertFalse(validate_verbatim_quote("Other page text", "1,200 hectares"))
        self.assertFalse(validate_verbatim_quote(src, ""))

    def test_29_to_34_gemini_fallback_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "rep.pdf"
            _make_text_pdf(pdf, ["Afforestation of 300 hectares in Odisha completed during FY 2023-24." + " " * 80])
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
                res = extract_claims_from_pdf(pdf, "DemoCo", use_gemini=True, ocr_enabled=False)
                self.assertEqual(res.extraction_mode, "offline_deterministic")
                self.assertEqual(len(res.accepted_claims), 1)

        bad_llm = MagicMock()
        bad_llm.invoke.return_value = SimpleNamespace(
            content=json.dumps(
                [
                    {
                        "claim_type": "afforestation",
                        "quantitative_value": 300,
                        "quantitative_unit": "hectares",
                        "exact_verbatim_quote": "Fabricated quote not on page",
                    }
                ]
            )
        )
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_key"}, clear=False):
            with patch("langchain_google_genai.ChatGoogleGenerativeAI", return_value=bad_llm):
                pages = [PageContent(1, "Afforestation of 300 hectares completed.", "native_text")]
                g_claims, g_rej, g_ok = extract_claims_with_gemini(pages, "DemoCo")
                self.assertTrue(g_ok)
                self.assertEqual(len(g_claims), 0)
                self.assertGreaterEqual(len(g_rej), 1)


class TestLocationResolver(unittest.TestCase):
    def test_35_36_explicit_geojson(self) -> None:
        res = resolve_claim_geometry(
            _sample_claim(),
            explicit_geojson_path="data/benchmark_geojson/bhadla_solar.geojson",
        )
        self.assertEqual(res.geometry_confidence, "exact_boundary")
        self.assertEqual(res.resolution_method, "explicit_geojson")

        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "pt.geojson"
            bad.write_text(json.dumps({"type": "Point", "coordinates": [71.9, 27.5]}), encoding="utf-8")
            with self.assertRaises(LocationResolutionError):
                resolve_explicit_geojson(bad)

    def test_37_38_39_overpass_polygon_and_point_rejection(self) -> None:
        poly_nodes = [
            SimpleNamespace(lon=71.90, lat=27.53),
            SimpleNamespace(lon=71.93, lat=27.53),
            SimpleNamespace(lon=71.93, lat=27.55),
            SimpleNamespace(lon=71.90, lat=27.55),
            SimpleNamespace(lon=71.90, lat=27.53),
        ]
        mock_api = MagicMock()
        mock_api.query.return_value = SimpleNamespace(
            ways=[SimpleNamespace(id=12345, nodes=poly_nodes, tags={"name": "Bhadla Solar Park"})]
        )
        with patch("app.doc_resolver.overpy.Overpass", return_value=mock_api):
            res = resolve_osm_polygon(_sample_claim())
            self.assertIsNotNone(res)
            self.assertEqual(res.geometry_confidence, "osm_polygon")
            self.assertEqual(res.source_reference, "osm:way/12345")

        mock_api.query.return_value = SimpleNamespace(ways=[], nodes=[SimpleNamespace(id=99, lon=71.9, lat=27.5)])
        with patch("app.doc_resolver.overpy.Overpass", return_value=mock_api):
            self.assertIsNone(resolve_osm_polygon(_sample_claim()))

        huge_district_nodes = [
            SimpleNamespace(lon=71.50, lat=27.20),
            SimpleNamespace(lon=72.00, lat=27.20),
            SimpleNamespace(lon=72.00, lat=27.70),
            SimpleNamespace(lon=71.50, lat=27.70),
            SimpleNamespace(lon=71.50, lat=27.20),
        ]
        mock_api.query.return_value = SimpleNamespace(
            ways=[SimpleNamespace(id=99999, nodes=huge_district_nodes, tags={"name": "Jodhpur Industrial Area"})]
        )
        with patch("app.doc_resolver.overpy.Overpass", return_value=mock_api):
            self.assertIsNone(resolve_osm_polygon(_sample_claim(estimated_hectares=20.0)))

    def test_40_41_42_43_46_nominatim_buffer_and_unresolved(self) -> None:
        mock_geo = MagicMock()
        mock_geo.geocode.return_value = [SimpleNamespace(latitude=27.54, longitude=71.92, address="Bhadla, Jodhpur, Rajasthan, India")]
        with patch("app.doc_resolver.Nominatim", return_value=mock_geo):
            res = resolve_nominatim_buffer(_sample_claim(estimated_hectares=100.0))
            self.assertEqual(res.geometry_confidence, "buffered_centroid")
            self.assertEqual(res.resolution_method, "nominatim_buffer")
            geom = shape(res.geometry)
            self.assertTrue(geom.is_valid)
            expected_radius_m = max(1500.0, math.sqrt(100.0 * 10000.0 / math.pi))
            expected_area_ha = (math.pi * expected_radius_m ** 2) / 10000.0
            self.assertAlmostEqual(res.estimated_area_hectares, expected_area_ha, delta=15.0)

        no_site = resolve_nominatim_buffer(_sample_claim(site_name=None))
        self.assertEqual(no_site.geometry_confidence, "unresolved")

        mock_geo.geocode.return_value = [
            SimpleNamespace(latitude=27.5, longitude=71.9, address="Site A, Rajasthan, India"),
            SimpleNamespace(latitude=20.9, longitude=85.1, address="Site A, Odisha, India"),
        ]
        with patch("app.doc_resolver.Nominatim", return_value=mock_geo):
            ambig = resolve_nominatim_buffer(_sample_claim(state=None))
            self.assertEqual(ambig.geometry_confidence, "unresolved")

    def test_44_45_allow_network_false_and_api_failure(self) -> None:
        res = resolve_claim_geometry(_sample_claim(), allow_network=False)
        self.assertEqual(res.geometry_confidence, "unresolved")
        self.assertEqual(res.resolution_method, "none")


class TestPhase2Compatibility(unittest.TestCase):
    def test_47_to_50_verdict_engine_integration(self) -> None:
        metrics = {
            "t1_mean_ndvi": 0.25,
            "t2_mean_ndvi": 0.45,
            "delta_ndvi": 0.20,
            "t1_vegetation_area_ha": 10.0,
            "t2_vegetation_area_ha": 40.0,
            "vegetation_gain_ha": 30.0,
            "vegetation_loss_ha": 0.0,
            "t2_solar_candidate_area_ha": 40.0,
            "clear_pixel_coverage_pct": 98.0,
        }
        claim = _sample_claim()
        buf_res = resolve_claim_geometry(claim, allow_network=False).model_copy(
            update={"geometry_confidence": "buffered_centroid"}
        )
        v_buf = evaluate_verdict(to_verdict_input(claim, buf_res, metrics, analysis_date=date(2025, 2, 15)))
        self.assertEqual(v_buf.verdict, "NEEDS_EXACT_BOUNDARY")

        agg_claim = _sample_claim(allocation_granularity="aggregated_unsplit", site_name=None)
        exact_res = resolve_explicit_geojson("data/benchmark_geojson/bhadla_solar.geojson")
        v_agg = evaluate_verdict(to_verdict_input(agg_claim, exact_res, metrics, analysis_date=date(2025, 2, 15)))
        self.assertEqual(v_agg.verdict, "PARTIAL_DISCREPANCY_REVIEW")

        emis_claim = _sample_claim(
            claim_type="emission_reduction",
            quantitative_unit="tCO2e",
            estimated_hectares=None,
            route_action="DOCUMENT_ONLY_CHECK",
        )
        self.assertEqual(emis_claim.route_action, "DOCUMENT_ONLY_CHECK")
