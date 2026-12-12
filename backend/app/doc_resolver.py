from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any, Literal, Optional, Sequence

import fitz
from geopy.geocoders import Nominatim
import overpy
from PIL import Image
from pydantic import BaseModel, Field, field_validator
from pyproj import Geod, Transformer
import pytesseract
from shapely.geometry import Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform, unary_union

logger = logging.getLogger(__name__)

SOLAR_HECTARES_PER_MW = 1.8
DEFAULT_OCR_TEXT_THRESHOLD = 100
DEFAULT_HYBRID_OCR_MAX_NATIVE_CHARS = 600
DEFAULT_HYBRID_OCR_MIN_IMAGE_RATIO = 0.30
DEFAULT_OSM_MIN_AREA_RATIO = 0.05
DEFAULT_OSM_MAX_AREA_RATIO = 25.0
DEFAULT_OCR_DPI = 200
DEFAULT_KEYWORDS: tuple[str, ...] = (
    "afforestation",
    "plantation",
    "hectare",
    "hectares",
    "solar",
    "captive",
    "captive re",
    "re100",
    "renewable",
    "mw",
    "megawatt",
    "emission",
    "carbon",
    "tco2e",
    "scope 1",
    "scope 2",
    "principle 6",
    "brsr",
    "biodiversity",
    "forest",
    "restoration",
    "deforestation",
    "saplings",
    "trees planted",
    "green cover",
)

INDIAN_STATES: tuple[str, ...] = (
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
)

ClaimType = Literal[
    "afforestation",
    "deforestation_prevention",
    "captive_solar",
    "emission_reduction",
]
QuantitativeUnit = Literal["hectares", "MW", "trees", "tCO2e"]
AllocationGranularity = Literal["site_specific", "aggregated_unsplit"]
ExtractionMode = Literal["native_text", "ocr"]
RouteAction = Literal["GEOSPATIAL_VERIFICATION", "DOCUMENT_ONLY_CHECK"]
GeometryConfidence = Literal["exact_boundary", "osm_polygon", "buffered_centroid", "unresolved"]
ResolutionMethod = Literal["explicit_geojson", "osm_overpass", "nominatim_buffer", "none"]


class DocResolverError(RuntimeError):
    pass


class TesseractUnavailableError(DocResolverError):
    pass


class VerbatimQuoteError(ValueError):
    pass


class LocationResolutionError(RuntimeError):
    pass


