import { createContext, useCallback, useContext, useMemo, useState } from 'react';
import { api, getSessionId } from '../api.js';

const AppContext = createContext(null);

export function AppProvider({ children }) {
  const [messages, setMessages] = useState([]);
  const [graphData, setGraphData] = useState({ nodes: [], edges: [] });
  // selectedNodeId is the single source of truth for highlight; both
  // GraphViewer and TracePanel read/write it so they cross-highlight.
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [trace, setTrace] = useState({ open: false, data: null, loading: false });
  const [uploadOpen, setUploadOpen] = useState(false);
  const sessionId = useMemo(() => getSessionId(), []);

  const addMessage = useCallback((msg) => setMessages((m) => [...m, msg]), []);

  const refreshGraph = useCallback(async () => {
    try {
      const data = await api.graph();
      setGraphData(data || { nodes: [], edges: [] });
    } catch (e) {
      console.error('refreshGraph failed', e);
    }
  }, []);

  const openTrace = useCallback(async (responseId) => {
    if (!responseId) return;
    setTrace({ open: true, data: null, loading: true });
    try {
      const data = await api.trace(responseId);
      setTrace({ open: true, data, loading: false });
    } catch (e) {
      setTrace({ open: true, data: { error: String(e) }, loading: false });
    }
  }, []);

  const closeTrace = useCallback(() => setTrace((t) => ({ ...t, open: false })), []);

  const value = {
    messages,
    addMessage,
    graphData,
    refreshGraph,
    selectedNodeId,
    setSelectedNodeId,
    trace,
    openTrace,
    closeTrace,
    uploadOpen,
    openUpload: () => setUploadOpen(true),
    closeUpload: () => setUploadOpen(false),
    sessionId,
  };

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used within AppProvider');
  return ctx;
}
