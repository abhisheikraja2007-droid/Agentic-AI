import { create } from 'zustand';
import {
  CATEGORIES,
  type CategoryId,
  type CategoryMockData,
} from '../mock/auditData';
import { resolveWaterVariant } from '../config/scenes';

export type AuditStatus =
  | 'idle'
  | 'running'
  | 'awaiting_approval'
  | 'approved'
  | 'rejected';

export type StepState = 'pending' | 'active' | 'done';
export type SensorType = 'Sentinel-2' | 'Sentinel-1 SAR';
export type VerdictType = 'VERIFIED' | 'PARTIAL' | 'CONTRADICTED' | null;
export type ForceSarMode = 'auto' | 'force' | 'skip';

export interface AuditStep {
  id: string;
  label: string;
  state: StepState;
}

export interface AuditLog {
  time: string;
  text: string;
}

interface AuditStore {
  progress: number;
  timeYearProgress: number;
  status: AuditStatus;
  steps: AuditStep[];
  logs: AuditLog[];
  category: CategoryId;
  cloudCover: number;
  sensor: SensorType;
  forceSar: ForceSarMode;
  waterVariant: 'depletion' | 'restoration';
  verdict: VerdictType;
  claim: CategoryMockData;
  activeScene: 'fly-in' | 'category' | 'sar-switch';
  sarToast: string | null;

  setProgress: (progress: number) => void;
  setTimeYearProgress: (p: number) => void;
  setCategory: (category: CategoryId) => void;
  setForceSar: (mode: ForceSarMode) => void;
  setWaterVariant: (variant: 'depletion' | 'restoration') => void;
  loadPreset: (category: CategoryId, customCompany?: string, customLocation?: string) => void;
  runAudit: () => Promise<void>;
  reset: () => void;
  approve: () => void;
  reject: () => void;
  requestEvidence: () => void;
}

const INITIAL_STEPS: AuditStep[] = [
  { id: 'trigger', label: 'Trigger (Report Ingested)', state: 'pending' },
  { id: 'claim_extractor', label: 'Claim Extractor', state: 'pending' },
  { id: 'stac_fetcher', label: 'STAC Fetcher (Sentinel-2)', state: 'pending' },
  { id: 'sandbox_ndvi', label: 'Sandbox NDVI', state: 'pending' },
  { id: 'approval', label: 'Approval', state: 'pending' },
];

function formatTime(): string {
  return new Date().toTimeString().slice(0, 8);
}

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

let activeRunId = 0;

function animateProgress(
  from: number,
  to: number,
  durationMs: number,
  runId: number,
  onTick: (p: number) => void
): Promise<void> {
  return new Promise((resolve) => {
    const start = performance.now();
    const tick = (now: number) => {
      if (runId !== activeRunId) {
        resolve();
        return;
      }
      const elapsed = now - start;
      const t = Math.min(elapsed / durationMs, 1);
      onTick(from + (to - from) * easeInOutCubic(t));
      if (t < 1) {
        requestAnimationFrame(tick);
      } else {
        resolve();
      }
    };
    requestAnimationFrame(tick);
  });
}

export function computeVerdict(measured: number, claimed: number): VerdictType {
  if (!claimed) return 'PARTIAL';
  const ratio = measured / claimed;
  if (ratio >= 0.9) return 'VERIFIED';
  if (ratio >= 0.5) return 'PARTIAL';
  return 'CONTRADICTED';
}

