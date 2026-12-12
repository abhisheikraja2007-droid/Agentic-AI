import { useEffect, useState } from 'react';
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  BarChart,
  Bar,
  CartesianGrid,
} from 'recharts';
import { Terminal, BarChart3 } from 'lucide-react';
import { useAuditStore } from '../store/auditStore';

export default function EvidencePanel() {
  const [tab, setTab] = useState<'sandbox' | 'evidence'>('sandbox');
  const { claim, steps } = useAuditStore();
  const [visibleLines, setVisibleLines] = useState(0);

  const sandboxActive =
    steps.find((s) => s.id === 'sandbox_ndvi')?.state === 'active';
  const sandboxDone =
    steps.find((s) => s.id === 'sandbox_ndvi')?.state === 'done';

  useEffect(() => {
    if (sandboxActive) {
      setVisibleLines(1);
      const id = window.setInterval(() => {
        setVisibleLines((v) =>
          v < claim.pythonScript.length ? v + 1 : v
        );
      }, 350);
      return () => window.clearInterval(id);
    }
    if (sandboxDone) {
      setVisibleLines(claim.pythonScript.length);
    }
  }, [sandboxActive, sandboxDone, claim.pythonScript.length]);

  const compareData = [
    { name: 'Claimed', value: claim.claimedValue },
    { name: 'Measured', value: claim.measuredValue },
  ];

  return (
    <section className="glass mx-3 mb-3 flex h-52 shrink-0 flex-col rounded-xl overflow-hidden">
      <div className="flex items-center justify-between border-b border-white/10 px-4 py-2">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setTab('sandbox')}
            className={`mono flex items-center gap-1.5 rounded-md px-3 py-1 text-xs transition ${
              tab === 'sandbox'
                ? 'bg-cyan-400/15 text-cyan-300 border border-cyan-400/40'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Terminal className="h-3.5 w-3.5" />
            Sandbox (rasterio/numpy)
          </button>

          <button
            onClick={() => setTab('evidence')}
            className={`mono flex items-center gap-1.5 rounded-md px-3 py-1 text-xs transition ${
              tab === 'evidence'
                ? 'bg-[#00ff9d]/15 text-[#00ff9d] border border-[#00ff9d]/40'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <BarChart3 className="h-3.5 w-3.5" />
            Evidence & Charts
          </button>
        </div>

        <span className="mono text-[10px] text-slate-500">
          {claim.company} • {claim.location}
        </span>
      </div>

      <div className="flex-1 min-h-0 p-3 overflow-hidden">
        {tab === 'sandbox' ? (
          <div className="mono grid h-full grid-cols-2 gap-3 text-[11px]">
            <div className="overflow-y-auto rounded-lg border border-white/10 bg-black/50 p-3 text-cyan-200">
              <div className="mb-1 text-[10px] text-slate-500">
                # ndvi_verify.py
              </div>
              {claim.pythonScript
                .slice(0, sandboxActive || sandboxDone ? visibleLines : claim.pythonScript.length)
                .map((line, i) => (
                  <div key={i} className="leading-relaxed">
                    <span className="mr-2 text-slate-600">{i + 1}</span>
                    {line}
                  </div>
                ))}
            </div>

            <div className="overflow-y-auto rounded-lg border border-white/10 bg-black/50 p-3 text-[#00ff9d]">
              <div className="mb-1 text-[10px] text-slate-500">
                # stdout
              </div>
              {(sandboxDone || sandboxActive) ? (
                claim.pythonOutput.map((line, i) => (
                  <div key={i} className="leading-relaxed">
                    &gt; {line}
                  </div>
                ))
              ) : (
                <div className="text-slate-600">&gt; Run audit to execute script...</div>
              )}
            </div>
          </div>
        ) : (
          <div className="grid h-full grid-cols-3 gap-3">
            {/* NDVI by Year */}
            <div className="flex flex-col rounded-lg border border-white/10 bg-black/30 p-2">
              <span className="mono mb-1 text-[10px] text-slate-400">
                NDVI Trajectory (2023–2026)
              </span>
              <div className="flex-1 min-h-0">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={claim.ndviByYear}>
                    <CartesianGrid stroke="rgba(255,255,255,0.06)" />
                    <XAxis dataKey="year" stroke="#64748b" fontSize={10} />
                    <YAxis stroke="#64748b" fontSize={10} domain={[0, 0.8]} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0a0e14',
                        border: '1px solid rgba(255,255,255,0.15)',
                        fontSize: 11,
                      }}
                    />
                    <Line
                      type="monotone"
                      dataKey="ndvi"
                      stroke={claim.accentColor}
                      strokeWidth={2}
                      dot={{ r: 3 }}
                    />
                    <Line
                      type="monotone"
                      dataKey="baseline"
                      stroke="#64748b"
                      strokeDasharray="4 4"
                      dot={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Claimed vs Measured */}
            <div className="flex flex-col rounded-lg border border-white/10 bg-black/30 p-2">
              <span className="mono mb-1 text-[10px] text-slate-400">
                Claimed vs Measured ({claim.unit})
              </span>
              <div className="flex-1 min-h-0">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={compareData}>
                    <CartesianGrid stroke="rgba(255,255,255,0.06)" />
                    <XAxis dataKey="name" stroke="#64748b" fontSize={10} />
                    <YAxis stroke="#64748b" fontSize={10} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0a0e14',
                        border: '1px solid rgba(255,255,255,0.15)',
                        fontSize: 11,
                      }}
                    />
                    <Bar dataKey="value" fill={claim.accentColor} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Histogram */}
            <div className="flex flex-col rounded-lg border border-white/10 bg-black/30 p-2">
              <span className="mono mb-1 text-[10px] text-slate-400">
                NDVI Change Histogram
              </span>
              <div className="flex-1 min-h-0">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={claim.histogram}>
                    <CartesianGrid stroke="rgba(255,255,255,0.06)" />
                    <XAxis dataKey="range" stroke="#64748b" fontSize={10} />
                    <YAxis stroke="#64748b" fontSize={10} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0a0e14',
                        border: '1px solid rgba(255,255,255,0.15)',
                        fontSize: 11,
                      }}
                    />
                    <Bar dataKey="count" fill="#22d3ee" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
