import type { GeoJsonPolygon } from "../types/audit";

export interface GeometryValidationResult {
  valid: boolean;
  error?: string;
  polygon?: GeoJsonPolygon;
  areaHectares?: number;
}

function segmentsIntersect(
  a1: [number, number],
  a2: [number, number],
  b1: [number, number],
  b2: [number, number],
): boolean {
  const ccw = (p1: [number, number], p2: [number, number], p3: [number, number]): number =>
    (p3[1] - p1[1]) * (p2[0] - p1[0]) - (p2[1] - p1[1]) * (p3[0] - p1[0]);

  const d1 = ccw(a1, a2, b1);
  const d2 = ccw(a1, a2, b2);
  const d3 = ccw(b1, b2, a1);
  const d4 = ccw(b1, b2, a2);
  return ((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0));
}

export function computeGeodesicAreaHectares(ring: number[][]): number {
  if (ring.length < 4) return 0;
  const rad = Math.PI / 180;
  const R = 6378137.0;
  let total = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [lon1, lat1] = ring[i];
    const [lon2, lat2] = ring[i + 1];
    total += (lon2 - lon1) * rad * (2 + Math.sin(lat1 * rad) + Math.sin(lat2 * rad));
  }
  const areaM2 = Math.abs((total * R * R) / 2.0);
  return Number((areaM2 / 10000.0).toFixed(4));
}

export function validateEpsg4326PolygonVertices(vertices: [number, number][]): GeometryValidationResult {
  if (vertices.length < 3) {
    return { valid: false, error: "At least 3 distinct vertices are required." };
  }

  const deduped: [number, number][] = [];
  for (const pt of vertices) {
    const [lon, lat] = pt;
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) {
      return { valid: false, error: "Coordinates must be finite numbers." };
    }
    if (lon < -180 || lon > 180 || lat < -90 || lat > 90) {
      return { valid: false, error: `Coordinate out of EPSG:4326 range: (${lon.toFixed(4)}, ${lat.toFixed(4)})` };
    }
    const prev = deduped[deduped.length - 1];
    if (!prev || prev[0] !== lon || prev[1] !== lat) {
      deduped.push([lon, lat]);
    }
  }

  if (deduped.length < 3) {
    return { valid: false, error: "Polygon must have at least 3 distinct vertices." };
  }

  const uniqueSet = new Set(deduped.map(([x, y]) => `${x},${y}`));
  if (uniqueSet.size < 3) {
    return { valid: false, error: "Polygon vertices are degenerate." };
  }

  const closedRing: [number, number][] = [...deduped, [deduped[0][0], deduped[0][1]]];
  const n = closedRing.length - 1;
  for (let i = 0; i < n; i++) {
    for (let j = i + 2; j < n; j++) {
      if (i === 0 && j === n - 1) continue;
      if (segmentsIntersect(closedRing[i], closedRing[i + 1], closedRing[j], closedRing[j + 1])) {
        return { valid: false, error: "Polygon edges must not self-intersect." };
      }
    }
  }

  const areaHa = computeGeodesicAreaHectares(closedRing);
  if (areaHa <= 0) {
    return { valid: false, error: "Polygon area must be greater than zero." };
  }

  return {
    valid: true,
    polygon: {
      type: "Polygon",
      coordinates: [closedRing],
    },
    areaHectares: areaHa,
  };
}
