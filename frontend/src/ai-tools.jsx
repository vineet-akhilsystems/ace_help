import React, {useEffect, useRef, useState} from 'react';
import {api} from './api';
import {aiChip} from './settings';

// The AI helpers people use with their own subscription: which are here, sign in, install, and a real test.
export function AiTools({value, onChange, autoTest = false}) {
  const [tools, setTools] = useState(null);
  const [results, setResults] = useState({});  // id -> {state, message} from the last test
  const [working, setWorking] = useState({});  // id -> 'test' | 'install' | 'sign-in'
  const [notes, setNotes] = useState({});      // id -> plain message after install / sign in
  const [error, setError] = useState('');
  const tested = useRef(false);
  const chosen = useRef(value);  // the pick, also while testAll runs
  useEffect(() => { chosen.current = value; }, [value]);

  const load = async () => {
    const body = await api('/agent/tools');
    setTools(body.tools);
    return body.tools;
  };
  useEffect(() => {
    load().then(list => {
      if (autoTest && !tested.current) {
        tested.current = true;
        testAll(list);
      }
    }).catch(e => setError(e.message));
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (id, action) => {
    setWorking(w => ({...w, [id]: action})); setNotes(n => ({...n, [id]: ''}));
    try {
      const body = await api(`/agent/tools/${id}/${action}`, {});
      if (action === 'test') {
        setResults(r => ({...r, [id]: body}));
        // Nothing picked yet (or the pick is not installed): the first helper that works becomes the one used first.
        const pickUsable = (tools || []).some(t => t.id === chosen.current && t.installed);
        if (body.state === 'ready' && (!chosen.current || !pickUsable)) { chosen.current = id; onChange?.(id); }
      }
      if (action === 'sign-in') setNotes(n => ({...n, [id]: body.message}));
      if (action === 'install') {
        const list = await load();
        setNotes(n => ({...n, [id]: 'Installed. Now press Sign in and sign in with your account.'}));
        if (!chosen.current) { chosen.current = id; onChange?.(id); }
        return list;
      }
      return body;
    } catch (e) {
      setResults(r => ({...r, [id]: {state: 'error', message: e.message}}));
    } finally {
      setWorking(w => ({...w, [id]: undefined}));
    }
  };
  // One at a time: each test starts the AI helper once.
  async function testAll(list = tools) {
    for (const t of (list || []).filter(t => t.installed)) await act(t.id, 'test');
  }

  if (!tools) return error ? <div role="alert" className="error">{error}</div> : <p className="dash-muted">Looking for AI helpers…</p>;
  const installed = tools.filter(t => t.installed);
  const ready = tools.filter(t => results[t.id]?.state === 'ready');

  return <div className="ai-tools">
    <p className="dash-muted">The AI helper reads your day and writes the draft. It uses <b>your own</b> subscription;
      no keys are needed. <b>Recommended: have all three.</b> If one is not signed in or its plan limit is used up,
      the next one drafts for you.</p>
    {tools.map(t => {
      const chip = aiChip(t, results[t.id], working[t.id]);
      return <div key={t.id} className={'ai-tool' + (value === t.id ? ' chosen' : '')}>
        <label className="ai-tool-name">
          <input type="radio" name="ai-first" disabled={!t.installed} checked={value === t.id}
            onChange={() => onChange?.(t.id)} aria-label={`Use ${t.label} first`}/>
          <span><b>{t.label}</b><small>Uses {t.plan}</small></span>
        </label>
        <span className={'ai-chip ' + chip.tone}>{chip.text}</span>
        <div className="ai-tool-actions">
          {!t.installed && t.installable && <button className="ghost" disabled={!!working[t.id]} onClick={() => act(t.id, 'install')}>
            {working[t.id] === 'install' ? 'Installing… (1–2 min)' : 'Install'}</button>}
          {!t.installed && !t.installable && <a className="ghost button-link" href={t.website} target="_blank" rel="noreferrer">Get it</a>}
          {t.installed && <button className="ghost" disabled={!!working[t.id]} onClick={() => act(t.id, 'sign-in')}>Sign in</button>}
          {t.installed && <button className="ghost" disabled={!!working[t.id]} onClick={() => act(t.id, 'test')}>
            {working[t.id] === 'test' ? 'Testing…' : 'Test'}</button>}
        </div>
        {(results[t.id]?.message || notes[t.id]) && <p className={'ai-tool-note ' + (results[t.id]?.state === 'ready' && !notes[t.id] ? 'ok' : '')}>
          {notes[t.id] || results[t.id].message}</p>}
      </div>;
    })}
    <div className="ai-tools-foot">
      <small>{installed.length
        ? `${ready.length} of ${installed.length} installed AI helpers tested and working. The one you pick is used first.`
        : 'No AI helper yet. You can still type or speak your day and press “Make rows from my notes”.'}</small>
      {installed.length > 0 && <button className="ghost" disabled={Object.values(working).some(Boolean)} onClick={() => testAll()}>Test all</button>}
    </div>
  </div>;
}
