import { lazy, Suspense, useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ChevronDown,
  ChevronUp,
  Globe,
  Maximize2,
  PlayCircle,
} from 'lucide-react';
import SatelliteStage from './components/SatelliteStage';
import EvidencePanel from './components/EvidencePanel';
import ApprovalModal from './components/ApprovalModal';
import TriggerBar from './components/TriggerBar';
import ErrorBoundary from './components/ErrorBoundary';
import { useAuditStore, type AuditStatus } from './store/auditStore';

const PortfolioMapModal = lazy(() => import('./components/PortfolioMapModal'));

const STATUS_PILL: Record<AuditStatus, { label: string; color: string }> = {
  idle: { label: 'SYSTEM READY', color: 'text-[#00ff9d] border-[#00ff9d]/30 bg-[#00ff9d]/10' },
  running: { label: 'RUNNING', color: 'text-[#22d3ee] border-[#22d3ee]/30 bg-[#22d3ee]/10' },
  awaiting_approval: { label: 'AWAITING APPROVAL', color: 'text-[#ffb020] border-[#ffb020]/30 bg-[#ffb020]/10' },
  approved: { label: 'DONE • VERIFIED', color: 'text-[#00ff9d] border-[#00ff9d]/30 bg-[#00ff9d]/10' },
  rejected: { label: 'DONE • FLAGGED', color: 'text-[#ff3b5c] border-[#ff3b5c]/30 bg-[#ff3b5c]/10' },
};

export default function App() {
  const { runAudit, status } = useAuditStore();
  const [utcTime, setUtcTime] = useState(() =>
    new Date().toISOString().slice(11, 19)
  );
  const [showPortfolio, setShowPortfolio] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [showIntro, setShowIntro] = useState(
    () => sessionStorage.getItem('esg_intro_seen') !== '1'
  );

  const dismissIntro = () => {
    sessionStorage.setItem('esg_intro_seen', '1');
    setShowIntro(false);
  };

  useEffect(() => {
    const id = window.setInterval(() => {
      setUtcTime(new Date().toISOString().slice(11, 19));
    }, 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      ) {
        return;
      }
      if (e.key.toLowerCase() === 'd' && !e.ctrlKey && !e.metaKey) {
        void runAudit();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [runAudit]);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      void document.documentElement.requestFullscreen();
    } else {
      void document.exitFullscreen();
    }
  };

  const pill = STATUS_PILL[status];

  return (
    <ErrorBoundary>
      <div className="relative h-screen w-screen overflow-hidden bg-[#06090e] text-white">
        {/* FULL-BLEED 100vw x 100vh STAGE */}
        <SatelliteStage />

        {/* FLOATING GLASS HEADER */}
        <motion.header
          initial={{ y: -24, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          transition={{ duration: 0.45 }}
          className="glass fixed left-4 right-4 top-4 z-30 flex flex-wrap items-center justify-between gap-3 rounded-xl px-5 py-2.5"
        >
          <div className="flex items-center gap-3">
            <span className="text-2xl">🛰️</span>
            <div>
              <h1 className="text-sm font-semibold tracking-wide">
                ESG Greenwashing Auditor
              </h1>
              <p className="text-[11px] text-gray-400">
                Satellite Intelligence &amp; Verification System
              </p>
            </div>
          </div>

          <TriggerBar />

          <div className="flex items-center gap-2">
            <span className={`mono rounded-full border px-2.5 py-1 text-[10px] font-medium ${pill.color}`}>
              ● {pill.label}
            </span>

            <button
              onClick={() => setShowPortfolio(true)}
              className="mono flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-white/10"
            >
              <Globe className="h-3.5 w-3.5 text-[#00ff9d]" />
              Portfolio
            </button>

            <button
              onClick={() => void runAudit()}
              title="Press D for Demo Mode"
              className="mono flex items-center gap-1.5 rounded-lg border border-amber-400/30 bg-amber-400/10 px-2.5 py-1.5 text-xs text-amber-300 hover:bg-amber-400/20"
            >
              <PlayCircle className="h-3.5 w-3.5" />
              Demo (D)
            </button>

            <button
              onClick={toggleFullscreen}
              aria-label="Toggle fullscreen"
              className="rounded-lg border border-white/15 bg-white/5 p-1.5 text-slate-300 hover:bg-white/10"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </button>

            <span className="mono ml-1 text-xs text-slate-400">
              UTC {utcTime}
            </span>
          </div>
        </motion.header>

        {/* FLOATING COLLAPSIBLE BOTTOM EVIDENCE PANEL */}
        <div className="fixed bottom-4 right-4 z-20 flex flex-col items-end">
          <button
            onClick={() => setEvidenceOpen((v) => !v)}
            className="glass mono mb-1.5 flex items-center gap-1.5 rounded-lg px-3 py-1 text-[11px] text-cyan-300 hover:bg-white/10"
          >
            {evidenceOpen ? (
              <>
                <ChevronDown className="h-3.5 w-3.5" />
                Hide Sandbox &amp; Evidence
              </>
            ) : (
              <>
                <ChevronUp className="h-3.5 w-3.5" />
                Sandbox &amp; Evidence
              </>
            )}
          </button>

          <AnimatePresence>
            {evidenceOpen && (
              <motion.div
                initial={{ y: 30, opacity: 0 }}
                animate={{ y: 0, opacity: 1 }}
                exit={{ y: 30, opacity: 0 }}
                transition={{ duration: 0.25 }}
                className="w-[720px] max-w-[92vw]"
              >
                <EvidencePanel />
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        {/* APPROVAL MODAL & VERDICT */}
        <ApprovalModal />

        {/* LAZY PORTFOLIO MODAL */}
        <Suspense fallback={null}>
          {showPortfolio && (
            <PortfolioMapModal onClose={() => setShowPortfolio(false)} />
          )}
        </Suspense>

        {/* CINEMATIC INTRO SCREEN */}
        <AnimatePresence>
          {showIntro && (
            <motion.div
              initial={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.5 }}
              className="fixed inset-0 z-50 flex flex-col items-center justify-center bg-[#06090e]/95 backdrop-blur-md"
            >
              <motion.div
                initial={{ scale: 0.9, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                transition={{ duration: 0.5 }}
                className="text-center"
              >
                <div className="text-5xl">🛰️</div>
                <h2 className="mt-4 text-2xl font-bold tracking-wider text-white">
                  ESG GREENWASHING AUDITOR
                </h2>
                <p className="mono mt-2 text-xs text-cyan-300">
                  SENTINEL-2 &amp; SAR SATELLITE VERIFICATION ENGINE
                </p>
                <button
                  onClick={dismissIntro}
                  className="mono mt-6 rounded-lg bg-[#00ff9d] px-5 py-2 text-xs font-semibold text-[#0a0e14] hover:bg-[#00e68c]"
                >
                  ENTER MISSION CONTROL
                </button>
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </ErrorBoundary>
  );
}
