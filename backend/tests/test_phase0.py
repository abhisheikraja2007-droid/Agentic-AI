import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import fitz
import geopandas as gpd
from PIL import Image, ImageDraw, ImageFont
import pytesseract
from shapely.geometry import shape

ROOT_DIR = Path(__file__).resolve().parents[2]
GEOJSON_DIR = ROOT_DIR / "data" / "benchmark_geojson"
BRSR_DIR = ROOT_DIR / "data" / "brsr_pdfs"


class TestPhase0Environment(unittest.TestCase):
    def test_python_311(self) -> None:
        self.assertEqual(sys.version_info[:2], (3, 11))

    def test_required_imports(self) -> None:
        modules = [
            "pystac_client",
            "planetary_computer",
            "odc.stac",
            "rioxarray",
            "rasterio",
            "geopandas",
            "shapely",
            "pyproj",
            "fitz",
            "pytesseract",
            "PIL",
            "overpy",
            "geopy",
            "langgraph",
            "langgraph.checkpoint.sqlite",
            "langchain_google_genai",
            "fastapi",
            "uvicorn",
            "multipart",
            "dotenv",
        ]
        for mod in modules:
            with self.subTest(module=mod):
                importlib.import_module(mod)

    def test_fastapi_app_import_and_health(self) -> None:
        sys.path.insert(0, str(ROOT_DIR / "backend"))
        from app.api import app, health

        self.assertEqual(app.title, "ESG Geo Auditor API")
        res = health()
        self.assertEqual(res["status"], "ok")


class TestPhase0GeoJSON(unittest.TestCase):
    FILES = [
        "bhadla_solar.geojson",
        "odisha_forest_test.geojson",
        "mgrs_seam_test.geojson",
    ]

    def test_geojson_files_valid(self) -> None:
        for fname in self.FILES:
            path = GEOJSON_DIR / fname
            with self.subTest(file=fname):
                self.assertTrue(path.exists(), f"Missing {path}")
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data["type"], "FeatureCollection")
                self.assertGreaterEqual(len(data["features"]), 1)

                geom_dict = data["features"][0]["geometry"]
                self.assertEqual(geom_dict["type"], "Polygon")
                ring = geom_dict["coordinates"][0]
                self.assertEqual(ring[0], ring[-1], "Polygon ring is not closed")

                geom = shape(geom_dict)
                self.assertTrue(geom.is_valid, "Shapely geometry invalid")
                self.assertGreater(geom.area, 0.0)

                gdf = gpd.read_file(path)
                self.assertIsNotNone(gdf.crs)
                self.assertEqual(gdf.crs.to_epsg(), 4326)


class TestPhase0DocumentsAndOCR(unittest.TestCase):
    def test_pillow_image_creation(self) -> None:
        img = Image.new("RGB", (200, 60), color="white")
        draw = ImageDraw.Draw(img)
        draw.text((10, 20), "ESG 2025", fill="black")
        self.assertEqual(img.size, (200, 60))

    def test_pymupdf_pdf_opening(self) -> None:
        pdfs = list(BRSR_DIR.glob("*.pdf"))
        self.assertGreaterEqual(len(pdfs), 1, "No BRSR PDFs found in data/brsr_pdfs")
        for pdf_path in pdfs:
            with self.subTest(pdf=pdf_path.name):
                with fitz.open(pdf_path) as doc:
                    self.assertGreater(doc.page_count, 0)

    def test_tesseract_ocr_integration(self) -> None:
        from dotenv import load_dotenv

        load_dotenv(ROOT_DIR / "backend" / ".env")
        tess_cmd = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
        if not tess_cmd:
            win_default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
            if win_default.exists():
                tess_cmd = str(win_default)
        if not tess_cmd or not Path(tess_cmd).exists():
            self.fail("tesseract executable not found via TESSERACT_CMD, PATH, or default install dir")
        pytesseract.pytesseract.tesseract_cmd = tess_cmd
        version = pytesseract.get_tesseract_version()
        self.assertIsNotNone(version)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            img = Image.new("RGB", (480, 120), color="white")
            draw = ImageDraw.Draw(img)
            font = ImageFont.load_default(size=36)
            draw.text((24, 36), "ESG GEO AUDITOR", fill="black", font=font)
            img.save(tmp_path)
            text = pytesseract.image_to_string(Image.open(tmp_path)).strip()
            self.assertIn("ESG GEO AUDITOR", text.upper())
        finally:
            if tmp_path.exists():
                tmp_path.unlink()


class TestPhase0DockerSandbox(unittest.TestCase):
    IMAGE = os.getenv("SANDBOX_IMAGE", "esg-geo-sandbox:latest")

    def _run_sandbox(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", "run", "--rm", "--network", "none", self.IMAGE, *cmd],
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_docker_sandbox_imports(self) -> None:
        res = self._run_sandbox(
            [
                "python",
                "-c",
                "import numpy, rasterio, shapely, pyproj, matplotlib; print('SANDBOX_OK')",
            ]
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("SANDBOX_OK", res.stdout)

    def test_docker_non_root_identity(self) -> None:
        res = self._run_sandbox(["id", "-un"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "nobody")

    def test_docker_writable_out_and_matplotlib(self) -> None:
        script = (
            "import os, matplotlib; matplotlib.use('Agg'); "
            "import matplotlib.pyplot as plt; "
            "open('/out/test.txt', 'w').write('ok'); "
            "plt.plot([0, 1], [0, 1]); plt.savefig('/out/plot.png'); "
            "print(os.path.getsize('/out/plot.png'))"
        )
        res = self._run_sandbox(["python", "-c", script])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertGreater(int(res.stdout.strip()), 0)
