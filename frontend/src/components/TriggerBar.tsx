import { useEffect, useState } from 'react';
import { Command, FileUp } from 'lucide-react';
import { useAuditStore } from '../store/auditStore';
import type { CategoryId } from '../mock/auditData';

function parseCommand(input: string): {
  category: CategoryId;
  company?: string;
  location?: string;
} {
  const lower = input.toLowerCase();
  let category: CategoryId = 'afforestation';
  if (lower.includes('solar') || lower.includes('wind') || lower.includes('mw')) {
    category = 'renewable-energy';
  } else if (lower.includes('deforest') || lower.includes('timber')) {
    category = 'deforestation';
  } else if (lower.includes('water') || lower.includes('lake')) {
    category = 'water-conservation';
  } else if (lower.includes('credit') || lower.includes('vcs')) {
    category = 'carbon-credits';
  } else if (lower.includes('emission') || lower.includes('cement')) {
    category = 'carbon-emission-reduction';
  }

  const inMatch = input.match(/\bin\s+([A-Za-z\s]+)$/i);
  const location = inMatch ? inMatch[1].trim() : undefined;
  const company = input
    .replace(/^audit\s+/i, '')
    .replace(/\bin\s+[A-Za-z\s]+$/i, '')
    .trim();

  return { category, company: company || undefined, location };
}

export default function TriggerBar() {
  const { loadPreset, runAudit } = useAuditStore();
  const [openCmd, setOpenCmd] = useState(false);
  const [cmdText, setCmdText] = useState('');

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpenCmd((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!cmdText.trim()) return;
    const parsed = parseCommand(cmdText);
    loadPreset(parsed.category, parsed.company, parsed.location);
    setOpenCmd(false);
    setCmdText('');
    void runAudit();
  };

  return (
    <>
      <div className="flex items-center gap-2">
        <button
          onClick={() => setOpenCmd(true)}
          className="mono flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/5 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/10"
        >
          <Command className="h-3.5 w-3.5 text-cyan-300" />
          New Audit (Ctrl+K)
        </button>

        <label className="mono flex cursor-pointer items-center gap-1.5 rounded-lg border border-white/15 bg-white/5 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/10">
          <FileUp className="h-3.5 w-3.5 text-[#00ff9d]" />
          BRSR PDF
          <input
            type="file"
            accept=".pdf"
            className="hidden"
            onChange={() => void runAudit()}
          />
        </label>
      </div>

      {openCmd && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 pt-24 backdrop-blur-sm"
          onClick={() => setOpenCmd(false)}
        >
          <form
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleSubmit}
            className="glass w-full max-w-lg rounded-xl border border-cyan-400/40 bg-[#0d131c] p-4 shadow-2xl"
          >
            <div className="mono mb-2 text-[11px] text-cyan-300">
              COMMAND BAR — e.g. &quot;Audit Tata Power captive solar in Gujarat&quot;
            </div>
            <input
              autoFocus
              value={cmdText}
              onChange={(e) => setCmdText(e.target.value)}
              placeholder="Type company, claim, and location..."
              className="mono w-full rounded-lg border border-white/15 bg-black/50 px-3 py-2 text-sm text-white outline-none focus:border-cyan-400"
            />
          </form>
        </div>
      )}
    </>
  );
}
