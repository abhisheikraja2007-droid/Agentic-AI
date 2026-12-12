import { FRAME_COUNTS, type FrameFolderKey } from './frameCounts';

export type SceneId =
  | 'fly-in'
  | 'afforestation'
  | 'deforestation'
  | 'renewable-energy'
  | 'sar-switch'
  | 'water-conservation'
  | 'carbon-credits'
  | 'carbon-emission-reduction';

export interface SceneConfig {
  id: SceneId;
  folder: string | null;
  frameCount: number;
  reverse?: boolean;
  sarFallbackFilter?: boolean;
  variants?: {
    depletion: { folder: string; frameCount: number; reverse?: boolean };
    restoration: { folder: string; frameCount: number; reverse?: boolean };
  };
}

const folderPath = (key: FrameFolderKey) => `/frames/${key}`;

export const SCENES: Record<SceneId, SceneConfig> = {
  'fly-in': {
    id: 'fly-in',
    folder: folderPath('shot1'),
    frameCount: FRAME_COUNTS.shot1,
  },
  afforestation: {
    id: 'afforestation',
    folder: folderPath('afforestation'),
    frameCount: FRAME_COUNTS.afforestation,
  },
  'carbon-credits': {
    id: 'carbon-credits',
    folder: folderPath('afforestation'),
    frameCount: FRAME_COUNTS.afforestation,
  },
  deforestation: {
    id: 'deforestation',
    folder: folderPath('deforestation'),
    frameCount: FRAME_COUNTS.deforestation,
  },
  'renewable-energy': {
    id: 'renewable-energy',
    folder: folderPath('solar_farm'),
    frameCount: FRAME_COUNTS.solar_farm,
  },
  'sar-switch': {
    id: 'sar-switch',
    folder: folderPath('radar_dissolve'),
    frameCount: FRAME_COUNTS.radar_dissolve,
    sarFallbackFilter: true,
  },
  'water-conservation': {
    id: 'water-conservation',
    folder: folderPath('water_restored'),
    frameCount: FRAME_COUNTS.water_restored,
    variants: {
      depletion: {
        folder: folderPath('water_dry'),
        frameCount: FRAME_COUNTS.water_dry,
      },
      restoration: {
        folder: folderPath('water_restored'),
        frameCount: FRAME_COUNTS.water_restored,
      },
    },
  },
  'carbon-emission-reduction': {
    id: 'carbon-emission-reduction',
    folder: null,
    frameCount: 0,
  },
};

export function resolveWaterVariant(claimText: string): 'depletion' | 'restoration' {
  const lower = claimText.toLowerCase();
  if (
    lower.includes('deplet') ||
    lower.includes('dry') ||
    lower.includes('loss') ||
    lower.includes('no change') ||
    lower.includes('reced')
  ) {
    return 'depletion';
  }
  return 'restoration';
}
