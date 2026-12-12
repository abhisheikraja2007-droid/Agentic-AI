import type { CategoryId } from '../mock/auditData';

export type VerificationStatus =
  | 'verified'
  | 'partial'
  | 'contradicted'
  | 'unverified';

export interface GlobeMarker {
  id: string;
  category: CategoryId;
  locationName: string;
  lat: number;
  lng: number;
  metric: number | null;
  unit: string;
  dataSource: string;
  observationDate: string;
  verificationStatus: VerificationStatus;
  description?: string;
  accentColor?: string;
}

export interface GlobeDataProvider {
  fetchMarkers: (category?: CategoryId) => Promise<GlobeMarker[]>;
}

export function isValidGlobeMarker(item: unknown): item is GlobeMarker {
  if (!item || typeof item !== 'object') return false;
  const m = item as Record<string, unknown>;
  return (
    typeof m.id === 'string' &&
    typeof m.category === 'string' &&
    typeof m.locationName === 'string' &&
    typeof m.lat === 'number' &&
    Number.isFinite(m.lat) &&
    m.lat >= -90 &&
    m.lat <= 90 &&
    typeof m.lng === 'number' &&
    Number.isFinite(m.lng) &&
    m.lng >= -180 &&
    m.lng <= 180 &&
    (m.metric === null || (typeof m.metric === 'number' && Number.isFinite(m.metric))) &&
    typeof m.unit === 'string' &&
    typeof m.dataSource === 'string' &&
    typeof m.observationDate === 'string' &&
    typeof m.verificationStatus === 'string'
  );
}

export function validateGlobeMarkers(items: unknown[]): GlobeMarker[] {
  return items.filter(isValidGlobeMarker);
}
