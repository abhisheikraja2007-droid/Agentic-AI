# ESG Geo Auditor

An autonomous ESG geospatial auditing platform combining satellite imagery analysis, BRSR (Business Responsibility and Sustainability Reporting) document extraction, OpenStreetMap verification, LangGraph orchestration, FastAPI services, and a React + TypeScript + MapLibre GL frontend, with isolated Docker execution for geospatial workloads.

---

## Phase 0 Status Summary (`PARTIAL`)

Phase 0 established the monorepo scaffolding, Python 3.11 environment, frontend build, secret protection, benchmark GeoJSON datasets, and authentic BRSR filings. Two host-level dependencies (Docker Desktop Linux Engine daemon and Tesseract OCR binary) remain blocked in the non-interactive setup environment and require interactive startup/installation.

### What Has Been Done

1. **Monorepo Scaffolding**
   - `backend/app/`: Core module skeletons (`api.py`, `geo_stager.py`, `sandbox_runner.py`, `verdict_engine.py`, `doc_resolver.py`, `orchestrator.py`) with a working FastAPI `/health` endpoint.
   - `backend/sandbox/Dockerfile.sandbox`: Hardened non-root (`USER nobody`) Python 3.11-slim sandbox image specification with `numpy`, `rasterio`, `shapely`, `pyproj`, and `matplotlib`.
   - `backend/tests/test_phase0.py`: Verification suite covering environment, imports, GeoJSON validity, PyMuPDF, Pillow, FastAPI, Tesseract OCR, and Docker sandbox checks (6/10 passing; 4 failing on host Docker/Tesseract availability).
   - `frontend/`: React `^19.3.1` + TypeScript `~7.0.2` + Vite `^8.4.0` application with `maplibre-gl` (`^6.22.0`) and `lucide-react` (`^1.89.0`). Production build (`tsc -b && vite build`) and local dev server (`HTTP 200`) verified.
   - `data/`: Benchmark GeoJSONs, staging directory (`.gitkeep`), and BRSR PDF storage (ignored in Git).

2. **Python 3.11 Environment (`backend/.venv`)**
   - Created with `Python 3.11.9` and populated with all 20 pinned dependencies in `backend/requirements.txt`, plus `dask==2024.12.1` constrained to resolve an `odc-stac==0.3.10` `ImportError` (`dask.base.quote`) present in `dask==2026.11.0`.
   - `pip check` passes (`No broken requirements found.`) and all 20 module imports succeed.
   - Read-only Microsoft Planetary Computer STAC connectivity verified (`sentinel-2-l2a` catalog search + SAS-signed asset URLs).

3. **Security & Reproducibility**
   - `backend/.env.example` committed with empty `GEMINI_API_KEY=`.
   - `.gitignore` verified with `git check-ignore` to exclude `.env`, `.venv/`, `*.db`, `data/staging/*` (except `.gitkeep`), `data/brsr_pdfs/*.pdf`, `node_modules/`, and `frontend/dist/`.

4. **Ground-Truth Benchmark GeoJSONs (`data/benchmark_geojson/`)**
   - `bhadla_solar.geojson`: Commissioned solar park AOI in Rajasthan (`EPSG:4326`, `8.209 km²`, valid & closed).
   - `odisha_forest_test.geojson`: Regional vegetation/monsoon test polygon in Odisha for `2025-07-20` (`EPSG:4326`, `10.363 km²`, labeled `synthetic_regional_test_polygon`).
   - `mgrs_seam_test.geojson`: ~10 km × 10 km seam benchmark straddling `78.000°E` between UTM Zone 43N (`EPSG:32643`, MGRS `43Q`) and UTM Zone 44N (`EPSG:32644`, MGRS `44Q`) (`EPSG:4326`, `102.150 km²`).

5. **BRSR Ground-Truth PDFs (`data/brsr_pdfs/`, Git-ignored)**
   - **ITC Limited (FY 2024–25)**: `ITC_Report_and_Accounts_2025.pdf` (412 pages, 411 text-extractable, 22.79 MB, SHA-256 `2a51bc137e460a2549785e784465e6fe1aa7bcd2ca1077d6e2d2465efdd27acc`).
   - **Tata Power (FY 2024–25)**: `Tata_Power_Integrated_Annual_Report_2024_25.pdf` (617 pages, 617 text-extractable, 31.47 MB, SHA-256 `47b493d7772d8400605c425337a2bee539a3be0798fecc831b560cddd7987fc8`).
   - **NTPC Limited (FY 2024–25)**: Blocked by Radware Bot Manager on `ntpc.co.in`; download manually from the official NTPC annual reports portal if needed.

---

## Remaining Host Blockers

1. **Docker Desktop Linux Engine:** Start Docker Desktop interactively, then build and test the sandbox:
   ```powershell
   docker build -t esg-geo-sandbox:latest -f backend/sandbox/Dockerfile.sandbox backend/sandbox
   docker run --rm --network none esg-geo-sandbox:latest python -c "import numpy, rasterio, shapely, pyproj, matplotlib; print('SANDBOX_OK')"
   ```
2. **Tesseract OCR:** Install interactively on Windows and ensure it is on `PATH`:
   ```powershell
   winget install --id UB-Mannheim.TesseractOCR
   ```
3. **API Key:** Populate `GEMINI_API_KEY` in `backend/.env` before running Phase 1+ LLM workflows.

---

## Quick Verification

```powershell
# Backend tests
backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v

# Frontend build
cd frontend
npm run build
```
