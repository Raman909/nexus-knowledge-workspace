import { useEffect, useState } from 'react';
import { useApp } from '../context/AppContext.jsx';
import { useResearchPoll } from '../lib/useResearchPoll.js';

const STEP_ICON = {
  pending: '○',
  running: '◐',
  completed: '●',
  error: '✕',
};
const STEP_COLOR = {
  pending: 'text-slate-500',
  running: 'text-amber-400 animate-pulse',
  completed: 'text-emerald-400',
  error: 'text-red-400',
};

function Section({ title, items }) {
  if (!items || items.length === 0) return null;
  return (
    <div className="mt-3">
      <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-400">{title}</h4>
      <ul className="mt-1 space-y-1">
        {items.map((it, i) => (
          <li key={i} className="text-xs text-slate-300 leading-snug">
            • {it}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ResearchPanel() {
  const [topic, setTopic] = useState('');
  const { status, steps, result, error, start } = useResearchPoll();
  const { refreshGraph } = useApp();
  const running = status === 'running';

  useEffect(() => {
    if (status === 'completed') refreshGraph();
  }, [status, refreshGraph]);

  const submit = (e) => {
    e.preventDefault();
    if (topic.trim() && !running) start(topic.trim());
  };

  return (
    <div className="p-4">
      <h2 className="text-sm font-semibold text-slate-200">Autonomous Research</h2>
      <p className="mt-1 text-xs text-slate-500">
        Searches the web, extracts knowledge into the graph, and synthesizes.
      </p>

      <form onSubmit={submit} className="mt-3">
        <input
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
          placeholder="e.g. CRISPR gene editing risks"
          className="w-full rounded-md border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={running || !topic.trim()}
          className="mt-2 w-full rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {running ? 'Researching…' : 'Start Research'}
        </button>
      </form>

      {steps.length > 0 && (
        <div className="mt-4 rounded-md border border-slate-800 bg-slate-800/40 p-3">
          <ul className="space-y-1.5">
            {steps.map((s, i) => (
              <li key={i} className="flex items-center gap-2 text-xs">
                <span className={STEP_COLOR[s.state] || 'text-slate-500'}>
                  {STEP_ICON[s.state] || '○'}
                </span>
                <span className={s.state === 'completed' ? 'text-slate-300' : 'text-slate-400'}>
                  {s.label}
                </span>
                {s.detail && <span className="ml-auto text-[10px] text-slate-500">{s.detail}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {error && (
        <div className="mt-3 rounded-md border border-red-900/60 bg-red-950/40 p-2 text-xs text-red-300">
          {error}
        </div>
      )}

      {result && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold text-slate-200">Synthesis</h3>
          {typeof result.confidence_breakdown?.overall === 'number' && (
            <div className="mt-1 text-xs text-slate-500">
              Overall confidence: {(result.confidence_breakdown.overall * 100).toFixed(0)}% ·{' '}
              {result.confidence_breakdown.node_count} items
            </div>
          )}
          {result.executive_summary && (
            <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-slate-300">
              {result.executive_summary}
            </p>
          )}
          <Section title="Key Entities" items={result.key_entities} />
          <Section title="Key Facts" items={result.key_facts} />
          <Section title="Insights" items={result.insights} />
          <Section title="Open Questions" items={result.open_questions} />
        </div>
      )}
    </div>
  );
}
