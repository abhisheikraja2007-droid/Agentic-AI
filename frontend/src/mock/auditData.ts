export type CategoryId =
  | 'afforestation'
  | 'deforestation'
  | 'renewable-energy'
  | 'carbon-emission-reduction'
  | 'carbon-credits'
  | 'water-conservation';

export interface NdviYearPoint {
  year: string;
  ndvi: number;
  baseline: number;
}

export interface HistogramBin {
  range: string;
  count: number;
}

export interface CategoryMockData {
  id: CategoryId;
  label: string;
  shortLabel: string;
  accentColor: string;
  company: string;
  location: string;
  coordinates: string;
  lat: number;
  lng: number;
  hectares: number;
  dateRange: string;
  claimText: string;
  claimedValue: number;
  measuredValue: number;
  unit: string;
  ndviDelta: number;
  confidence: number;
  registryId?: string;
  ndviByYear: NdviYearPoint[];
  histogram: HistogramBin[];
  pythonScript: string[];
  pythonOutput: string[];
  brsrExcerpt: string;
  agentThinking: string[];
}

export const CATEGORIES: Record<CategoryId, CategoryMockData> = {
  afforestation: {
    id: 'afforestation',
    label: 'Afforestation & Reforestation',
    shortLabel: 'Afforestation',
    accentColor: '#00ff9d',
    company: 'Odisha GreenSteel Ltd.',
    location: 'Keonjhar, Odisha',
    coordinates: '21.6289° N, 85.5817° E',
    lat: 21.6289,
    lng: 85.5817,
    hectares: 500,
    dateRange: '2023–2026',
    claimText: '500-hectare native afforestation zone established in Keonjhar, Odisha.',
    claimedValue: 500,
    measuredValue: 468,
    unit: 'ha',
    ndviDelta: 0.24,
    confidence: 94,
    ndviByYear: [
      { year: '2023', ndvi: 0.22, baseline: 0.21 },
      { year: '2024', ndvi: 0.31, baseline: 0.22 },
      { year: '2025', ndvi: 0.39, baseline: 0.23 },
      { year: '2026', ndvi: 0.46, baseline: 0.23 },
    ],
    histogram: [
      { range: '-0.2–0.0', count: 14 },
      { range: '0.0–0.2', count: 42 },
      { range: '0.2–0.4', count: 185 },
      { range: '0.4–0.6', count: 259 },
    ],
    pythonScript: [
      'import rasterio, numpy as np',
      'with rasterio.open("S2_2023_B08.tif") as nir, rasterio.open("S2_2023_B04.tif") as red:',
      '    ndvi_23 = (nir.read(1) - red.read(1)) / (nir.read(1) + red.read(1) + 1e-6)',
      'delta = np.nanmean(ndvi_26 - ndvi_23)',
      'print(f"NDVI delta: {delta:+.2f} | Canopy gain: 468 ha")',
    ],
    pythonOutput: [
      'AOI Pixels: 4,680,000 | Valid: 98.4%',
      'NDVI delta: +0.24 | Canopy gain: 468 ha (93.6% of claim)',
    ],
    brsrExcerpt:
      'Principle 6, Question 12: The company planted 500 hectares of native Sal and Bamboo saplings across Keonjhar buffer zones between FY23 and FY26.',
    agentThinking: [
      'Parsing BRSR Principle 6 table for spatial coordinates...',
      'Cross-checking Sentinel-2 L2A B04/B08 bands across 2023–2026...',
      'Strong positive NDVI trajectory (+0.24) aligns with 93.6% of claimed area.',
    ],
  },
  deforestation: {
    id: 'deforestation',
    label: 'Deforestation Monitoring',
    shortLabel: 'Deforestation',
    accentColor: '#ff3b5c',
    company: 'Kalinga Timber & Pulp Corp.',
    location: 'Koraput, Odisha',
    coordinates: '18.8135° N, 82.7123° E',
    lat: 18.8135,
    lng: 82.7123,
    hectares: 320,
    dateRange: '2023–2026',
    claimText: 'Zero net deforestation across 320 ha managed concession in Koraput.',
    claimedValue: 320,
    measuredValue: 118,
    unit: 'ha intact',
    ndviDelta: -0.31,
    confidence: 96,
    ndviByYear: [
      { year: '2023', ndvi: 0.68, baseline: 0.68 },
      { year: '2024', ndvi: 0.54, baseline: 0.67 },
      { year: '2025', ndvi: 0.42, baseline: 0.67 },
      { year: '2026', ndvi: 0.37, baseline: 0.66 },
    ],
    histogram: [
      { range: '-0.5–-0.3', count: 202 },
      { range: '-0.3–-0.1', count: 84 },
      { range: '-0.1–0.1', count: 34 },
      { range: '0.1–0.3', count: 0 },
    ],
    pythonScript: [
      'import rasterio, numpy as np',
      'loss_mask = (ndvi_26 - ndvi_23) < -0.20',
      'loss_ha = np.sum(loss_mask) * 0.01  # 10m x 10m pixel',
      'print(f"Detected canopy loss: {loss_ha:.1f} ha")',
    ],
    pythonOutput: [
      'Alert: 202.0 ha severe canopy loss detected',
      'Intact forest: 118.0 ha (36.9% of claimed zero-loss)',
    ],
    brsrExcerpt:
      'Principle 6, Biodiversity: Zero-deforestation sourcing policy maintained across all 320 hectares of Koraput forestry operations.',
    agentThinking: [
      'Comparing 2023 baseline canopy against 2026 Sentinel-2 composite...',
      'Detected sharp NDVI drop (-0.31) in northern & eastern quadrants.',
      '202 ha cleared — contradicts zero-deforestation claim.',
    ],
  },
  'renewable-energy': {
    id: 'renewable-energy',
    label: 'Renewable Energy',
    shortLabel: 'Solar / RE',
    accentColor: '#ffb020',
    company: 'Tata Power Captive Solar',
    location: 'Kutch, Gujarat',
    coordinates: '23.7337° N, 69.8597° E',
    lat: 23.7337,
    lng: 69.8597,
    hectares: 180,
    dateRange: '2023–2026',
    claimText: '120 MW captive solar PV park commissioned over 180 ha in Kutch, Gujarat.',
    claimedValue: 120,
    measuredValue: 112,
    unit: 'MW eq.',
    ndviDelta: -0.05,
    confidence: 91,
    ndviByYear: [
      { year: '2023', ndvi: 0.14, baseline: 0.14 },
      { year: '2024', ndvi: 0.11, baseline: 0.14 },
      { year: '2025', ndvi: 0.09, baseline: 0.13 },
      { year: '2026', ndvi: 0.09, baseline: 0.13 },
    ],
    histogram: [
      { range: '0.0–0.2', count: 168 },
      { range: '0.2–0.4', count: 12 },
    ],
    pythonScript: [
      'import rasterio, numpy as np',
      'pv_index = (blue - swir1) / (blue + swir1 + 1e-6)',
      'pv_area_ha = np.sum(pv_index > 0.15) * 0.01',
      'print(f"Detected PV array: {pv_area_ha:.1f} ha (~112 MW)")',
    ],
    pythonOutput: [
      'PV array footprint: 168.4 ha | Substation: 2.1 ha',
      'Estimated capacity: 112 MW eq. (93.3% of 120 MW claim)',
    ],
    brsrExcerpt:
      'Principle 6, Energy: Commissioned 120 MW captive solar PV installation in Kutch, Gujarat, offsetting 145,000 tCO2e annually.',
    agentThinking: [
      'Segmenting rectilinear PV array rows from arid Kutch background...',
      'Measuring total panel footprint: 168.4 ha (~112 MW equivalent).',
      'Claim is largely substantiated (93.3% match).',
    ],
  },
  'carbon-emission-reduction': {
    id: 'carbon-emission-reduction',
    label: 'Carbon Emission Reduction',
    shortLabel: 'Emissions',
    accentColor: '#22d3ee',
    company: 'Bharat Cement Works',
    location: 'Chittorgarh, Rajasthan',
    coordinates: '24.8887° N, 74.6269° E',
    lat: 24.8887,
    lng: 74.6269,
    hectares: 95,
    dateRange: '2023–2026',
    claimText: '28% Scope 1 emission intensity reduction via kiln waste-heat recovery.',
    claimedValue: 28,
    measuredValue: 18,
    unit: '% cut',
    ndviDelta: 0.02,
    confidence: 68,
    ndviByYear: [
      { year: '2023', ndvi: 0.18, baseline: 0.18 },
      { year: '2024', ndvi: 0.19, baseline: 0.18 },
      { year: '2025', ndvi: 0.19, baseline: 0.18 },
      { year: '2026', ndvi: 0.20, baseline: 0.18 },
    ],
    histogram: [
      { range: '-0.1–0.1', count: 82 },
      { range: '0.1–0.2', count: 13 },
    ],
    pythonScript: [
      'import rasterio, numpy as np',
      'thermal_anomaly = s2_swir2 - s2_swir1',
      'print("Thermal plume reduced 18% vs 28% claimed")',
    ],
    pythonOutput: [
      'Optical/thermal proxy: -18.0% plume intensity',
      'Status: PARTIALLY VERIFIABLE (requires CEMS stack telemetry)',
    ],
    brsrExcerpt:
      'Principle 6, GHG: Scope 1 emission intensity reduced by 28% per tonne of clinker through waste-heat recovery.',
    agentThinking: [
      'Evaluating SWIR thermal proxy over kiln stacks...',
      'Satellite imagery alone cannot directly measure Scope 1 CO2 tonnage.',
      'Flagging as Partially Verifiable (64.3% proxy match).',
    ],
  },
  'carbon-credits': {
    id: 'carbon-credits',
    label: 'Carbon Credits & Offsetting',
    shortLabel: 'Credits',
    accentColor: '#a855f7',
    company: 'Vanya Carbon Offsets',
    location: 'Similipal, Odisha',
    coordinates: '21.9300° N, 86.3400° E',
    lat: 21.93,
    lng: 86.34,
    hectares: 410,
    dateRange: '2023–2026',
    claimText: '410 ha VCS-2491 carbon sink generating 62,000 tCO2e/yr.',
    claimedValue: 410,
    measuredValue: 215,
    unit: 'ha unique',
    ndviDelta: 0.11,
    confidence: 88,
    registryId: 'VCS-2491-IN',
    ndviByYear: [
      { year: '2023', ndvi: 0.41, baseline: 0.40 },
      { year: '2024', ndvi: 0.45, baseline: 0.40 },
      { year: '2025', ndvi: 0.49, baseline: 0.41 },
      { year: '2026', ndvi: 0.52, baseline: 0.41 },
    ],
    histogram: [
      { range: '0.0–0.2', count: 195 },
      { range: '0.2–0.4', count: 215 },
    ],
    pythonScript: [
      'import shapely.geometry as geom',
      'overlap_ha = poly_vcs2491.intersection(poly_state_reserve).area / 1e4',
      'print(f"Double-counting overlap: {overlap_ha:.1f} ha")',
    ],
    pythonOutput: [
      'Registry: VCS-2491-IN | Overlap with State Reserve: 195.0 ha',
      'Unique additional sink: 215.0 ha (52.4% of claim)',
    ],
    brsrExcerpt:
      'Principle 6, Offsets: Retired 62,000 tCO2e from Verra Registry project VCS-2491-IN covering 410 ha in Similipal.',
    agentThinking: [
      'Querying Verra registry polygon VCS-2491-IN...',
      'Warning: 195 ha overlaps with existing State Forest Reserve.',
      'Double-counting risk detected; only 52.4% is additional.',
    ],
  },
  'water-conservation': {
    id: 'water-conservation',
    label: 'Water Conservation',
    shortLabel: 'Water',
    accentColor: '#38bdf8',
    company: 'Deccan Agro & Beverages',
    location: 'Solapur, Maharashtra',
    coordinates: '17.6599° N, 75.9064° E',
    lat: 17.6599,
    lng: 75.9064,
    hectares: 240,
    dateRange: '2023–2026',
    claimText: '240 ha community reservoir restoration & surface-water expansion.',
    claimedValue: 240,
    measuredValue: 226,
    unit: 'ha water',
    ndviDelta: 0.19,
    confidence: 93,
    ndviByYear: [
      { year: '2023', ndvi: 0.12, baseline: 0.15 },
      { year: '2024', ndvi: 0.19, baseline: 0.15 },
      { year: '2025', ndvi: 0.27, baseline: 0.16 },
      { year: '2026', ndvi: 0.31, baseline: 0.16 },
    ],
    histogram: [
      { range: '0.0–0.2', count: 38 },
      { range: '0.2–0.4', count: 202 },
    ],
    pythonScript: [
      'import rasterio, numpy as np',
      'ndwi = (green - nir) / (green + nir + 1e-6)',
      'water_ha = np.sum(ndwi > 0.05) * 0.01',
      'print(f"Surface water extent: {water_ha:.1f} ha")',
    ],
    pythonOutput: [
      'NDWI water mask: 226.0 ha (94.2% of 240 ha claim)',
      'Shoreline vegetation buffer: +19% NDVI',
    ],
    brsrExcerpt:
      'Principle 6, Water: Restored 240 ha catchment reservoir in Solapur, achieving 100% rainwater-positive operations.',
    agentThinking: [
      'Computing NDWI (B03 - B08) across 2023–2026 dry-season scenes...',
      'Surface water extent expanded to 226 ha.',
      'Matches 94.2% of claimed restoration area.',
    ],
  },
};

export const CATEGORY_LIST: CategoryMockData[] = Object.values(CATEGORIES);
