import { useEffect } from 'react';
import { useApp } from '../context/AppContext.jsx';

export default function TracePanel() {
  const { trace, closeTrace, setSelectedNodeId } = useApp();
  const { open, data, loading } = trace;

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && closeTrace();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [closeTrace]);

  return (
    <>
      {/* Backdrop */}
      <div
        onClick={closeTrace}
        className={`fixed inset-0 z-40 bg-black/50 transition-opacity ${
          open ? 'opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />
      {/* Drawer */}
      <aside
        className={`fixed right-0 top-0 z-50 h-full w-[90%] max-w-[480px] overflow-y-auto border-l border-slate-800 bg-slate-900 shadow-2xl transition-transform ${
          open ? 'translate-x-0' : 'translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800 p-4">
          <h2 className="text-sm font-semibold text-slate-200">Knowledge Trace</h2>
          <button onClick={closeTrace} className="text-slate-500 hover:text-slate-300">
            ✕
          </button>
        </div>

        <div className="p-4">
          {loading && <div className="text-sm text-slate-500">Loading trace…</div>}
          {data?.error && <div className="text-sm text-red-400">{data.error}</div>}

          {data && !data.error && (
            <div className="space-y-4">
              <div>
                <h3 className="text-[10px] uppercase tracking-wide text-slate-500">Response</h3>
                <p className="mt-1 whitespace-pre-wrap text-xs text-slate-300">{data.response}</p>
                {typeof data.confidence === 'number' && (
                  <p className="mt-1 text-[10px] text-slate-500">
                    confidence {(data.confidence * 100).toFixed(0)}%
                  </p>
                )}
              </div>

              <div>
                <h3 className="text-[10px] uppercase tracking-wide text-slate-500">
                  Knowledge Nodes Used
                </h3>
                {(!data.knowledge_nodes || data.knowledge_nodes.length === 0) && (
                  <p className="mt-1 text-xs text-slate-500">No nodes recorded.</p>
                )}
                <div className="mt-2 space-y-3">
                  {(data.knowledge_nodes || []).map((kn, i) => (
                    <div key={i} className="rounded-md border border-slate-800 bg-slate-800/40 p-2">
                      <button
                        onClick={() => setSelectedNodeId(kn.node?.node_id)}
                        className="text-left text-xs font-medium text-indigo-300 hover:underline"
                      >
                        {kn.node?.type}: {kn.node?.content}
                      </button>

                      {kn.evidence?.length > 0 && (
                        <div className="mt-1.5 border-l-2 border-slate-700 pl-2">
                          <span className="text-[10px] uppercase text-slate-500">Evidence</span>
                          {kn.evidence.map((ev, j) => (
                            <div key={j} className="mt-1 text-[11px] text-slate-400">
                              “{ev.content}”
                            </div>
                          ))}
                        </div>
                      )}

                      {kn.all_source_urls?.length > 0 && (
                        <div className="mt-1.5">
                          <span className="text-[10px] uppercase text-slate-500">Sources</span>
                          <ul className="mt-0.5 space-y-0.5">
                            {kn.all_source_urls.map((s, k) => (
                              <li key={k} className="truncate text-[11px]">
                                {s.startsWith('http') ? (
                                  <a
                                    href={s}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="text-indigo-400 hover:underline"
                                  >
                                    {s}
                                  </a>
                                ) : (
                                  <span className="text-slate-500">{s}</span>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
