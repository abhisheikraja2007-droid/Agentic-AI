import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import {
  Trees,
  TreePine,
  Sun,
  Factory,
  Award,
  Droplets,
  Play,
  Pause,
  CloudRain,
  SplitSquareHorizontal,
  Globe,
  Box,
} from 'lucide-react';
import FramePlayer from './FramePlayer';
import { SCENES } from '../config/scenes';
import { CATEGORY_LIST, type CategoryId } from '../mock/auditData';
import { useAuditStore } from '../store/auditStore';
import type { GlobeMarker } from '../types/globe';

const GlobeIntro3D = lazy(() => import('./GlobeIntro3D'));
const Terrain3DScene = lazy(() => import('./Terrain3DScene'));

const CATEGORY_ICONS: Record<CategoryId, typeof Trees> = {
  afforestation: Trees,
  deforestation: TreePine,
  'renewable-energy': Sun,
  'carbon-emission-reduction': Factory,
  'carbon-credits': Award,
  'water-conservation': Droplets,
};

export default function SatelliteStage() {
  const {
    progress,
    timeYearProgress,
    setTimeYearProgress,
    setProgress,
    status,
    category,
    setCategory,
    claim,
    sensor,
    forceSar,
    setForceSar,
    waterVariant,
    setWaterVariant,
    activeScene,
    sarToast,
    runAudit,
    reset,
  } = useAuditStore();

  const shouldReduceMotion = useReducedMotion();
  const [isPlayingSlider, setIsPlayingSlider] = useState(false);
  const [swipeMode, setSwipeMode] = useState(false);
  const [swipePos, setSwipePos] = useState(50);
  const [viewMode, setViewMode] = useState<'2d' | '3d'>('2d');
  const [globeZooming, setGlobeZooming] = useState(false);
  const [hoverPoly, setHoverPoly] = useState(false);

  // Mouse parallax state (lerped)
  const stageRef = useRef<HTMLDivElement>(null);
  const targetOffset = useRef({ x: 0, y: 0 });
  const [parallax, setParallax] = useState({ x: 0, y: 0 });
  const dragStart = useRef<{ x: number; startProgress: number } | null>(null);

  const showGlobe = status === 'idle' && progress === 0 && timeYearProgress === 0;

  useEffect(() => {
    if (shouldReduceMotion || showGlobe || viewMode === '3d') return;
    let rafId = 0;
    const tick = () => {
      setParallax((prev) => ({
        x: prev.x + (targetOffset.current.x - prev.x) * 0.08,
        y: prev.y + (targetOffset.current.y - prev.y) * 0.08,
      }));
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [shouldReduceMotion, showGlobe, viewMode]);

  useEffect(() => {
    if (!isPlayingSlider) return;
    const id = window.setInterval(() => {
      setTimeYearProgress(timeYearProgress >= 1 ? 0 : timeYearProgress + 0.015);
    }, 50);
    return () => window.clearInterval(id);
  }, [isPlayingSlider, timeYearProgress, setTimeYearProgress]);

  const handleMarkerSelect = (marker: GlobeMarker) => {
    setCategory(marker.category);
    setGlobeZooming(true);
    window.setTimeout(() => {
      setGlobeZooming(false);
      void runAudit();
    }, 650);
  };

  const resolveScene = () => {
    if (activeScene === 'fly-in') return SCENES['fly-in'];
    if (activeScene === 'sar-switch') return SCENES['sar-switch'];
    if (category === 'water-conservation') {
      const v = SCENES['water-conservation'].variants![waterVariant];
      return {
        id: 'water-conservation' as const,
        folder: v.folder,
        frameCount: v.frameCount,
        reverse: v.reverse,
      };
    }
    return SCENES[category];
  };

  const currentScene = resolveScene();
  const nextScene =
    activeScene === 'fly-in' ? SCENES[category] : SCENES['sar-switch'];
  const displayProgress =
    activeScene === 'fly-in' ? progress : timeYearProgress || progress;
  const currentYear = (2023 + displayProgress * 3).toFixed(1);

  const handleWheel = (e: React.WheelEvent) => {
    if (status === 'running' || showGlobe || viewMode === '3d') return;
    const delta = e.deltaY * 0.0008;
    const next = Math.max(0, Math.min(1, displayProgress + delta));
    setProgress(next);
    setTimeYearProgress(next);
  };

  const handlePointerDown = (e: React.PointerEvent) => {
    if (status === 'running' || showGlobe || viewMode === '3d') return;
    dragStart.current = { x: e.clientX, startProgress: displayProgress };
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    if (!shouldReduceMotion) {
      const nx = (e.clientX / window.innerWidth - 0.5) * -18;
      const ny = (e.clientY / window.innerHeight - 0.5) * -12;
      targetOffset.current = { x: nx, y: ny };
    }
    if (dragStart.current && status !== 'running' && !showGlobe && viewMode === '2d') {
      const dx = e.clientX - dragStart.current.x;
      const next = Math.max(
        0,
        Math.min(1, dragStart.current.startProgress + dx / 500)
      );
      setProgress(next);
      setTimeYearProgress(next);
    }
  };

  const handlePointerUp = () => {
    dragStart.current = null;
  };

  return (
    <div
      ref={stageRef}
      onWheel={handleWheel}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      className="fixed inset-0 z-0 h-screen w-screen overflow-hidden bg-[#06090e] select-none"
    >
      {/* 3D Globe Intro OR 3D Terrain OR Full-Bleed 2D FramePlayer */}
      {showGlobe ? (
        <Suspense fallback={null}>
          <GlobeIntro3D
            markers={[]}
            selectedCategory={category}
            zooming={globeZooming}
            onSelectMarker={handleMarkerSelect}
          />
        </Suspense>
      ) : viewMode === '3d' ? (
        <Suspense fallback={null}>
          <Terrain3DScene />
        </Suspense>
      ) : (
        <div
          className="h-full w-full transition-transform duration-75"
          style={{
            transform: shouldReduceMotion
              ? undefined
              : `scale(1.05) translate3d(${parallax.x}px, ${parallax.y}px, 0)`,
          }}
        >
          {category === 'carbon-emission-reduction' && activeScene !== 'fly-in' ? (
            <div className="flex h-full w-full items-center justify-center gap-6 px-16">
              <div className="glass max-w-md flex-1 rounded-xl border border-white/10 p-6">
                <span className="mono text-[10px] uppercase tracking-wider text-slate-400">
                  Corporate BRSR Claim
                </span>
                <h3 className="mt-2 text-lg font-semibold text-white">
                  {claim.company}
                </h3>
                <p className="mt-2 text-sm text-slate-300">{claim.claimText}</p>
                <div className="mono mt-4 text-2xl font-bold text-cyan-300">
                  -{claim.claimedValue}% Scope 1
                </div>
              </div>
              <div className="glass max-w-md flex-1 rounded-xl border border-amber-400/30 bg-amber-400/5 p-6">
                <div className="flex items-center justify-between">
                  <span className="mono text-[10px] uppercase tracking-wider text-amber-300">
                    Satellite SWIR Proxy
                  </span>
                  <span className="mono rounded-full border border-amber-400/40 bg-amber-400/15 px-2.5 py-0.5 text-[10px] text-amber-300">
                    PARTIALLY VERIFIABLE
                  </span>
                </div>
                <p className="mt-3 text-sm text-slate-300">
                  Thermal plume intensity declined 18% over 2023–2026.
                </p>
                <div className="mono mt-4 text-2xl font-bold text-amber-300">
                  -{claim.measuredValue}% Thermal Proxy
                </div>
              </div>
            </div>
          ) : (
            <AnimatePresence mode="wait">
              <motion.div
                key={currentScene.folder ?? 'empty'}
                initial={{ opacity: 0.3 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0.3 }}
                transition={{ duration: 0.4 }}
                className="h-full w-full"
              >
                {currentScene.folder && (
                  <FramePlayer
                    folder={currentScene.folder}
                    frameCount={currentScene.frameCount}
                    ext="webp"
                    progress={displayProgress}
                    reverse={currentScene.reverse}
                    nextFolder={nextScene.folder}
                    nextFrameCount={nextScene.frameCount}
                  />
                )}
              </motion.div>
            </AnimatePresence>
          )}
        </div>
      )}

      {/* Subtle Vignette */}
      <div
        className="pointer-events-none fixed inset-0 z-10"
        style={{
          background:
            'radial-gradient(circle at center, transparent 52%, rgba(6,9,14,0.72) 100%)',
        }}
      />

      {/* Interactive Claimed Polygon Overlay + Hover Tooltip */}
      {!showGlobe && viewMode === '2d' && activeScene !== 'fly-in' && (
        <div className="pointer-events-none fixed inset-0 z-10 flex items-center justify-center">
          <div
            onMouseEnter={() => setHoverPoly(true)}
            onMouseLeave={() => setHoverPoly(false)}
            className="pointer-events-auto relative h-44 w-64 cursor-pointer rounded-2xl border-2 transition-all"
            style={{
              borderColor: claim.accentColor,
              backgroundColor: `${claim.accentColor}18`,
              boxShadow: `0 0 32px ${claim.accentColor}40`,
            }}
          >
            {hoverPoly && (
              <div className="mono absolute -top-20 left-1/2 w-64 -translate-x-1/2 rounded-xl border border-white/20 bg-[#0a0e14]/95 p-3 text-[11px] text-white shadow-2xl backdrop-blur-md">
                <div className="font-semibold" style={{ color: claim.accentColor }}>
                  {claim.company}
                </div>
                <div className="mt-1 text-slate-300">{claim.claimText}</div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Before/After Swipe Divider */}
      {swipeMode && !showGlobe && viewMode === '2d' && (
        <div
          className="fixed inset-y-0 z-20 w-0.5 bg-cyan-400 shadow-[0_0_12px_#22d3ee]"
          style={{ left: `${swipePos}%` }}
        >
          <input
            type="range"
            min={5}
            max={95}
            value={swipePos}
            onChange={(e) => setSwipePos(Number(e.target.value))}
            aria-label="Before and after swipe"
            className="absolute left-1/2 top-1/2 w-32 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize opacity-0"
          />
          <div className="mono absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-cyan-400 bg-[#0a0e14] px-2 py-1 text-[10px] text-cyan-300">
            2023 | 2026
          </div>
        </div>
      )}

      {/* SAR Toast */}
      <AnimatePresence>
        {sarToast && (
          <motion.div
            initial={{ opacity: 0, y: -12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -12 }}
            className="mono fixed left-1/2 top-20 z-30 -translate-x-1/2 rounded-lg border border-amber-400/50 bg-[#0a0e14]/90 px-4 py-2 text-xs text-amber-300 shadow-lg backdrop-blur-md"
          >
            ⚠ {sarToast}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Floating Bottom-Left Stage Controls (Category + 2D/3D + Timeline) */}
      <div className="fixed bottom-4 left-4 z-20 flex flex-col gap-2">
        <div className="glass flex flex-wrap items-center gap-1.5 rounded-xl px-3 py-2">
          {!showGlobe && (
            <button
              onClick={reset}
              className="mono flex items-center gap-1 rounded-lg border border-cyan-400/40 bg-cyan-400/10 px-2.5 py-1 text-[11px] text-cyan-300 hover:bg-cyan-400/20"
            >
              <Globe className="h-3.5 w-3.5" />
              Back to globe
            </button>
          )}

          {CATEGORY_LIST.map((cat) => {
            const Icon = CATEGORY_ICONS[cat.id];
            const selected = category === cat.id;
            return (
              <button
                key={cat.id}
                onClick={() => setCategory(cat.id)}
                className={`flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                  selected
                    ? 'bg-white/10 text-white'
                    : 'border-transparent text-slate-400 hover:bg-white/5 hover:text-slate-200'
                }`}
                style={
                  selected
                    ? { borderColor: cat.accentColor, color: cat.accentColor }
                    : undefined
                }
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{cat.shortLabel}</span>
              </button>
            );
          })}

          {!showGlobe && (
            <>
              <button
                onClick={() => setViewMode((m) => (m === '2d' ? '3d' : '2d'))}
                className={`mono flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] transition ${
                  viewMode === '3d'
                    ? 'border-[#00ff9d] bg-[#00ff9d]/15 text-[#00ff9d]'
                    : 'border-white/15 bg-white/5 text-slate-300'
                }`}
              >
                <Box className="h-3.5 w-3.5" />
                {viewMode === '3d' ? '3D TERRAIN' : '2D / 3D'}
              </button>

              {category === 'water-conservation' && (
                <button
                  onClick={() =>
                    setWaterVariant(
                      waterVariant === 'restoration' ? 'depletion' : 'restoration'
                    )
                  }
                  className="mono rounded border border-sky-400/30 bg-sky-400/10 px-2 py-1 text-[10px] text-sky-300"
                >
                  {waterVariant.toUpperCase()}
                </button>
              )}

              <button
                onClick={() =>
                  setForceSar(
                    forceSar === 'auto'
                      ? 'force'
                      : forceSar === 'force'
                        ? 'skip'
                        : 'auto'
                  )
                }
                className="mono flex items-center gap-1 rounded border border-white/15 bg-white/5 px-2 py-1 text-[10px] text-slate-300"
              >
                <CloudRain className="h-3 w-3 text-cyan-300" />
                SAR: {forceSar.toUpperCase()}
              </button>

              <button
                onClick={() => setSwipeMode((v) => !v)}
                className={`mono flex items-center gap-1 rounded border px-2 py-1 text-[10px] ${
                  swipeMode
                    ? 'border-cyan-400 bg-cyan-400/15 text-cyan-300'
                    : 'border-white/15 bg-white/5 text-slate-300'
                }`}
              >
                <SplitSquareHorizontal className="h-3 w-3" />
                SWIPE
              </button>
            </>
          )}
        </div>

        {!showGlobe && (
          <div className="glass flex items-center gap-3 rounded-xl px-3 py-2">
            <button
              onClick={() => setIsPlayingSlider((p) => !p)}
              aria-label={isPlayingSlider ? 'Pause timeline' : 'Play timeline'}
              className="flex h-6 w-6 items-center justify-center rounded border border-white/15 bg-white/5 text-cyan-300"
            >
              {isPlayingSlider ? (
                <Pause className="h-3 w-3" />
              ) : (
                <Play className="h-3 w-3" />
              )}
            </button>
            <span className="mono text-[10px] text-slate-400">2023</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.005}
              value={displayProgress}
              onChange={(e) => setTimeYearProgress(Number(e.target.value))}
              aria-label="2023 to 2026 timeline"
              className="w-48 accent-cyan-400 cursor-pointer"
            />
            <span className="mono text-[10px] text-slate-400">2026</span>
            <span className="mono text-[11px] text-cyan-300">{currentYear}</span>
            <span className="mono ml-2 text-[10px] text-slate-400">
              {claim.coordinates} • {sensor}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
