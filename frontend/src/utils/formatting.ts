export function formatMetric(val: number | null | undefined, digits = 2, unit = ""): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "N/A";
  }
  const formatted = val.toFixed(digits);
  return unit ? `${formatted} ${unit}` : formatted;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "N/A";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export function truncateHash(hash: string | null | undefined, chars = 12): string {
  if (!hash) return "Unavailable";
  if (hash.length <= chars * 2 + 3) return hash;
  return `${hash.slice(0, chars)}…${hash.slice(-chars)}`;
}

const RULE_DESCRIPTIONS: Record<string, string> = {
  RULE_A_BUFFERED_CENTROID: "Buffered centroid cannot serve as an exact site boundary.",
  RULE_B_EARLY_STAGE_AFFORESTATION: "Afforestation claim < 18 months old with near-zero NDVI delta; placed in early-stage monitoring.",
  RULE_C_AGGREGATED_UNSPLIT: "Aggregated corporate disclosure; site-level hectare ratio penalty skipped.",
  RULE_D_CAPTIVE_SOLAR_NO_OSM_CAP: "Explicit OSM solar overlap is false; VERIFIED verdict capped at PARTIAL_DISCREPANCY_REVIEW.",
  RULE_E_PHENOLOGY_DOY_SKEW: "Inter-annual day-of-year skew (>35 days) risks seasonal/monsoon phenology bias; VERIFIED verdict capped.",
  GATE_MISSING_OR_INVALID_METRICS: "Missing, NaN, or incomplete satellite temporal pair metrics.",
  GATE_INSUFFICIENT_CLEAR_COVERAGE: "Clear-sky pixel coverage fell below minimum threshold.",
  GATE_MISSING_GEOMETRY_CONFIDENCE: "Geometry confidence is missing or unknown.",
  GATE_MISSING_ALLOCATION_GRANULARITY: "Allocation granularity is missing or unknown.",
  GATE_UNVERIFIED_GROUND_TRUTH: "Synthetic or unverified benchmark geometry requires manual review.",
};

export function describeRuleCode(code: string): string {
  return RULE_DESCRIPTIONS[code] ?? code;
}
