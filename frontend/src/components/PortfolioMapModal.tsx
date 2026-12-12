import { X } from 'lucide-react';
import { CATEGORY_LIST, type CategoryId } from '../mock/auditData';
import { useAuditStore } from '../store/auditStore';

export default function PortfolioMapModal({ onClose }: { onClose: () => void }) {
  const { setCategory, runAudit } = useAuditStore();

  const handleSelect = (id: CategoryId) => {
    setCategory(id);
    onClose();
    void runAudit();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6 backdrop-blur-sm">
      <div className="glass relative flex h-[78vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-[#0a0e14]">
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3">
          <div>
            <span className="mono text-[10px] text-cyan-300">
              PORTFOLIO &amp; RISK GLOBE (INDIA AOI)
            </span>
            <h3 className="text-sm font-semibold text-white">
              Click any flagged site to fly in and start audit
            </h3>
          </div>
          <button
            onClick={onClose}
            aria-label="Close portfolio map"
            className="rounded-lg border border-white/15 p-1.5 text-slate-300 hover:bg-white/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid flex-1 grid-cols-1 md:grid-cols-2 gap-4 p-5 overflow-y-auto">
          {/* Stylized India AOI SVG */}
          <div className="flex items-center justify-center rounded-xl border border-white/10 bg-black/40 p-4">
            <svg viewBox="0 0 300 320" className="h-full max-h-96 w-full">
              <path
                d="M120,25 L165,30 L195,65 L235,105 L265,115 L250,145 L215,155 L195,215 L155,295 L125,290 L100,225 L65,175 L45,135 L75,95 L95,55 Z"
                fill="rgba(34,211,238,0.06)"
                stroke="rgba(34,211,238,0.35)"
                strokeWidth="1.5"
              />
              {CATEGORY_LIST.map((cat, idx) => {
                const cx = 90 + ((cat.lng - 68) / 22) * 140;
                const cy = 270 - ((cat.lat - 8) / 26) * 220;
                return (
                  <g
                    key={cat.id}
                    onClick={() => handleSelect(cat.id)}
                    className="cursor-pointer"
                  >
                    <line
                      x1="150"
                      y1="150"
                      x2={cx}
                      y2={cy}
                      stroke={cat.accentColor}
                      strokeOpacity="0.35"
                      strokeDasharray="3 3"
                    />
                    <circle
                      cx={cx}
                      cy={cy}
                      r={6 + (idx % 2)}
                      fill={cat.accentColor}
                    />
                    <text
                      x={cx + 9}
                      y={cy + 3}
                      fill="#e2e8f0"
                      fontSize="9"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {cat.shortLabel}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Site List */}
          <div className="space-y-2.5 overflow-y-auto">
            {CATEGORY_LIST.map((cat) => (
              <button
                key={cat.id}
                onClick={() => handleSelect(cat.id)}
                className="flex w-full items-center justify-between rounded-xl border border-white/10 bg-white/5 p-3 text-left transition hover:border-cyan-400/40 hover:bg-white/10"
              >
                <div>
                  <div className="text-sm font-semibold text-white">
                    {cat.company}
                  </div>
                  <div className="mono text-[11px] text-slate-400">
                    {cat.location} • {cat.coordinates}
                  </div>
                </div>
                <span
                  className="mono rounded-full px-2.5 py-0.5 text-[10px] font-semibold"
                  style={{
                    backgroundColor: `${cat.accentColor}20`,
                    color: cat.accentColor,
                  }}
                >
                  {cat.shortLabel}
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
