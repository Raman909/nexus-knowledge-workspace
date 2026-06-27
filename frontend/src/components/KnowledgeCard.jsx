import { useState } from 'react';
import { useApp } from '../context/AppContext.jsx';

function confidenceTone(c) {
  if (c > 0.8) return { label: 'High', cls: 'bg-emerald-600' };
  if (c >= 0.5) return { label: 'Medium', cls: 'bg-amber-600' };
  return { label: 'Low', cls: 'bg-red-600' };
}

export default function KnowledgeCard({ msg }) {
  const { openTrace } = useApp();
  const [showSources, setShowSources] = useState(false);
  const c = typeof msg.confidence === 'number' ? msg.confidence : 0;
  const tone = confidenceTone(c);
  const sources = msg.sources || [];
  const contradictions = msg.contradictions_found || [];

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-800/50 p-3">
      <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-100">{msg.response}</p>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium text-white ${tone.cls}`}>
          {tone.label} confidence · {(c * 100).toFixed(0)}%
        </span>
        {sources.length > 0 && (
          <button
            onClick={() => setShowSources((v) => !v)}
            className="rounded border border-slate-700 px-2 py-0.5 text-[10px] text-slate-300 hover:bg-slate-700"
          >
            {showSources ? 'Hide' : 'Sources'} ({sources.length})
          </button>
        )}
        {msg.response_id && (
          <button
            onClick={() => openTrace(msg.response_id)}
            className="rounded border border-indigo-700 px-2 py-0.5 text-[10px] text-indigo-300 hover:bg-indigo-900/40"
          >
            Knowledge trace
          </button>
        )}
      </div>

      {contradictions.length > 0 && (
        <div className="mt-2 rounded-md border border-red-900/60 bg-red-950/40 p-2 text-[11px] text-red-300">
          ⚠ {contradictions.length} contradiction(s) in the knowledge base:
          <ul className="mt-1 space-y-0.5">
            {contradictions.slice(0, 3).map((ct, i) => (
              <li key={i}>• {ct.description}</li>
            ))}
          </ul>
        </div>
      )}

      {showSources && sources.length > 0 && (
        <ul className="mt-2 space-y-1 border-t border-slate-700 pt-2">
          {sources.map((s, i) => (
            <li key={i} className="truncate text-[11px]">
              {s.startsWith('http') ? (
                <a href={s} target="_blank" rel="noreferrer" className="text-indigo-400 hover:underline">
                  {s}
                </a>
              ) : (
                <span className="text-slate-400">{s}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