class ExtractedClaim(BaseModel):
    claim_id: str
    company_name: str
    claim_type: ClaimType
    quantitative_value: float
    quantitative_unit: QuantitativeUnit
    estimated_hectares: Optional[float] = None
    estimated_hectares_is_heuristic: bool = False
    plantation_year: Optional[int] = None
    allocation_granularity: AllocationGranularity
    site_name: Optional[str] = None
    state: Optional[str] = None
    district: Optional[str] = None
    page_number: int = Field(ge=1)
    exact_verbatim_quote: str
    source_extraction_mode: ExtractionMode
    route_action: RouteAction

    @field_validator("company_name", "exact_verbatim_quote", "claim_id")
    @classmethod
    def _non_empty_str(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Field cannot be empty")
        return v.strip()

    @field_validator("quantitative_value")
    @classmethod
    def _finite_non_negative(cls, v: float) -> float:
        if not math.isfinite(v) or v < 0.0:
            raise ValueError(f"quantitative_value must be finite and non-negative: {v}")
        return float(v)

    @field_validator("estimated_hectares")
    @classmethod
    def _valid_est_ha(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if not math.isfinite(v) or v < 0.0:
            raise ValueError(f"estimated_hectares must be finite and non-negative: {v}")
        return float(v)

    @field_validator("plantation_year")
    @classmethod
    def _valid_year(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return None
        if v < 1900 or v > 2100:
            raise ValueError(f"plantation_year must be a plausible 4-digit year: {v}")
        return int(v)


class ExtractionResult(BaseModel):
    company_name: str
    source_pdf_filename: str
    total_page_count: int
    pages_scanned: int
    pages_pre_filtered: int
    ocr_page_count: int
    native_text_page_count: int
    accepted_claims: list[ExtractedClaim]
    rejected_claim_count: int
    rejection_diagnostics: list[str]
    extraction_mode: Literal[
        "offline_deterministic",
        "gemini_hybrid",
        "gemini_fallback_deterministic",
    ]
    processing_duration_ms: int


class GeometryResolution(BaseModel):
    geometry: Optional[dict[str, Any]] = None
    geometry_confidence: GeometryConfidence
    resolution_method: ResolutionMethod
    resolved_location_name: Optional[str] = None
    resolved_coordinates: Optional[tuple[float, float]] = None
    estimated_area_hectares: Optional[float] = None
    source_reference: Optional[str] = None
    diagnostics: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class PageContent:
    page_number: int
    text: str
    extraction_mode: ExtractionMode


def _resolve_tesseract_cmd() -> str:
    env_cmd = os.getenv("TESSERACT_CMD", "").strip()
    if env_cmd:
        if Path(env_cmd).exists():
            return env_cmd
        raise TesseractUnavailableError(f"TESSERACT_CMD points to missing executable: {env_cmd}")
    which_cmd = shutil.which("tesseract")
    if which_cmd:
        return which_cmd
    win_default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if win_default.exists():
        return str(win_default)
    raise TesseractUnavailableError("Tesseract OCR executable not found via TESSERACT_CMD, PATH, or default dir")


def ocr_page(page: fitz.Page, dpi: int = DEFAULT_OCR_DPI) -> str:
    tess_cmd = _resolve_tesseract_cmd()
    pytesseract.pytesseract.tesseract_cmd = tess_cmd
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    text = pytesseract.image_to_string(image, lang="eng")
    if not text or not text.strip():
        raise TesseractUnavailableError(f"OCR returned empty output for page {page.number + 1}")
    return text


def _page_image_coverage_ratio(page: fitz.Page) -> float:
    page_area = abs(page.rect)
    if page_area <= 0.0:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        bbox = info.get("bbox")
        if bbox:
            clipped = fitz.Rect(bbox) & page.rect
            if not clipped.is_empty:
                covered += abs(clipped)
    return min(covered / page_area, 1.0)


def extract_page_text(
    page: fitz.Page,
    ocr_enabled: bool = True,
    min_native_chars: int = DEFAULT_OCR_TEXT_THRESHOLD,
    ocr_dpi: int = DEFAULT_OCR_DPI,
    hybrid_max_native_chars: int = DEFAULT_HYBRID_OCR_MAX_NATIVE_CHARS,
    hybrid_min_image_ratio: float = DEFAULT_HYBRID_OCR_MIN_IMAGE_RATIO,
) -> PageContent:
    page_number = page.number + 1
    native_text = page.get_text("text") or ""
    stripped_len = len(native_text.strip())
    needs_full_ocr = stripped_len < min_native_chars
    needs_hybrid_ocr = (
        not needs_full_ocr
        and stripped_len < hybrid_max_native_chars
        and _page_image_coverage_ratio(page) >= hybrid_min_image_ratio
    )

    if not ocr_enabled or (not needs_full_ocr and not needs_hybrid_ocr):
        return PageContent(page_number=page_number, text=native_text, extraction_mode="native_text")

    if needs_hybrid_ocr:
        try:
            ocr_text = ocr_page(page, dpi=ocr_dpi)
            combined = f"{native_text.strip()}\n\n{ocr_text.strip()}".strip()
            return PageContent(page_number=page_number, text=combined, extraction_mode="ocr")
        except TesseractUnavailableError:
            return PageContent(page_number=page_number, text=native_text, extraction_mode="native_text")

    ocr_text = ocr_page(page, dpi=ocr_dpi)
    return PageContent(page_number=page_number, text=ocr_text, extraction_mode="ocr")


def extract_pdf_pages(
    pdf_path: str | Path,
    ocr_enabled: bool = True,
    min_native_chars: int = DEFAULT_OCR_TEXT_THRESHOLD,
    ocr_dpi: int = DEFAULT_OCR_DPI,
) -> tuple[int, list[PageContent]]:
    path = Path(pdf_path)
    if not path.exists():
        raise DocResolverError(f"PDF file not found: {path}")
    pages: list[PageContent] = []
    with fitz.open(path) as doc:
        total = doc.page_count
        for page in doc:
            pages.append(
                extract_page_text(
                    page,
                    ocr_enabled=ocr_enabled,
                    min_native_chars=min_native_chars,
                    ocr_dpi=ocr_dpi,
                )
            )
    return total, pages


def filter_relevant_pages(
    pages: Sequence[PageContent],
    keywords: Sequence[str] = DEFAULT_KEYWORDS,
    context_window: int = 0,
) -> list[PageContent]:
    lowered_kw = [k.lower() for k in keywords]
    matched_indices: set[int] = set()
    for idx, p in enumerate(pages):
        norm = " ".join(p.text.split()).lower()
        if any(kw in norm for kw in lowered_kw):
            for offset in range(-context_window, context_window + 1):
                target = idx + offset
                if 0 <= target < len(pages):
                    matched_indices.add(target)
    return [pages[i] for i in sorted(matched_indices)]


def validate_verbatim_quote(source_page_text: str, extracted_quote: str) -> bool:
    if not extracted_quote or not extracted_quote.strip():
        return False
    normalized_source = " ".join(source_page_text.split())
    normalized_quote = " ".join(extracted_quote.split())
    return normalized_quote in normalized_source


def classify_claim(text: str) -> Optional[ClaimType]:
    low = text.lower()
    if any(k in low for k in ("co2e", "tco2e", "ghg", "emission reduction", "emissions avoided", "carbon avoided", "greenhouse gas")):
        return "emission_reduction"
    if "solar" in low and any(k in low for k in ("captive", "capacity", "mw", "megawatt", "plant", "installation", "generation", "rooftop", "park")):
        return "captive_solar"
    if any(k in low for k in ("avoided deforestation", "deforestation prevention", "forest conservation", "protected forest")):
        return "deforestation_prevention"
    if any(k in low for k in ("afforestation", "plantation", "trees planted", "saplings", "forest restoration", "green cover")):
        if any(cur in low for cur in ("rs.", "inr", "crore", "lakh", "expenditure")) and not re.search(
            r"\b(?:hectares?|ha|trees|saplings)\b", low
        ):
            return None
        return "afforestation"
    return None


_QUANT_PATTERNS: list[tuple[re.Pattern[str], QuantitativeUnit]] = [
    (re.compile(r"\b([\d,]+(?:\.\d+)?)\s*(?:hectares?|ha)\b", re.IGNORECASE), "hectares"),
    (re.compile(r"\b([\d,]+(?:\.\d+)?)\s*(?:MW|megawatts?)\b", re.IGNORECASE), "MW"),
    (re.compile(r"\b([\d,]+(?:\.\d+)?)\s*(?:trees|saplings)\b", re.IGNORECASE), "trees"),
    (re.compile(r"\b([\d,]+(?:\.\d+)?)\s*(?:tCO2e|tonnes?\s+of\s+CO2\s*e(?:quivalent)?)\b", re.IGNORECASE), "tCO2e"),
]


_PROPOSED_RE = re.compile(
    r"\b(?:planned|plans?\s+to|proposed|target(?:ed|ing)?|aims?\s+to|will\s+(?:install|commission|plant)|pipeline|upcoming)\b",
    re.IGNORECASE,
)
_COMPLETED_RE = re.compile(
    r"\b(?:commissioned|installed|completed|planted|achieved|operational|restored|avoided|brought\s+under)\b",
    re.IGNORECASE,
)


def _is_proposed_only(text: str) -> bool:
    return bool(_PROPOSED_RE.search(text)) and not bool(_COMPLETED_RE.search(text))


def extract_quantitative_value(text: str) -> Optional[tuple[float, QuantitativeUnit]]:
    if _PROPOSED_RE.search(text) and _COMPLETED_RE.search(text):
        clauses = re.split(r"[,;]|\b(?:while|whereas|and|but)\b", text, flags=re.IGNORECASE)
        for clause in clauses:
            if _COMPLETED_RE.search(clause) and not _PROPOSED_RE.search(clause):
                for pat, unit in _QUANT_PATTERNS:
                    cm = pat.search(clause)
                    if cm:
                        try:
                            cval = float(cm.group(1).replace(",", ""))
                            if math.isfinite(cval) and cval >= 0.0:
                                return cval, unit
                        except ValueError:
                            pass

    for pat, unit in _QUANT_PATTERNS:
        m = pat.search(text)
        if m:
            raw_num = m.group(1).replace(",", "")
            try:
                val = float(raw_num)
            except ValueError:
                continue
            if math.isfinite(val) and val >= 0.0:
                return val, unit
    return None


def _extract_plantation_year(text: str) -> Optional[int]:
    fy_match = re.search(r"\bFY\s*(20\d{2})\s*[-–]\s*\d{2,4}\b", text, re.IGNORECASE)
    if fy_match:
        return int(fy_match.group(1))
    yr_match = re.search(
        r"\b(?:initiated|planted|started|commissioned|established|during|in)\s+(?:the\s+year\s+)?(20\d{2}|19\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if yr_match:
        return int(yr_match.group(1))
    return None


def _extract_location_hints(text: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    state: Optional[str] = None
    for st in INDIAN_STATES:
        if re.search(rf"\b{re.escape(st)}\b", text, re.IGNORECASE):
            state = st
            break

    district: Optional[str] = None
    dist_m = re.search(r"\b([A-Z][a-zA-Z]+)\s+district\b", text)
    if dist_m:
        district = dist_m.group(1)

    site_name: Optional[str] = None
    site_m = re.search(
        r"\b(?:at|near|in)\s+([A-Z][A-Za-z0-9\-\s]{2,40}?(?:Solar Park|Plant|Forest|Division|Estate|Unit|Project|Refinery|Station))\b",
        text,
    )
    if site_m:
        site_name = " ".join(site_m.group(1).split())

    return site_name, state, district


def _determine_granularity(text: str, site_name: Optional[str]) -> AllocationGranularity:
    low = text.lower()
    if any(k in low for k in ("across india", "pan-india", "various locations", "multiple sites", "group-wide", "total")):
        if site_name is None:
            return "aggregated_unsplit"
    if site_name is not None:
        return "site_specific"
    return "aggregated_unsplit"


def extract_claims_deterministic(
    pages: Sequence[PageContent],
    company_name: str,
    solar_hectares_per_mw: float = SOLAR_HECTARES_PER_MW,
) -> tuple[list[ExtractedClaim], list[str]]:
    claims: list[ExtractedClaim] = []
    rejections: list[str] = []
    counter = 0

    for page in pages:
        sentences = re.split(r"(?<=[.!?])\s+|\n{2,}", page.text)
        for sent in sentences:
            quote = sent.strip()
            if len(quote) < 15:
                continue
            ctype = classify_claim(quote)
            if ctype is None:
                continue
            if _is_proposed_only(quote):
                rejections.append(f"REJECTED_PROPOSED_TARGET: p.{page.page_number} unexecuted future/planned target")
                continue
            quant = extract_quantitative_value(quote)
            if quant is None:
                continue
            val, unit = quant
            if not validate_verbatim_quote(page.text, quote):
                rejections.append(f"REJECTED_QUOTE: p.{page.page_number} failed verbatim check")
                continue

            est_ha: Optional[float] = None
            is_heuristic = False
            if ctype == "captive_solar" and unit == "MW":
                est_ha = round(val * solar_hectares_per_mw, 4)
                is_heuristic = True
            elif unit == "hectares":
                est_ha = val

            site_name, state, district = _extract_location_hints(quote)
            granularity = _determine_granularity(quote, site_name)
            year = _extract_plantation_year(quote)
            route: RouteAction = "DOCUMENT_ONLY_CHECK" if ctype == "emission_reduction" else "GEOSPATIAL_VERIFICATION"

            counter += 1
            claims.append(
                ExtractedClaim(
                    claim_id=f"{company_name[:6].upper().replace(' ', '')}-P{page.page_number}-{counter:03d}",
                    company_name=company_name,
                    claim_type=ctype,
                    quantitative_value=val,
                    quantitative_unit=unit,
                    estimated_hectares=est_ha,
                    estimated_hectares_is_heuristic=is_heuristic,
                    plantation_year=year,
                    allocation_granularity=granularity,
                    site_name=site_name,
                    state=state,
                    district=district,
                    page_number=page.page_number,
                    exact_verbatim_quote=quote,
                    source_extraction_mode=page.extraction_mode,
                    route_action=route,
                )
            )
    return claims, rejections


def extract_claims_with_gemini(
    pages: Sequence[PageContent],
    company_name: str,
    solar_hectares_per_mw: float = SOLAR_HECTARES_PER_MW,
    max_retries: int = 2,
) -> tuple[list[ExtractedClaim], list[str], bool]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return [], [], False

    try:
        from langchain_google_genai import ChatGoogleGenerativeAI
    except Exception as exc:
        logger.warning("langchain_google_genai unavailable: %s", exc)
        return [], [f"Gemini import failed: {exc}"], False

    llm = ChatGoogleGenerativeAI(model="gemini-1.5-flash", google_api_key=api_key, temperature=0.0)
    claims: list[ExtractedClaim] = []
    rejections: list[str] = []
    counter = 0

    for page in pages[:15]:
        prompt = (
            f"Extract quantified environmental claims for {company_name} from page {page.page_number} below. "
            "Return ONLY a JSON array of objects with keys: claim_type (afforestation|deforestation_prevention|captive_solar|emission_reduction), "
            "quantitative_value (number), quantitative_unit (hectares|MW|trees|tCO2e), plantation_year (int or null), "
            "allocation_granularity (site_specific|aggregated_unsplit), site_name (str or null), state (str or null), "
            "district (str or null), exact_verbatim_quote (exact substring from text).\n\n"
            f"TEXT:\n{page.text[:6000]}"
        )
        raw_content: Optional[str] = None
        for _ in range(max_retries):
            try:
                resp = llm.invoke(prompt)
                raw_content = str(getattr(resp, "content", resp))
                break
            except Exception as exc:
                logger.warning("Gemini invocation failed on p.%d: %s", page.page_number, exc)
        if not raw_content:
            return [], rejections, False

        cleaned = raw_content.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            items = json.loads(cleaned)
            if not isinstance(items, list):
                raise ValueError("Expected JSON array")
        except Exception as exc:
            rejections.append(f"REJECTED_JSON: p.{page.page_number} malformed JSON ({exc})")
            continue

        for item in items:
            if not isinstance(item, dict):
                rejections.append(f"REJECTED_SCHEMA: p.{page.page_number} non-dict item")
                continue
            quote = str(item.get("exact_verbatim_quote") or "")
            if not validate_verbatim_quote(page.text, quote):
                rejections.append(f"REJECTED_QUOTE: p.{page.page_number} Gemini quote not verbatim")
                continue
            try:
                ctype = item["claim_type"]
                unit = item["quantitative_unit"]
                val = float(item["quantitative_value"])
                est_ha = round(val * solar_hectares_per_mw, 4) if (ctype == "captive_solar" and unit == "MW") else (val if unit == "hectares" else None)
                route: RouteAction = "DOCUMENT_ONLY_CHECK" if ctype == "emission_reduction" else "GEOSPATIAL_VERIFICATION"
                counter += 1
                claims.append(
                    ExtractedClaim(
                        claim_id=f"{company_name[:6].upper().replace(' ', '')}-G{page.page_number}-{counter:03d}",
                        company_name=company_name,
                        claim_type=ctype,
                        quantitative_value=val,
                        quantitative_unit=unit,
                        estimated_hectares=est_ha,
                        estimated_hectares_is_heuristic=(ctype == "captive_solar" and unit == "MW"),
                        plantation_year=item.get("plantation_year"),
                        allocation_granularity=item.get("allocation_granularity", "aggregated_unsplit"),
                        site_name=item.get("site_name"),
                        state=item.get("state"),
                        district=item.get("district"),
                        page_number=page.page_number,
                        exact_verbatim_quote=quote,
                        source_extraction_mode=page.extraction_mode,
                        route_action=route,
                    )
                )
            except Exception as exc:
                rejections.append(f"REJECTED_SCHEMA: p.{page.page_number} invalid claim ({exc})")

    return claims, rejections, True


def extract_claims_from_pdf(
    pdf_path: str | Path,
    company_name: str,
    use_gemini: bool = True,
    ocr_enabled: bool = True,
    keywords: Sequence[str] = DEFAULT_KEYWORDS,
    solar_hectares_per_mw: float = SOLAR_HECTARES_PER_MW,
) -> ExtractionResult:
    t0 = time.perf_counter()
    path = Path(pdf_path)
    total_pages, all_pages = extract_pdf_pages(path, ocr_enabled=ocr_enabled)
    relevant_pages = filter_relevant_pages(all_pages, keywords=keywords)

    ocr_count = sum(1 for p in all_pages if p.extraction_mode == "ocr")
    native_count = sum(1 for p in all_pages if p.extraction_mode == "native_text")

    mode: Literal["offline_deterministic", "gemini_hybrid", "gemini_fallback_deterministic"] = "offline_deterministic"
    accepted: list[ExtractedClaim] = []
    rejections: list[str] = []

    gemini_key_present = bool(os.getenv("GEMINI_API_KEY", "").strip())
    if use_gemini and gemini_key_present:
        g_claims, g_rej, g_ok = extract_claims_with_gemini(
            relevant_pages, company_name=company_name, solar_hectares_per_mw=solar_hectares_per_mw
        )
        rejections.extend(g_rej)
        if g_ok and g_claims:
            accepted = g_claims
            mode = "gemini_hybrid"
        else:
            d_claims, d_rej = extract_claims_deterministic(
                relevant_pages, company_name=company_name, solar_hectares_per_mw=solar_hectares_per_mw
            )
            accepted = d_claims
            rejections.extend(d_rej)
            mode = "gemini_fallback_deterministic"
    else:
        accepted, rejections = extract_claims_deterministic(
            relevant_pages, company_name=company_name, solar_hectares_per_mw=solar_hectares_per_mw
        )

    duration_ms = int((time.perf_counter() - t0) * 1000)
    return ExtractionResult(
        company_name=company_name,
        source_pdf_filename=path.name,
        total_page_count=total_pages,
        pages_scanned=len(all_pages),
        pages_pre_filtered=len(relevant_pages),
        ocr_page_count=ocr_count,
        native_text_page_count=native_count,
        accepted_claims=accepted,
        rejected_claim_count=len(rejections),
        rejection_diagnostics=rejections,
        extraction_mode=mode,
        processing_duration_ms=duration_ms,
    )


def _geodesic_area_ha(geom: BaseGeometry) -> float:
    geod = Geod(ellps="WGS84")
    area_m2, _ = geod.geometry_area_perimeter(geom)
    return round(abs(area_m2) / 10000.0, 4)


def resolve_explicit_geojson(geojson_path: str | Path) -> GeometryResolution:
    path = Path(geojson_path)
    if not path.exists():
        raise LocationResolutionError(f"Explicit GeoJSON file not found: {path}")
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise LocationResolutionError(f"Invalid GeoJSON JSON in {path}: {exc}") from exc

    obj_type = obj.get("type")
    if obj_type == "FeatureCollection":
        features = obj.get("features") or []
        if not features:
            raise LocationResolutionError("FeatureCollection is empty")
        geoms = [shape(f["geometry"]) for f in features if f.get("geometry")]
        geom = unary_union(geoms)
    elif obj_type == "Feature":
        geom = shape(obj["geometry"])
    elif obj_type in ("Polygon", "MultiPolygon"):
        geom = shape(obj)
    else:
        raise LocationResolutionError(f"Explicit GeoJSON must be Polygon/MultiPolygon, got {obj_type}")

    if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty or not geom.is_valid or geom.area <= 0.0:
        raise LocationResolutionError("Explicit GeoJSON geometry is not a valid non-empty polygon")

    centroid = geom.centroid
    return GeometryResolution(
        geometry=mapping(geom),
        geometry_confidence="exact_boundary",
        resolution_method="explicit_geojson",
        resolved_location_name=path.stem,
        resolved_coordinates=(round(centroid.x, 6), round(centroid.y, 6)),
        estimated_area_hectares=_geodesic_area_ha(geom),
        source_reference=str(path),
        diagnostics=["Resolved via Tier 1 explicit GeoJSON polygon."],
    )


def resolve_osm_polygon(
    claim: ExtractedClaim,
    timeout_sec: int = 20,
    min_area_ratio: float = DEFAULT_OSM_MIN_AREA_RATIO,
    max_area_ratio: float = DEFAULT_OSM_MAX_AREA_RATIO,
) -> Optional[GeometryResolution]:
    if not claim.site_name:
        return None

    if claim.claim_type == "captive_solar":
        tag_filter = 'way["power"="plant"]["plant:source"="solar"]'
    else:
        tag_filter = 'way["landuse"="forest"]'

    area_clause = f'area["name"="{claim.state}"]->.searchArea;' if claim.state else ""
    scope = "(area.searchArea)" if area_clause else ""
    query = (
        f"[out:json][timeout:{timeout_sec}];"
        f"{area_clause}"
        f'({tag_filter}["name"~"{claim.site_name}",i]{scope};);'
        f"out body geom;"
    )

    try:
        api = overpy.Overpass()
        res = api.query(query)
    except Exception as exc:
        logger.warning("Overpass lookup failed for %s: %s", claim.site_name, exc)
        return None

    for way in getattr(res, "ways", []):
        coords = [(float(n.lon), float(n.lat)) for n in way.nodes]
        if len(coords) < 4 or coords[0] != coords[-1]:
            continue
        poly = Polygon(coords)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or not poly.is_valid or poly.area <= 0.0:
            continue
        poly_ha = _geodesic_area_ha(poly)
        if claim.estimated_hectares is not None and claim.estimated_hectares > 0.0:
            ratio = poly_ha / claim.estimated_hectares
            if ratio < min_area_ratio or ratio > max_area_ratio:
                logger.warning(
                    "Rejecting OSM way/%s for %s: area %.2f ha vs claimed %.2f ha (ratio=%.2f outside [%.2f, %.2f])",
                    way.id,
                    claim.site_name,
                    poly_ha,
                    claim.estimated_hectares,
                    ratio,
                    min_area_ratio,
                    max_area_ratio,
                )
                continue
        c = poly.centroid
        return GeometryResolution(
            geometry=mapping(poly),
            geometry_confidence="osm_polygon",
            resolution_method="osm_overpass",
            resolved_location_name=str(way.tags.get("name", claim.site_name)),
            resolved_coordinates=(round(c.x, 6), round(c.y, 6)),
            estimated_area_hectares=poly_ha,
            source_reference=f"osm:way/{way.id}",
            diagnostics=[f"Resolved via Tier 2 OpenStreetMap Overpass polygon ({poly_ha:.2f} ha)."],
        )
    return None


def resolve_nominatim_buffer(claim: ExtractedClaim, timeout_sec: int = 10) -> GeometryResolution:
    if not claim.site_name or not claim.site_name.strip():
        return GeometryResolution(
            geometry=None,
            geometry_confidence="unresolved",
            resolution_method="none",
            diagnostics=["Missing site_name; cannot geocode."],
        )

    parts = [p for p in (claim.site_name, claim.district, claim.state, "India") if p]
    query_str = ", ".join(parts)
    geolocator = Nominatim(user_agent="esg-geo-auditor/1.0", timeout=timeout_sec)

    try:
        results = geolocator.geocode(query_str, exactly_one=False, limit=5)
    except Exception as exc:
        return GeometryResolution(
            geometry=None,
            geometry_confidence="unresolved",
            resolution_method="none",
            diagnostics=[f"Nominatim geocoding failed: {exc}"],
        )

    if not results:
        return GeometryResolution(
            geometry=None,
            geometry_confidence="unresolved",
            resolution_method="none",
            diagnostics=[f"No Nominatim candidates found for {query_str!r}."],
        )

    if len(results) > 1:
        distinct_states = {str(getattr(r, "address", "")).split(",")[-2].strip() for r in results if "," in str(getattr(r, "address", ""))}
        if len(distinct_states) > 1 and not claim.state:
            return GeometryResolution(
                geometry=None,
                geometry_confidence="unresolved",
                resolution_method="none",
                diagnostics=[f"Ambiguous Nominatim candidates ({len(results)}) across states for {query_str!r}."],
            )

    chosen = results[0]
    lat = float(chosen.latitude)
    lon = float(chosen.longitude)
    est_ha = float(claim.estimated_hectares or 0.0)
    radius_m = max(1500.0, math.sqrt(est_ha * 10000.0 / math.pi))

    aeqd_proj = f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs"
    to_wgs84 = Transformer.from_crs(aeqd_proj, "EPSG:4326", always_xy=True)
    circle_local = Polygon([(radius_m * math.cos(a), radius_m * math.sin(a)) for a in [i * 2.0 * math.pi / 64.0 for i in range(64)]])
    circle_wgs84 = shapely_transform(to_wgs84.transform, circle_local)

    return GeometryResolution(
        geometry=mapping(circle_wgs84),
        geometry_confidence="buffered_centroid",
        resolution_method="nominatim_buffer",
        resolved_location_name=str(getattr(chosen, "address", query_str)),
        resolved_coordinates=(round(lon, 6), round(lat, 6)),
        estimated_area_hectares=_geodesic_area_ha(circle_wgs84),
        source_reference=f"nominatim:{query_str}",
        diagnostics=[f"Resolved via Tier 3 Nominatim buffered centroid (radius_m={radius_m:.1f}m)."],
    )


def resolve_claim_geometry(
    claim: ExtractedClaim,
    explicit_geojson_path: Optional[str | Path] = None,
    allow_network: bool = True,
) -> GeometryResolution:
    if explicit_geojson_path is not None:
        return resolve_explicit_geojson(explicit_geojson_path)

    if not allow_network:
        return GeometryResolution(
            geometry=None,
            geometry_confidence="unresolved",
            resolution_method="none",
            diagnostics=["Network disabled (allow_network=False); external location lookup skipped."],
        )

    osm_res = resolve_osm_polygon(claim)
    if osm_res is not None:
        return osm_res

    return resolve_nominatim_buffer(claim)


def to_verdict_input(
    claim: ExtractedClaim,
    resolution: GeometryResolution,
    spectral_metrics: dict[str, Any],
    osm_solar_overlap: bool | Literal["UNKNOWN"] = "UNKNOWN",
    analysis_date: Optional[date] = None,
    ground_truth_verified: bool = True,
):
    from app.verdict_engine import VerdictInput

    ref_date = analysis_date or date.today()
    age_months: Optional[int] = None
    if claim.plantation_year is not None:
        age_months = max(0, (ref_date.year - claim.plantation_year) * 12 + (ref_date.month - 1))

    v_claim_type: Literal["afforestation", "captive_solar"] = (
        "captive_solar" if claim.claim_type == "captive_solar" else "afforestation"
    )
    v_geo_conf: Literal["exact_boundary", "buffered_centroid", "unknown"] = (
        "exact_boundary"
        if resolution.geometry_confidence in ("exact_boundary", "osm_polygon")
        else ("buffered_centroid" if resolution.geometry_confidence == "buffered_centroid" else "unknown")
    )

    return VerdictInput(
        claim_id=claim.claim_id,
        claim_type=v_claim_type,
        claimed_area_ha=claim.estimated_hectares,
        claim_age_months=age_months,
        geometry_confidence=v_geo_conf,
        allocation_granularity=claim.allocation_granularity,
        t1_mean_ndvi=spectral_metrics.get("t1_mean_ndvi"),
        t2_mean_ndvi=spectral_metrics.get("t2_mean_ndvi"),
        delta_ndvi=spectral_metrics.get("delta_ndvi"),
        t1_vegetation_area_ha=spectral_metrics.get("t1_vegetation_area_ha"),
        t2_vegetation_area_ha=spectral_metrics.get("t2_vegetation_area_ha"),
        vegetation_gain_ha=spectral_metrics.get("vegetation_gain_ha"),
        vegetation_loss_ha=spectral_metrics.get("vegetation_loss_ha"),
        t2_solar_candidate_area_ha=spectral_metrics.get("t2_solar_candidate_area_ha"),
        clear_pixel_coverage_pct=spectral_metrics.get("clear_pixel_coverage_pct"),
        temporal_pair_complete=True,
        osm_solar_overlap=osm_solar_overlap,
        ground_truth_verified=ground_truth_verified,
    )
