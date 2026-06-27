import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api.js';

// Encapsulates starting a research job and polling its status every 1.5s.
export function useResearchPoll() {
  const [status, setStatus] = useState('idle'); // idle | running | completed | failed
  const [steps, setSteps] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  const jobRef = useRef(null);
  const timerRef = useRef(null);
  const inFlight = useRef(false);

  const stop = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const poll = useCallback(async () => {
    if (inFlight.current) return; // skip overlapping polls
    inFlight.current = true;
    try {
      const s = await api.researchStatus(jobRef.current);
      setSteps(s.steps || []);
      if (s.state) setStatus(s.state);
      if (s.done) {
        stop();
        if (s.state === 'completed') setResult(s.result);
        if (s.state === 'failed') setError(s.error || 'Research failed');
      }
    } catch (e) {
      setError(String(e));
    } finally {
      inFlight.current = false;
    }
  }, [stop]);

  const start = useCallback(
    async (topic) => {
      stop();
      setError(null);
      setResult(null);
      setSteps([]);
      setStatus('running');
      try {
        const r = await api.startResearch(topic);
        jobRef.current = r.job_id;
        timerRef.current = setInterval(poll, 1500);
        poll();
      } catch (e) {
        setStatus('failed');
        setError(String(e));
      }
    },
    [poll, stop],
  );

  useEffect(() => () => stop(), [stop]);

  return { status, steps, result, error, start, stop };
}
