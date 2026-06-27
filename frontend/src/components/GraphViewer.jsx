import { useEffect, useMemo, useRef, useState } from 'react';
import ForceGraph2D from 'react-force-graph-2d';
import { api } from '../api.js';
import { useApp } from '../context/AppContext.jsx';

const TYPE_COLORS = {
  entity: '#3b82f6',
  fact: '#22c55e',
  insight: '#eab308',
  contradiction: '#ef4444',
  decision: '#a855f7',
  question: '#f97316',
  evidence: '#14b8a6',
};
const DEPRECATED_COLOR = '#6b7280';

function colorFor(node) {
  if (node.deprecated) return DEPRECATED_COLOR;
  return TYPE_COLORS[node.type] || '#94a3b8';
}

const LEGEND = ['entity', 'fact', 'insight', 'contradiction', 'decision', 'question', 'evidence'];

export default function GraphViewer() {
  const { graphData, refreshGraph, selectedNodeId, setSelectedNodeId } = useApp();
  const wrapRef = useRef(null);
  const [dims, setDims] = useState({ w: 360, h: 400 });
  const [hidden, setHidden] = useState(() => new Set());
  const [topicFilter, setTopicFilter] = useState('');
  const [detail, setDetail] = useState(null);

  useEffect(() => {
    refreshGraph();
  }, [refreshGraph]);

  // Resize observer to size the canvas to its container.
  useEffect(() => {
    if (!wrapRef.current) return;
    const el = wrapRef.current;
    const ro = new ResizeObserver(() => {
      setDims({ w: el.clientWidth, h: el.clientHeight });
    });
    ro.observe(el);
    setDims({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  // Fetch details when a node is selected (drives cross-highlight from anywhere).
  useEffect(() => {
    if (!selectedNodeId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    api
      .node(selectedNodeId)
      .then((d) => !cancelled && setDetail(d))
      .catch(() => !cancelled && setDetail(null));
    return () => {
      cancelled = true;
    };
  }, [selectedNodeId]);

  const data = useMemo(() => {
    const tf = topicFilter.trim().toLowerCase();
    const nodes = (graphData.nodes || []).filter((n) => {
      if (hidden.has(n.type)) return false;
      if (tf) {
        const inTopics = (n.topics || []).some((t) => t.toLowerCase().includes(tf));
        const inContent = (n.content || '').toLowerCase().includes(tf);
        if (!inTopics && !inContent) return false;
      }
      return true;
    });
    const ids = new Set(nodes.map((n) => n.id));
    const links = (graphData.edges || [])
      .filter((e) => ids.has(e.source) && ids.has(e.target))
      .map((e) => ({ ...e }));
    return { nodes: nodes.map((n) => ({ ...n })), links };
  }, [graphData, hidden, topicFilter]);

  const toggleType = (t) =>
    setHidden((prev) => {
      const next = new Set(prev);
      next.has(t) ? next.delete(t) : next.add(t);
      return next;
    });

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2">
        <h2 className="text-sm font-semibold text-slate-200">Knowledge Graph</h2>
        <span className="text-[10px] text-slate-500">
          {data.nodes.length} nodes · {data.links.length} edges
        </span>
      </div>

      {/* Filters / legend */}
      <div className="border-b border-slate-800 px-3 py-2">
        <input
          value={topicFilter}
          onChange={(e) => setTopicFilter(e.target.value)}
          placeholder="Filter by topic / text…"
          className="mb-2 w-full rounded border border-slate-700 bg-slate-800 px-2 py-1 text-xs text-slate-100 placeholder-slate-500 focus:outline-none"
        />
        <div className="flex flex-wrap gap-1.5">
          {LEGEND.map((t) => (
            <button
              key={t}
              onClick={() => toggleType(t)}
              className={`flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] ${
                hidden.has(t) ? 'opacity-40' : ''
              } hover:bg-slate-800`}
            >
              <span
                className="inline-block h-2 w-2 rounded-full"
                style={{ background: TYPE_COLORS[t] }}
              />
              {t}
            </button>
          ))}
        </div>
      </div>

      {/* Canvas */}
      <div ref={wrapRef} className="relative flex-1 min-h-0">
        {data.nodes.length === 0 ? (
          <div className="flex h-full items-center justify-center px-6 text-center text-xs text-slate-500">
            No knowledge yet. Run a research topic or upload a document.
          </div>
        ) : (
          <ForceGraph2D
            width={dims.w}
            height={dims.h}
            graphData={data}
            backgroundColor="#0f172a"
            nodeId="id"
            nodeLabel={(n) => `${n.type}: ${(n.content || '').slice(0, 120)}`}
            nodeColor={colorFor}
            nodeRelSize={5}
            linkColor={() => 'rgba(148,163,184,0.25)'}
            linkDirectionalArrowLength={3}
            linkDirectionalArrowRelPos={1}
            cooldownTicks={100}
            onNodeClick={(n) => setSelectedNodeId(n.id)}
            onBackgroundClick={() => setSelectedNodeId(null)}
            nodeCanvasObjectMode={() => 'after'}
            nodeCanvasObject={(node, ctx) => {
              if (node.id === selectedNodeId) {
                ctx.beginPath();
                ctx.arc(node.x, node.y, 8, 0, 2 * Math.PI);
                ctx.strokeStyle = '#ffffff';
                ctx.lineWidth = 1.5;
                ctx.stroke();
              }
            }}
          />
        )}

        {/* Node detail overlay */}
        {detail?.node && (
          <div className="absolute bottom-2 left-2 right-2 max-h-[45%] overflow-y-auto rounded-md border border-slate-700 bg-slate-900/95 p-3 text-xs shadow-lg">
            <div className="flex items-start justify-between">
              <span
                className="rounded px-1.5 py-0.5 text-[10px] font-medium text-white"
                style={{ background: colorFor(detail.node) }}
              >
                {detail.node.type}
              </span>
              <button
                onClick={() => setSelectedNodeId(null)}
                className="text-slate-500 hover:text-slate-300"
              >
                ✕
              </button>
            </div>
            <p className="mt-1.5 text-slate-200">{detail.node.content}</p>
            <p className="mt-1 text-[10px] text-slate-500">
              confidence {(Number(detail.node.confidence || 0) * 100).toFixed(0)}%
              {detail.node.deprecated ? ' · deprecated' : ''}
            </p>
            {detail.neighbors?.length > 0 && (
              <div className="mt-2">
                <span className="text-[10px] uppercase text-slate-500">Neighbors</span>
                <ul className="mt-1 space-y-0.5">
                  {detail.neighbors.slice(0, 6).map((nb, i) => (
                    <li key={i} className="truncate text-slate-400">
                      <span className="text-slate-600">{nb.relationship} →</span>{' '}
                      {nb.node?.content}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
