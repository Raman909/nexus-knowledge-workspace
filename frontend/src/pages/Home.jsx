import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { useApp } from '../context/AppContext.jsx';
import ChatPanel from '../components/ChatPanel.jsx';
import GraphViewer from '../components/GraphViewer.jsx';
import ResearchPanel from '../components/ResearchPanel.jsx';
import TracePanel from '../components/TracePanel.jsx';
import UploadPanel from '../components/UploadPanel.jsx';

function ProviderBadge() {
  const [health, setHealth] = useState(null);
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ llm: { provider: 'offline' } }));
  }, []);
  const llm = health?.llm;
  const provider = llm?.provider || '...';
  const isHF = provider === 'huggingface';
  const isGemini = provider === 'gemini';
  const dot = isHF ? '🟢' : isGemini ? '🔵' : '⚪';
  const label = isHF ? 'HuggingFace' : isGemini ? 'Gemini' : provider;
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800/60 px-3 py-1 text-xs text-slate-300"
      title={llm?.model ? `${label} · ${llm.model} (${llm.status})` : 'provider'}
    >
      <span>{dot}</span>
      <span className="font-medium">{label}</span>
      {llm?.model && <span className="text-slate-500 hidden sm:inline">· {llm.model}</span>}
    </span>
  );
}

const TABS = [
  { id: 'research', label: 'Research' },
  { id: 'chat', label: 'Chat' },
  { id: 'graph', label: 'Graph' },
];

export default function Home() {
  const { openUpload } = useApp();
  const [tab, setTab] = useState('chat');

  return (
    <div className="h-screen flex flex-col bg-slate-950">
      {/* Toolbar */}
      <header className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-lg">🧠</span>
          <h1 className="text-sm font-semibold tracking-wide text-slate-100">
            Intelligence Workspace
          </h1>
        </div>

        {/* Mobile tab switcher */}
        <nav className="flex gap-1 lg:hidden">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`rounded px-2.5 py-1 text-xs ${
                tab === t.id ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>

        <div className="flex items-center gap-3">
          <ProviderBadge />
          <button
            onClick={openUpload}
            className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
          >
            + Upload
          </button>
        </div>
      </header>

      {/* Main 3-column layout (collapses to tabs below lg) */}
      <main className="flex-1 min-h-0 lg:grid lg:grid-cols-[300px_minmax(0,1fr)_380px] lg:gap-px lg:bg-slate-800">
        <section
          className={`bg-slate-900 overflow-y-auto h-full ${tab === 'research' ? 'block' : 'hidden'} lg:block`}
        >
          <ResearchPanel />
        </section>
        <section
          className={`bg-slate-900 h-full min-h-0 ${tab === 'chat' ? 'flex' : 'hidden'} lg:flex flex-col`}
        >
          <ChatPanel />
        </section>
        <section
          className={`bg-slate-900 h-full min-h-0 ${tab === 'graph' ? 'block' : 'hidden'} lg:block`}
        >
          <GraphViewer />
        </section>
      </main>

      {/* Overlays */}
      <UploadPanel />
      <TracePanel />
    </div>
  );
}
