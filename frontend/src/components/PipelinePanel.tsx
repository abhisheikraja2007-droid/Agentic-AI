import { useEffect, useRef } from 'react';
import { motion } from 'framer-motion';
import { Check, Play, RotateCcw } from 'lucide-react';
import { useAuditStore, type AuditStatus } from '../store/auditStore';

const STATUS_BADGE: Record<
  AuditStatus,
  { label: string; dotClass: string; textClass: string; bgClass: string }
> = {
  idle: {
    label: 'SYSTEM READY',
    dotClass: 'bg-[#00ff9d]',
    textClass: 'text-[#00ff9d]',
    bgClass: 'bg-[#00ff9d]/10 border-[#00ff9d]/30',
  },
  running: {
    label: 'RUNNING',
    dotClass: 'bg-[#22d3ee] animate-pulse',
    textClass: 'text-[#22d3ee]',
    bgClass: 'bg-[#22d3ee]/10 border-[#22d3ee]/30',
  },
  awaiting_approval: {
    label: 'AWAITING APPROVAL',
    dotClass: 'bg-[#ffb020] animate-pulse',
    textClass: 'text-[#ffb020]',
    bgClass: 'bg-[#ffb020]/10 border-[#ffb020]/30',
  },
  approved: {
    label: 'VERIFIED / APPROVED',
    dotClass: 'bg-[#00ff9d]',
    textClass: 'text-[#00ff9d]',
    bgClass: 'bg-[#00ff9d]/10 border-[#00ff9d]/30',
  },
  rejected: {
    label: 'FLAGGED / REJECTED',
    dotClass: 'bg-[#ff3b5c]',
    textClass: 'text-[#ff3b5c]',
    bgClass: 'bg-[#ff3b5c]/10 border-[#ff3b5c]/30',
  },
};

export default function PipelinePanel() {
  const { status, steps, logs, runAudit, reset } = useAuditStore();
  const logEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  const badge = STATUS_BADGE[status];
  const isRunning = status === 'running';

  return (
    <aside className="glass flex w-88 shrink-0 flex-col rounded-xl p-5 min-h-0">
      {/* Header & Status Badge */}
      <div className="flex items-center justify-between gap-2 border-b border-white/10 pb-3">
        <div>
          <h2 className="text-base font-semibold tracking-wide text-slate-100">
            Agent Pipeline
          </h2>
          <p className="mono text-[11px] text-slate-500">
            MULTI-STAGE VERIFICATION
          </p>
        </div>

        <span
          className={`mono inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-medium ${badge.bgClass} ${badge.textClass}`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${badge.dotClass}`} />
          {badge.label}
        </span>
      </div>

      {/* Controls */}
      <div className="mt-4 flex items-center gap-2">
        <button
          onClick={() => void runAudit()}
          disabled={isRunning}
          className="flex flex-1 items-center justify-center gap-2 rounded-lg bg-[#00ff9d] px-4 py-2.5 text-sm font-semibold text-[#0a0e14] transition hover:bg-[#00e68c] disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Play className="h-4 w-4 fill-current" />
          {isRunning ? 'Running...' : 'Run Audit'}
        </button>

        <button
          onClick={reset}
          title="Reset"
          className="flex items-center justify-center gap-1.5 rounded-lg border border-white/15 px-3 py-2.5 text-xs font-medium text-slate-300 transition hover:bg-white/10"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Reset
        </button>
      </div>

      {/* Vertical Node Graph */}
      <div className="mt-5 flex flex-col">
        {steps.map((step, idx) => {
          const isLast = idx === steps.length - 1;
          const isPending = step.state === 'pending';
          const isActive = step.state === 'active';
          const isDone = step.state === 'done';

          return (
            <div key={step.id} className="relative flex items-start gap-3 pb-5 last:pb-0">
              {/* Connecting line */}
              {!isLast && (
                <div
                  className={`absolute left-[13px] top-7 h-[calc(100%-18px)] w-[2px] ${
                    isDone ? 'bg-[#00ff9d]/50' : 'bg-white/10'
                  }`}
                />
              )}

              {/* Node circle */}
              <div className="relative z-10 flex h-7 w-7 shrink-0 items-center justify-center">
                {isActive && (
                  <motion.span
                    className="absolute inset-0 rounded-full bg-[#22d3ee]/40"
                    animate={{ scale: [1, 1.55, 1], opacity: [0.7, 0, 0.7] }}
                    transition={{
                      duration: 1.6,
                      repeat: Infinity,
                      ease: 'easeInOut',
                    }}
                  />
                )}

                <div
                  className={`relative flex h-7 w-7 items-center justify-center rounded-full border text-xs font-semibold transition-colors ${
                    isDone
                      ? 'border-[#00ff9d] bg-[#00ff9d]/15 text-[#00ff9d]'
                      : isActive
                        ? 'border-[#22d3ee] bg-[#22d3ee]/15 text-[#22d3ee] shadow-[0_0_12px_rgba(34,211,238,0.45)]'
                        : 'border-slate-600 bg-slate-900/60 text-slate-500'
                  }`}
                >
                  {isDone ? (
                    <Check className="h-3.5 w-3.5 stroke-[2.5]" />
                  ) : (
                    <span>{idx + 1}</span>
                  )}
                </div>
              </div>

              {/* Step Label */}
              <div className="flex min-w-0 flex-1 items-center justify-between pt-1">
                <span
                  className={`text-sm font-medium ${
                    isPending
                      ? 'text-slate-500'
                      : isActive
                        ? 'text-[#22d3ee]'
                        : 'text-slate-100'
                  }`}
                >
                  {step.label}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Scrollable Log Console */}
      <div className="mt-5 flex min-h-0 flex-1 flex-col border-t border-white/10 pt-4">
        <div className="mb-2 flex items-center justify-between">
          <span className="mono text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Execution Logs
          </span>
          <span className="mono text-[10px] text-slate-500">
            {logs.length} {logs.length === 1 ? 'entry' : 'entries'}
          </span>
        </div>

        <div className="mono flex-1 overflow-y-auto rounded-lg border border-white/10 bg-black/40 p-3 text-[11px] leading-relaxed text-slate-300">
          {logs.length === 0 ? (
            <div className="text-slate-600">
              &gt; Waiting for audit trigger...
            </div>
          ) : (
            logs.map((log, i) => (
              <div key={i} className="mb-1.5 flex gap-2 last:mb-0">
                <span className="shrink-0 text-slate-500">[{log.time}]</span>
                <span className="shrink-0 text-[#00ff9d]">&gt;</span>
                <span className="break-words text-slate-200">{log.text}</span>
              </div>
            ))
          )}
          <div ref={logEndRef} />
        </div>
      </div>
    </aside>
  );
}
