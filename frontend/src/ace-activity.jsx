import React, {useEffect, useState} from 'react';
import {api} from './api';
import {aceActivityText} from './status';

// Shown on every tab while an ACE job runs: what it is, and a Stop button for jobs with steps (days, tickets, pages).
export function AceActivity() {
  const [ace, setAce] = useState(null);
  const [stopping, setStopping] = useState(false);
  const [note, setNote] = useState('');

  useEffect(() => {
    const read = () => api('/health').then(h => {
      setAce(h.ace || null);
      if (!h.ace) setStopping(false);
    }).catch(() => {});
    read();
    const timer = setInterval(() => { if (!document.hidden) read(); }, 3000);
    return () => clearInterval(timer);
  }, []);

  async function stop() {
    setNote('');
    try {
      const res = await api('/ace/stop', {});
      if (res.stopping) setStopping(true);
      else setNote('It has just finished.');
    } catch (e) { setNote(e.message); }
  }

  if (!ace) return null;
  return <div role="status" className="ace-activity">
    <span className="spinner"/>
    <span>{aceActivityText(ace, stopping)}{note && ` ${note}`}</span>
    {ace.stoppable && !stopping && <button className="ghost" onClick={stop}
      title="Stops after the day or ticket in progress. Nothing is left half-filled.">Stop</button>}
  </div>;
}
