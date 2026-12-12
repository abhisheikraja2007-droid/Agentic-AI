export const FRAME_COUNTS = {
  shot1: 96,
  afforestation: 120,
  deforestation: 120,
  water_dry: 96,
  solar_farm: 96,
  radar_dissolve: 96,
  water_restored: 96,
} as const;

export type FrameFolderKey = keyof typeof FRAME_COUNTS;
