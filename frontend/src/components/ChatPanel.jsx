import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { useApp } from '../context/AppContext.jsx';
import KnowledgeCard from './KnowledgeCard.jsx';

export default function ChatPanel() {
  const { messages, addMessage, refreshGraph } = useApp();
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  const send = async (e) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;
    setDraft('');
    addMessage({ role: 'user', text });
    setSending(true);
    try {
      const res = await api.chat(text);
      addMessage({ role: 'assistant', ...res });
      refreshGraph();
    } catch (err) {
      addMessage({ role: 'assistant', response: `Error: ${err}`, confidence: 0 });
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex-1 min-h-0 space-y-3 overflow-y-auto p-4">
        {messages.length === 0 && (
          <div className="mx-auto mt-10 max-w-sm text-center text-sm text-slate-500">
            Ask a question grounded in your knowledge base. Run a research topic or upload a
            document first to populate it.
          </div>
        )}
        {messages.map((m, i) =>
          m.role === 'user' ? (
            <div key={i} className="flex justify-end">
              <div className="max-w-[80%] rounded-lg bg-indigo-600 px-3 py-2 text-sm text-white">
                {m.text}
              </div>
            </div>
          ) : (
            <div key={i} className="max-w-[90%]">
              <KnowledgeCard msg={m} />
            </div>
          ),
        )}
        {sending && (
          <div className="max-w-[90%] rounded-lg border border-slate-800 bg-slate-800/50 px-3 py-2 text-sm text-slate-400">
            <span className="animate-pulse">Thinking…</span>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form onSubmit={send} className="border-t border-slate-800 p-3">
        <div className="flex gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Ask the knowledge base…"
            className="flex-1 rounded-md border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            Send
          </button>
        </div>
      </form>
    </div>
  );
}
