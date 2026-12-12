import { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  CheckCircle2,
  XCircle,
  FileQuestion,
  Download,
  Clock,
  X,
} from 'lucide-react';
import { useAuditStore, computeVerdict } from '../store/auditStore';

export default function ApprovalModal() {
  const {
    status,
    claim,
    sensor,
    verdict,
    approve,
    reject,
    requestEvidence,
    reset,
  } = useAuditStore();

  const [secondsLeft, setSecondsLeft] = useState(120);
  const [timedOut, setTimedOut] = useState(false);

  useEffect(() => {
    if (status !== 'awaiting_approval') {
      setSecondsLeft(120);
      setTimedOut(false);
      return;
    }

    const id = window.setInterval(() => {
      setSecondsLeft((s) => {
        if (s <= 1) {
          setTimedOut(true);
          window.clearInterval(id);
          return 0;
        }
        return s - 1;
      });
    }, 1000);

    return () => window.clearInterval(id);
  }, [status]);

  const exportReport = () => {
    const payload = {
      generatedAt: new Date().toISOString(),
      company: claim.company,
      location: claim.location,
      coordinates: claim.coordinates,
      category: claim.label,
      sensor,
      claimed: `${claim.claimedValue} ${claim.unit}`,
      measured: `${claim.measuredValue} ${claim.unit}`,
      ndviDelta: claim.ndviDelta,
      confidence: `${claim.confidence}%`,
      verdict: verdict ?? computeVerdict(claim.measuredValue, claim.claimedValue),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `esg-audit-${claim.id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const isDecisionMade = status === 'approved' || status === 'rejected';
  const showModal = status === 'awaiting_approval' || isDecisionMade;

  const mins = String(Math.floor(secondsLeft / 60)).padStart(2, '0');
  const secs = String(secondsLeft % 60).padStart(2, '0');

  return (
    <AnimatePresence>
      {showModal && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
        >
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.95, opacity: 0 }}
            className="glass w-full max-w-xl rounded-2xl border border-white/15 bg-[#0d131c]/95 p-6 shadow-2xl"
          >
            <div className="flex items-start justify-between gap-4 border-b border-white/10 pb-4">
              <div>
                <span className="mono text-[10px] uppercase tracking-wider text-amber-300">
                  {isDecisionMade ? 'Audit Verdict Published' : 'Human-in-the-Loop Gate'}
                </span>
                <h2 className="mt-1 text-lg font-semibold text-white">
                  Geo-Verification &amp; NDVI Anomaly Dossier
                </h2>
              </div>

              {isDecisionMade ? (
                <button
                  onClick={reset}
                  aria-label="Close dossier"
                  className="rounded-lg border border-white/15 p-1.5 text-slate-300 hover:bg-white/10"
                >
                  <X className="h-4 w-4" />
                </button>
              ) : (
                <div className="mono flex items-center gap-1.5 rounded-full border border-amber-400/40 bg-amber-400/10 px-3 py-1 text-xs text-amber-300">
                  <Clock className="h-3.5 w-3.5" />
                  {timedOut ? 'ESCALATED' : `${mins}:${secs}`}
                </div>
              )}
            </div>

            {timedOut && !isDecisionMade && (
              <div className="mono mt-3 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                Timed out, escalated to senior analyst.
              </div>
            )}

            <div className="mt-4 space-y-3 text-sm">
              <div className="rounded-lg border border-white/10 bg-black/40 p-3">
                <div className="mono text-[10px] text-slate-400">CLAIM SUMMARY</div>
                <div className="mt-1 font-medium text-white">{claim.claimText}</div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div className="rounded-lg border border-white/10 bg-black/40 p-3">
                  <div className="mono text-[10px] text-slate-400">CLAIMED</div>
                  <div className="mono mt-1 text-base font-bold text-slate-100">
                    {claim.claimedValue} {claim.unit}
                  </div>
                </div>
                <div className="rounded-lg border border-white/10 bg-black/40 p-3">
                  <div className="mono text-[10px] text-slate-400">MEASURED</div>
                  <div className="mono mt-1 text-base font-bold text-cyan-300">
                    {claim.measuredValue} {claim.unit}
                  </div>
                </div>
                <div className="rounded-lg border border-white/10 bg-black/40 p-3">
                  <div className="mono text-[10px] text-slate-400">CONFIDENCE</div>
                  <div className="mono mt-1 text-base font-bold text-[#00ff9d]">
                    {claim.confidence}% ({sensor})
                  </div>
                </div>
              </div>

              {isDecisionMade && verdict && (
                <div className="flex items-center justify-between rounded-lg border border-white/15 bg-black/50 p-3">
                  <span
                    className={`mono rounded-md px-3 py-1 text-xs font-bold ${
                      verdict === 'VERIFIED'
                        ? 'bg-[#00ff9d]/20 text-[#00ff9d]'
                        : verdict === 'PARTIAL'
                          ? 'bg-[#ffb020]/20 text-[#ffb020]'
                          : 'bg-[#ff3b5c]/20 text-[#ff3b5c]'
                    }`}
                  >
                    VERDICT: {verdict}
                  </span>

                  <button
                    onClick={exportReport}
                    className="mono flex items-center gap-1.5 rounded-md border border-cyan-400/40 bg-cyan-400/10 px-3 py-1.5 text-xs text-cyan-300 hover:bg-cyan-400/20"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Export audit report
                  </button>
                </div>
              )}
            </div>

            {!isDecisionMade && (
              <div className="mt-6 flex flex-wrap items-center justify-end gap-2">
                <button
                  onClick={requestEvidence}
                  className="flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-white/10"
                >
                  <FileQuestion className="h-4 w-4" />
                  Request More Evidence
                </button>
                <button
                  onClick={reject}
                  className="flex items-center gap-1.5 rounded-lg border border-[#ff3b5c]/40 bg-[#ff3b5c]/15 px-3 py-2 text-xs font-semibold text-[#ff3b5c] hover:bg-[#ff3b5c]/25"
                >
                  <XCircle className="h-4 w-4" />
                  Reject
                </button>
                <button
                  onClick={approve}
                  className="flex items-center gap-1.5 rounded-lg bg-[#00ff9d] px-4 py-2 text-xs font-semibold text-[#0a0e14] hover:bg-[#00e68c]"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  Approve &amp; Publish Flag
                </button>
              </div>
            )}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