export const useAuditStore = create<AuditStore>((set, get) => ({
  progress: 0,
  timeYearProgress: 0,
  status: 'idle',
  steps: INITIAL_STEPS.map((s) => ({ ...s })),
  logs: [],
  category: 'afforestation',
  cloudCover: 12,
  sensor: 'Sentinel-2',
  forceSar: 'auto',
  waterVariant: 'restoration',
  verdict: null,
  claim: CATEGORIES.afforestation,
  activeScene: 'fly-in',
  sarToast: null,

  setProgress: (progress) =>
    set({ progress: Math.max(0, Math.min(1, progress)) }),

  setTimeYearProgress: (p) =>
    set({ timeYearProgress: Math.max(0, Math.min(1, p)) }),

  setCategory: (category) => {
    const claim = CATEGORIES[category];
    set({
      category,
      claim,
      waterVariant: resolveWaterVariant(claim.claimText),
    });
  },

  setForceSar: (forceSar) => set({ forceSar }),
  setWaterVariant: (waterVariant) => set({ waterVariant }),

  loadPreset: (category, customCompany, customLocation) => {
    const base = CATEGORIES[category];
    const claim: CategoryMockData = {
      ...base,
      company: customCompany || base.company,
      location: customLocation || base.location,
    };
    set({
      category,
      claim,
      waterVariant: resolveWaterVariant(claim.claimText),
    });
  },

  reset: () => {
    activeRunId += 1;
    set({
      progress: 0,
      timeYearProgress: 0,
      status: 'idle',
      steps: INITIAL_STEPS.map((s) => ({ ...s })),
      logs: [],
      sensor: 'Sentinel-2',
      cloudCover: 12,
      verdict: null,
      activeScene: 'fly-in',
      sarToast: null,
    });
  },

  approve: () => {
    const { claim } = get();
    const verdict = computeVerdict(claim.measuredValue, claim.claimedValue);
    set((state) => ({
      status: 'approved',
      verdict,
      steps: state.steps.map((s) =>
        s.id === 'approval' ? { ...s, state: 'done' } : s
      ),
      logs: [
        ...state.logs,
        { time: formatTime(), text: `Auditor approved. Verdict: ${verdict}.` },
      ],
    }));
  },

  reject: () => {
    set((state) => ({
      status: 'rejected',
      verdict: 'CONTRADICTED',
      steps: state.steps.map((s) =>
        s.id === 'approval' ? { ...s, state: 'done' } : s
      ),
      logs: [
        ...state.logs,
        { time: formatTime(), text: 'Auditor rejected claim. Flagged for review.' },
      ],
    }));
  },

  requestEvidence: () => {
    set((state) => ({
      status: 'idle',
      logs: [
        ...state.logs,
        {
          time: formatTime(),
          text: 'Requested additional ground-truth evidence from issuer.',
        },
      ],
    }));
  },

  runAudit: async () => {
    if (get().status === 'running') return;

    activeRunId += 1;
    const runId = activeRunId;
    const { claim, forceSar } = get();

    const simulatedCloud =
      forceSar === 'force' ? 62 : forceSar === 'skip' ? 14 : 62;
    const triggersSar = simulatedCloud > 40;

    set({
      progress: 0,
      timeYearProgress: 0,
      status: 'running',
      steps: INITIAL_STEPS.map((s) => ({ ...s })),
      logs: [],
      sensor: 'Sentinel-2',
      cloudCover: 12,
      verdict: null,
      activeScene: 'fly-in',
      sarToast: null,
    });

    const stepLogs: Record<string, string[]> = {
      trigger: [
        `Ingesting BRSR report for ${claim.company}…`,
        `Target AOI: ${claim.location} (${claim.coordinates})`,
      ],
      claim_extractor: [
        'Parsing sustainability disclosures…',
        `Claim found: ${claim.claimText}`,
      ],
      stac_fetcher: triggersSar
        ? [
            `Querying Copernicus STAC for ${claim.dateRange} tiles…`,
            `Warning: Cloud cover ${simulatedCloud}% (>40% threshold).`,
            'Switching to Sentinel-1 SAR C-band radar…',
          ]
        : [
            `Querying Copernicus STAC for ${claim.dateRange} tiles…`,
            `Cloud cover ${simulatedCloud}% (<40%). Sentinel-2 L2A ready.`,
          ],
      sandbox_ndvi: [
        'Running NDVI script (rasterio/numpy)…',
        `NDVI delta computed: ${claim.ndviDelta >= 0 ? '+' : ''}${claim.ndviDelta.toFixed(2)}`,
      ],
      approval: [
        'Generating Geo-Verification & NDVI Anomaly Dossier…',
        'Awaiting auditor approval.',
      ],
    };

    const stepOrder = INITIAL_STEPS.map((s) => s.id);
    const totalLogs = stepOrder.reduce((sum, id) => sum + stepLogs[id].length, 0);
    const totalDurationMs = totalLogs * 600;

    void animateProgress(0, 1, totalDurationMs, runId, (p) => {
      set({
        progress: p,
        timeYearProgress: p > 0.2 ? Math.min(1, (p - 0.2) / 0.8) : 0,
      });
    });

    for (const stepId of stepOrder) {
      if (runId !== activeRunId) return;
      const isApproval = stepId === 'approval';

      if (stepId === 'claim_extractor') {
        set({ activeScene: 'category' });
      }

      if (stepId === 'stac_fetcher' && triggersSar) {
        set({
          cloudCover: simulatedCloud,
          sensor: 'Sentinel-1 SAR',
          activeScene: 'sar-switch',
          sarToast: `Cloud cover ${simulatedCloud}%: switching to Sentinel-1 SAR`,
        });
      } else if (stepId === 'sandbox_ndvi') {
        set({ activeScene: 'category', sarToast: null });
      }

      set((state) => ({
        status: isApproval ? 'awaiting_approval' : state.status,
        steps: state.steps.map((s) =>
          s.id === stepId ? { ...s, state: 'active' } : s
        ),
      }));

      for (const line of stepLogs[stepId]) {
        await wait(600);
        if (runId !== activeRunId) return;
        set((state) => ({
          logs: [...state.logs, { time: formatTime(), text: line }],
        }));
      }

      if (runId !== activeRunId) return;
      if (isApproval) return;

      set((state) => ({
        steps: state.steps.map((s) =>
          s.id === stepId ? { ...s, state: 'done' } : s
        ),
      }));
    }
  },
}));
