import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { useApp } from '../context/AppContext.jsx';

export default function UploadPanel() {
  const { uploadOpen, closeUpload, refreshGraph } = useApp();
  const [dragging, setDragging] = useState(false);
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && closeUpload();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [closeUpload]);

  if (!uploadOpen) return null;

  const run = async (fn) => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await fn();
      setResult(res);
      refreshGraph();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) run(() => api.uploadFile(file));
  };

  const onPick = (e) => {
    const file = e.target.files?.[0];
    if (file) run(() => api.uploadFile(file));
  };

  const submitUrl = (e) => {
    e.preventDefault();
    if (url.trim()) run(() => api.uploadUrl(url.trim()));
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onClick={closeUpload}
    >
      <div
        className="w-full max-w-md rounded-lg border border-slate-700 bg-slate-900 p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">Upload Knowledge</h2>
          <button onClick={closeUpload} className="text-slate-500 hover:text-slate-300">
            ✕
          </button>
        </div>

        {/* Drag & drop */}
        <label
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={`mt-4 flex cursor-pointer flex-col items-center justify-center rounded-md border-2 border-dashed p-6 text-center text-xs ${
            dragging ? 'border-indigo-500 bg-indigo-950/30' : 'border-slate-700'
          }`}
        >
          <span className="text-slate-300">Drop a file here, or click to choose</span>
          <span className="mt-1 text-[10px] text-slate-500">PDF · DOCX · TXT · MD</span>
          <input
            type="file"
            accept=".pdf,.docx,.txt,.md,.markdown"
            className="hidden"
            onChange={onPick}
          />
        </label>

        <div className="my-3 text-center text-[10px] uppercase text-slate-600">or</div>

        {/* URL */}
        <form onSubmit={submitUrl} className="flex gap-2">
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://example.com/article"
            className="flex-1 rounded-md border border-slate-700 bg-slate-800 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !url.trim()}
            className="rounded-md bg-indigo-600 px-3 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            Add
          </button>
        </form>

        {busy && <div className="mt-3 text-xs text-slate-400">Processing…</div>}
        {error && <div className="mt-3 text-xs text-red-400">{error}</div>}

        {result && (
          <div className="mt-4 rounded-md border border-slate-800 bg-slate-800/40 p-3 text-xs">
            <p className="text-slate-200">{result.summary_of_learning}</p>
            <div className="mt-2 flex gap-3 text-[11px] text-slate-400">
              <span className="text-emerald-400">+{result.nodes_added} new</span>
              <span className="text-amber-400">{result.nodes_updated} reinforced</span>
              {result.contradictions_detected?.length > 0 && (
                <span className="text-red-400">
                  {result.contradictions_detected.length} contradictions
                </span>
              )}
            </div>
            {result.ignored_content?.length > 0 && (
              <div className="mt-2 text-[10px] text-slate-500">
                Ignored {result.ignored_content.length} noisy element(s).
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
