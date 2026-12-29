import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {total, validation, tagTask, adjustLongDay, ticketlessRows, applyTicketLinks, ticketOptions, aceFieldIssues} from './plan';
import {api, streamEvents} from './api';
import {agentPayload, daysInUse, mergeIncomingDraft, newDrafts, readStored, writeStored, reviewFromSearch, reviewAction} from './agent';
import {TaskApp} from './tasks';
import {Dashboard} from './dashboard';
import {TicketIdeas} from './ticket-ideas';
import {TicketAssign} from './ticket-assign';
import {Settings} from './settings.jsx';
import {AceActivity} from './ace-activity';
import {Welcome} from './welcome';
import {PageHeader, Stepper, TopBar} from './layout';
import {PickList} from './pick-list';
import {versionLine, visibleModes} from './settings';
import {WHATS_NEW, entryKey, pollPath, updateMessage} from './whats-new';
import './style.css';

function App({modeSwitch, jump, linked, onCreateTickets, settingsAt, listsAt, onDaysInUse}) {
  const [date, setDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [range, setRange] = useState(false);
  const [notes, setNotes] = useState('');
  const [perDayMode, setPerDayMode] = useState(false);
  const [perDay, setPerDay] = useState({});
  const [plans, setPlans] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [ticketLoading, setTicketLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [results, setResults] = useState(null);
  const [savedDays, setSavedDays] = useState({});
  const [confirmed, setConfirmed] = useState(false);
  const [health, setHealth] = useState(null);
  const [fillAttempted, setFillAttempted] = useState(false);
  const [streamSteps, setStreamSteps] = useState([]);
  const [isStreamingPlan, setIsStreamingPlan] = useState(false);
  const [showSteps, setShowSteps] = useState(false);
  const [agents, setAgents] = useState([]);
  const [agent, setAgent] = useState(() => readStored('ace.agent', ''));
  const [edited, setEdited] = useState({});
  const [noWork, setNoWork] = useState([]);
  const [skipped, setSkipped] = useState([]);
  const [failed, setFailed] = useState([]);
  const [agentRunning, setAgentRunning] = useState(false);
  const [draftNotice, setDraftNotice] = useState(null);
  const [linkNotice, setLinkNotice] = useState('');
  // ACE's task names and client and module lists (GET /settings), offered on each row.
  const [aceFields, setAceFields] = useState({taskNames:[], clients:[], modules:[]});
  const recorder = useRef(null), recordingTimer = useRef(null), streams = useRef(null), streamFeedRef = useRef(null);
  const pendingDraft = useRef(null);
  useEffect(() => {
    // Only fill dates nothing set yet: a review opened by the daily watcher may already have picked its day.
    api('/health').then(h => {setHealth(h); setDate(d => d || h.today); setToDate(t => t || h.today);}).catch(e => setError(e.message));
  }, []);
  // The AI helpers here (again after Settings, where one may have been installed or picked first).
  useEffect(() => {
    api('/agent/agents').then(list => {
      const usable = list.filter(a => a.installed && a.verified);
      setAgents(usable);
      setAgent(current => (settingsAt ? usable[0]?.id : usable.some(a => a.id === current) ? current : usable[0]?.id) || '');
    }).catch(() => setAgents([]));
  }, [settingsAt]);
  // Settings were saved (e.g. auto-save switched on or off): read /health again so the Fill button matches.
  useEffect(() => {
    if (settingsAt) api('/health').then(setHealth).catch(e => setError(e.message));
  }, [settingsAt]);
  useEffect(() => {
    // An older backend sends none of these: keep the current values.
    api('/settings').then(s => setAceFields(f => ({taskNames:s.taskNames || f.taskNames,
      clients:[...new Set((s.clients || []).map(c => c.trim()))], modules:[...new Set((s.modules || []).map(m => m.trim()))]})))
      .catch(() => {});
  }, [settingsAt, listsAt]);
  useEffect(() => {
    loadTickets();
    return () => {clearInterval(recordingTimer.current); streams.current?.getTracks().forEach(t=>t.stop());};
  }, []);
  // "Fill this day" on the dashboard: open that date in single-day mode, unless a fill is already under way.
  useEffect(() => {
    if (!jump) return;
    if (!jump.review) {
      if (fillAttempted || busy || recording) {
        setError(`Finish or reload the current fill before switching to ${jump.date}.`);
        return;
      }
      setRange(false); setDate(jump.date); setError('');
      return;
    }
    // Opened by the daily watcher: switch to that day and show its stored draft, unless switching would wipe edits
    // or stop running work; then keep the current view and offer the draft (Load switches the date itself).
    const action = reviewAction({edited, busy: !!(busy || isStreamingPlan || fillAttempted || recording)});
    if (action === 'load') {setRange(false); setDate(jump.date); setToDate(t => t || jump.date); setError('');}
    let active = true;
    (async () => {
      try {
        const [draft, list] = await Promise.all([api(`/agent/drafts/${jump.date}`), api('/agent/drafts').catch(() => [])]);
        if (!active) return;
        const createdAt = (Array.isArray(list) ? list : []).find(d => d.date === draft.date)?.createdAt ?? null;
        if (action === 'load') {
          setPlans(current => mergeIncomingDraft(current, draft, false).plans);
          markSeen(draft.date, createdAt);
        } else {
          setDraftNotice({draft, createdAt, text:`A new draft from your agent for ${draft.date} is ready. Load it?`});
        }
      } catch (_) { /* No stored draft for that day (404): nothing to show. */ }
    })();
    return () => {active = false;};
  }, [jump]);
  useEffect(() => {setConfirmed(false);}, [plans]);
  // Tell Root the days the user changed or is acting on, so the page poll asks auto-fill to leave only those alone
  // (a plan that is only loaded, like the morning review, is still filled at 10:30).
  useEffect(() => {
    onDaysInUse?.(daysInUse({plans, edited, filling: String(busy || '').startsWith('Filling') || fillAttempted, recording,
      drafting: isStreamingPlan, viewDays: range ? days : [date], results, savedDays}));
  }, [plans, edited, busy, fillAttempted, recording, isStreamingPlan, date, toDate, range, results, savedDays]);
  // A plan belongs to the date/range it was built for. If the date changes,
  // drop the stale plan so the preview can never show a different date's tasks.
  useEffect(() => {
    const waiting = pendingDraft.current;
    pendingDraft.current = null;
    setPlans(waiting && !range && waiting.date === date ? [waiting] : []);
    setResults(null); setFillAttempted(false); setStreamSteps([]); setEdited({}); setNoWork([]); setLinkNotice('');
  }, [date, toDate, range]);
  useEffect(() => {writeStored('ace.agent', agent);}, [agent]);
  // Tickets saved in ACE from the Create tasks tab come back here and tag their timesheet rows.
  useEffect(() => {
    if (!linked) return;
    if (linked.tickets?.length) setTickets(linked.tickets);
    const wanted = linked.links.filter(l => l.ticket).length;
    if (!wanted) return;
    const {plans:next, applied} = applyTicketLinks(plans, linked.links);
    setPlans(next);
    setEdited(e => ({...e, ...Object.fromEntries(linked.links.filter(l => l.ticket).map(l => [l.date, true]))}));
    setLinkNotice(applied === wanted ? `Tagged ${applied} ${applied===1?'task':'tasks'} with your new tickets. Review and fill.`
      : `Tagged ${applied} of ${wanted} tasks; the others are no longer in this review. Open their dates and tag them from the Ticket list.`);
  }, [linked]);
  // Drafts can also arrive from chat ("fill my ACE for …"); pick them up without overwriting edits.
  useEffect(() => {
    if (busy || isStreamingPlan || fillAttempted || recording) return;
    let active = true;
    const check = async () => {
      if (document.hidden || draftNotice) return;
      try {
        const fresh = newDrafts(await api('/agent/drafts'), readStored('ace.agentDraftsSeen', {}));
        if (!active || !fresh.length) return;
        const draft = await api(`/agent/drafts/${fresh[0].date}`);
        if (!active) return;
        const createdAt = fresh[0].createdAt;
        if (inView(draft.date) && !edited[draft.date]) {
          setPlans(current => mergeIncomingDraft(current, draft, false).plans);
          markSeen(draft.date, createdAt);
        } else {
          setDraftNotice({draft, createdAt, text:`A new draft from your agent for ${draft.date} is ready. Load it?`});
        }
      } catch (_) { /* Older servers have no agent routes; try again later. */ }
    };
    check();
    const timer = setInterval(check, 15000);
    return () => {active = false; clearInterval(timer);};
  }, [busy, isStreamingPlan, fillAttempted, recording, draftNotice, edited, date, toDate, range]);
  useEffect(() => {
    if (streamFeedRef.current) {
      streamFeedRef.current.scrollTop = streamFeedRef.current.scrollHeight;
    }
  }, [streamSteps]);
  useEffect(() => {
    if (!fillAttempted) return;
    const prevent = e => {e.preventDefault(); e.returnValue = '';};
    window.addEventListener('beforeunload', prevent);
    return () => window.removeEventListener('beforeunload', prevent);
  }, [fillAttempted]);
  useEffect(() => {
    const pending = results?.days?.filter(d => d.status === 'filled' && savedDays[d.date]?.status !== 'filled') || [];
    if (!pending.length) return;
    let active = true;
    let cursor = 0;
    const check = async () => {
      if (document.hidden || busy) return;
      const day = pending[cursor++ % pending.length];
      try {
        const status = await api('/status/check-day', {day:day.date});
        if (active) setSavedDays(prev => ({...prev, [day.date]:status}));
      } catch (_) { /* Keep the draft state until ACE can be checked again. */ }
    };
    check();
    const timer = setInterval(check, 15000);
    return () => {active = false; clearInterval(timer);};
  }, [results, savedDays, busy]);
  const shift = health?.shift;
  const toMinutes = t => Number(t.slice(0, 2)) * 60 + Number(t.slice(3));
  const issues = [...validation(plans, shift ? [toMinutes(shift.earliest), toMinutes(shift.latest)] : undefined),
    ...aceFieldIssues(plans, aceFields)];
  const untagged = ticketlessRows(plans);
  const untaggedCount = untagged.reduce((n, d) => n + d.tasks.length, 0);
  const adjustableDays = plans.filter(p => adjustLongDay(p) !== p);
  const days = [];
  if (range && date && toDate) {
    const last = new Date(toDate + 'T12:00:00Z');
    for (let d = new Date(date + 'T12:00:00Z'), i=0; d <= last && i<63; d.setUTCDate(d.getUTCDate()+1),i++) {
      if (d.getUTCDay() !== 0) days.push(d.toISOString().slice(0,10));
    }
  }
  const invalidRange = range && (!days.length || (new Date(toDate)-new Date(date))/86400000 > 62 || toDate < date);
  async function work(label, fn) {
    setBusy(label); setError('');
    try {await fn();} catch(e) {setError(e.message);} finally {setBusy('');}
  }
  // Rows from the person's own notes, one per line; works without an AI helper.
  const notesFor = day => (range && perDayMode ? perDay[day] || '' : notes);
  const hasNotes = range ? days.some(d => notesFor(d).trim()) : !!notes.trim();
  async function buildFromNotes() {
    await work('Making rows from your notes…', async () => {
      const list = (range ? days : [date]).map(day => ({date: day, notes: notesFor(day)})).filter(d => d.notes.trim());
      const result = await api('/plan/notes', {days: list});
      setPlans(result.plans); setEdited({}); setNoWork([]); setSkipped(result.skipped || []); setFailed([]); setResults(null);
    });
  }
  function inView(day) {
    return range ? day >= date && day <= toDate : day === date;
  }
  function markSeen(day, createdAt) {
    writeStored('ace.agentDraftsSeen', {...readStored('ace.agentDraftsSeen', {}), [day]:createdAt});
  }
  async function buildWithAgent() {
    setStreamSteps([]); setIsStreamingPlan(true); setAgentRunning(true); setNoWork([]); setSkipped([]); setFailed([]); setDraftNotice(null);
    setBusy('Your agent is reading your work…'); setError('');
    try {
      const result = await streamEvents('/agent/draft-stream',
        agentPayload({date, toDate, range, notes, perDayMode, perDay, agent}),
        step => {setStreamSteps(prev => [...prev, step]); setBusy(step.step);}, 'Failed to start your agent.');
      if (!result) throw new Error('Your agent stopped without a result. Please try again.');
      setPlans(result.plans); setEdited({}); setNoWork(result.noWork || []); setSkipped(result.skipped || []); setFailed(result.failed || []); setResults(null);
      const listed = await api('/agent/drafts').catch(() => []);
      listed.filter(d => result.plans.some(p => p.date === d.date)).forEach(d => markSeen(d.date, d.createdAt));
    } catch(e) {
      setError(e.message);
    } finally {
      setIsStreamingPlan(false); setAgentRunning(false); setBusy('');
    }
  }
  function loadDraft({draft, createdAt}) {
    setDraftNotice(null); markSeen(draft.date, createdAt); setEdited(e => ({...e, [draft.date]:false}));
    if (inView(draft.date)) {
      setPlans(current => mergeIncomingDraft(current, draft, false).plans);
    } else {
      pendingDraft.current = draft; setRange(false); setDate(draft.date);
    }
  }
  async function loadTickets() {
    setTicketLoading(true);
    try {
      setTickets(await api('/tickets'));
    } catch (e) {
      setError(`Could not load tickets from ACE: ${e.message}`);
    } finally {
      setTicketLoading(false);
    }
  }
  async function fillPlans() {
    await work('Filling ACE…', async () => {
      setResults(null);
      await api('/validate', plans);
      // Save only when the setting shown on this tab at click time says so; the backend also checks the setting.
      const res = await api(health?.saveEnabled ? '/fill?save=1' : '/fill', plans);
      setSavedDays({});
      setResults(res);
      if (res.days?.some(d => d.status === 'filled')) {
        setFillAttempted(true);
      }
      setTimeout(() => document.querySelector('.panel.result')?.scrollIntoView({behavior:'smooth'}), 150);
    });
  }
  async function startRecording() {
    if (recording) {recorder.current?.stop(); return;}
    setError('');
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('Microphone recording is unavailable. Use Chrome on localhost or type your notes.');
      const stream = await navigator.mediaDevices.getUserMedia({audio:true}); streams.current = stream;
      const mime = ['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].find(t => MediaRecorder.isTypeSupported(t));
      if (!mime) {stream.getTracks().forEach(t=>t.stop()); throw new Error('No supported recording format. Please type your notes.');}
      const capture = new MediaRecorder(stream, {mimeType:mime}); recorder.current = capture;
      const chunks = []; capture.ondataavailable = e => {if(e.data.size) chunks.push(e.data);};
      capture.onstop = async () => {
        clearInterval(recordingTimer.current); stream.getTracks().forEach(t=>t.stop()); setRecording(false);
        await work('Transcribing…', async () => {
          const form = new FormData(); const base = mime.split(';')[0];
          form.append('audio', new Blob(chunks, {type:base}), 'recording');
          const result = await api('/transcribe', form);
          setNotes(previous => [previous, result.transcript].filter(Boolean).join('\n'));
        });
      };
      capture.start(); setRecording(true); setSeconds(0);
      let elapsed = 0;
      recordingTimer.current = setInterval(()=> {setSeconds(++elapsed); if(elapsed>=28 && capture.state==='recording') capture.stop();},1000);
    } catch(e) {setError(e.message); streams.current?.getTracks().forEach(t=>t.stop());}
  }
  function updateTask(dayIndex, taskIndex, change) {
    setPlans(current => current.map((p,i) => {
      if(i!==dayIndex) return p;
      const tasks = p.tasks.map((t,j) => j===taskIndex ? {...t,...change} : t);
      return {...p, tasks, totalHours:total(tasks)};
    }));
    setEdited(e => ({...e, [plans[dayIndex].date]:true}));
  }
  const locked = !!busy || recording || fillAttempted;
  return <div className="app">
    {modeSwitch}
    <PageHeader title="Timesheet"
      description={`Describe your day, review the rows, then fill them in ACE. Rows start at ${shift?.start || '09:45'} and add up to 9h – 9h 30m.`}>
      <Stepper steps={['Describe', 'Review', 'Fill in ACE']} current={results ? 2 : plans.length ? 1 : 0}/>
    </PageHeader>

    <main className="workspace-main">
      {/* LEFT COLUMN: Input controls, notes, and live streaming agent progress */}
      <div className="col-compose">
        <section className="compose panel">
          <div className="section-heading">
            <h2>What did you work on?</h2>
            <div className="switch">
              <button disabled={locked} className={!range?'selected':''} onClick={()=>setRange(false)}>Single day</button>
              <button disabled={locked} className={range?'selected':''} onClick={()=>setRange(true)}>Date range</button>
            </div>
          </div>

          <div className="date-row">
            <label>{range?'From date':'Work date'}
              <input aria-label="Work date" type="date" value={date} disabled={locked} onChange={e=>setDate(e.target.value)}/>
            </label>
            {range && (
              <label>To date
                <input type="date" value={toDate} disabled={locked} onChange={e=>setToDate(e.target.value)}/>
              </label>
            )}
            <span className="date-hint">{range?`${days.length} working days · Sundays skipped`:'India Standard Time (IST)'}</span>
          </div>

          {range && (
            <label className="check">
              <input type="checkbox" checked={perDayMode} disabled={locked} onChange={e=>setPerDayMode(e.target.checked)}/> Use separate notes for each day
            </label>
          )}

          {range && perDayMode ? (
            <div className="per-day">
              {days.map(day=><label key={day}>{day}<textarea disabled={locked} value={perDay[day]||''} onChange={e=>setPerDay({...perDay,[day]:e.target.value})} placeholder="What did you work on this day?"/></label>)}
            </div>
          ) : (
            <>
              <textarea
                className="notes"
                aria-label="Work notes"
                placeholder={'What did you work on? One line per task, for example:\nInterviewed two candidates for the nurse role 2h\nWeekly HR meeting 45 min'}
                value={notes}
                disabled={locked}
                onChange={e=>setNotes(e.target.value)}
                maxLength={20000}
              />
              <div className="compose-footer">
                <button className={'mic '+(recording?'recording':'')} disabled={!!busy || fillAttempted} onClick={startRecording}>
                  <span>{recording?'■':'◉'}</span> {recording?`Stop · ${seconds}s`:'Speak your day'}
                </button>
                <span>English or Hindi · auto-allocates the day</span>
              </div>
            </>
          )}

          {range && !perDayMode && <p className="hint">These notes will be repeated on each working day. Review every date before filling.</p>}

          <div className="plan-action">
            <span>Each row gets its own client: from its ticket, or from what the work says</span>
            <div className="plan-buttons">
              <button className="ghost" disabled={locked || ticketLoading} onClick={loadTickets} title="Refresh your assigned tickets from ACE">
                {ticketLoading?'Loading tickets from ACE…':tickets.length?`Tickets loaded (${tickets.length}) · Refresh`:'Retry loading tickets'}
              </button>
            </div>
          </div>
          <div className="plan-action agent-action">
            <span>{agents.length ? 'Your AI helper reads your notes, meetings, email and files' : 'Write one line per task, e.g. “Interviewed two candidates 2h”'}</span>
            <div className="plan-buttons">
              <button className={agents.length ? 'ghost' : 'primary'} disabled={locked || !hasNotes || !date || invalidRange} onClick={buildFromNotes}
                title="Each line of your notes becomes one row; add “2h” or “30 min” at the end of a line to set its length">Make rows from my notes</button>
              <select aria-label="Agent" value={agent} disabled={locked || !agents.length} onChange={e=>setAgent(e.target.value)}>
                {!agents.length && <option value="">No AI helper found</option>}
                {agents.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}
              </select>
              <button className="primary" disabled={locked || !agent || !date || invalidRange} onClick={buildWithAgent}
                title={agents.length ? 'Your agent investigates the day and drafts it for review' : 'No AI helper was found on this computer. Type or speak what you did in the box above instead, or ask IT to install Claude Code or Codex.'}>
                {agentRunning?'Agent working…':'Draft with agent'} <span>✦</span>
              </button>
            </div>
          </div>
          {noWork.length > 0 && <p className="hint">No work found for {noWork.join(', ')}; dictate the day instead.</p>}
          {skipped.length > 0 && <p className="hint">{skipped.join(' ')}</p>}
          {failed.map(f => <p key={f.date} className="hint warning">{`Could not draft ${f.date}: ${f.message}`}</p>)}
        </section>

        {isStreamingPlan && (
          <div className="agent-progress panel" role="status" aria-live="polite">
            <div className="agent-progress-header">
              <div className="agent-status-indicator">
                <span className="agent-pulse" />
                <strong>Assistant Agent Active</strong>
              </div>
              <span className="agent-target-date">
                {range ? `${date} to ${toDate}` : date ? new Date(date + 'T12:00:00').toLocaleDateString('en-IN', {weekday:'short', day:'numeric', month:'short'}) : 'Current Date'}
              </span>
            </div>
            <div className="agent-stream-feed" ref={streamFeedRef}>
              {streamSteps.map((st, i) => {
                const isCurrent = i === streamSteps.length - 1;
                const iconMap = {git:'🌿', commit:'📌', code:'💻', folder:'📁', doc:'📄', ticket:'🎫', notes:'📝', ai:'✨', check:'🔍', done:'✅'};
                return (
                  <div key={i} className={`stream-item ${isCurrent ? 'current' : 'done'}`}>
                    <span className="stream-badge">{isCurrent ? <span className="stream-spinner" /> : iconMap[st.icon] || '✓'}</span>
                    <div className="stream-text">
                      <div className="stream-title-row">
                        <span className="stream-step">{st.step}</span>
                        {st.time && <small className="stream-time">{st.time}</small>}
                      </div>
                      {st.detail && <small className="stream-detail">{st.detail}</small>}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {draftNotice && (
          <div className="draft-notice panel" role="status">
            <span>{draftNotice.text}</span>
            <button className="primary" disabled={!!busy || fillAttempted} onClick={() => loadDraft(draftNotice)}>Load</button>
            <button className="ghost" onClick={() => {markSeen(draftNotice.draft.date, draftNotice.createdAt); setDraftNotice(null);}}>Dismiss</button>
          </div>
        )}
        {error && <div role="alert" className="error">{error}</div>}
        {health && Object.entries(health.providers).some(([,ready])=>!ready) && (
          <p className="warning">Configure missing provider keys in .env: {Object.entries(health.providers).filter(([,ready])=>!ready).map(([name])=>name).join(', ')}.</p>
        )}
      </div>

      {/* RIGHT COLUMN: Review Pane & Draft Handoff */}
      <div className="col-review">
        {plans.length === 0 && !results && !isStreamingPlan && (
          <div className="standby panel">
            <div className="standby-icon">📋</div>
            <h3>Ready to plan your timesheet</h3>
            {agents.length
              ? <p>Pick a date on the left and click <b>Draft with agent</b>. You can leave the notes empty: your AI helper reads your meetings, email, files and notes for that day.</p>
              : <p>Pick a date, write what you did on the left (one line per task), and click <b>Make rows from my notes</b>. The app sets the times for you.</p>}
            <div className="standby-tips">
              <span className="tip-badge">Pro-tip</span>
              <small>Tasks are formatted with ticket IDs and contiguous time intervals totaling 9h to under 9h 30m.</small>
            </div>
          </div>
        )}

        {plans.length === 0 && isStreamingPlan && (
          <div className="standby panel planning-standby">
            <div className="standby-spinner" />
            <h3>Analyzing your activity & generating plan…</h3>
            <p>Inspecting local git repositories, document changes, and ACE tickets in real time. Watch the live progress on the left.</p>
          </div>
        )}

        {!!plans.length && (
          <section className="preview">
            <div className="preview-top-bar">
              <div>
                <span className="eyebrow">MAKE IT YOURS</span>
                <h2>Review your plan</h2>
              </div>
              <span className="pill">{plans.reduce((n,p)=>n+p.tasks.length,0)} tasks · {plans.length} {plans.length===1?'day':'days'}</span>
            </div>

            {streamSteps.length > 0 && (
              <div className="stream-audit-toggle">
                <button className="stream-toggle-btn" onClick={() => setShowSteps(s => !s)}>
                  {showSteps ? '▲ Hide agent activity log' : `▼ View agent activity log (${streamSteps.length} events parsed)`}
                </button>
                {showSteps && (
                  <div className="agent-stream-feed audit">
                    {streamSteps.map((st, i) => {
                      const iconMap = {git:'🌿', commit:'📌', code:'💻', folder:'📁', doc:'📄', ticket:'🎫', notes:'📝', ai:'✨', check:'🔍', done:'✅'};
                      return (
                        <div key={i} className="stream-item done">
                          <span className="stream-badge">{iconMap[st.icon] || '✓'}</span>
                          <div className="stream-text">
                            <div className="stream-title-row">
                              <span className="stream-step">{st.step}</span>
                              {st.time && <small className="stream-time">{st.time}</small>}
                            </div>
                            {st.detail && <small className="stream-detail">{st.detail}</small>}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            <div className="plans-scroll-area">
              {plans.map((p,di)=>(
                <article className="day panel" key={p.date}>
                  <div className="day-heading">
                    <h3>{new Date(p.date+'T12:00:00').toLocaleDateString('en-IN',{weekday:'long',day:'numeric',month:'long',year:'numeric'})}</h3>
                    <span>{p.workplace} <b>·</b> {p.totalHours} hours</span>
                  </div>
                  {p.activitySummary && <div className="activity-badge">🔍 {p.activitySummary}</div>}
                  {p.warnings.map((w,i)=><p className="warning" key={i}>{w}</p>)}
                  {p.tasks.map((t,ti)=>(
                    <div className="task" key={ti}>
                      <span className="task-number">{String(ti+1).padStart(2,'0')}</span>
                      <div className="task-body">
                        <div className="task-header-row">
                          <div className="task-meta">
                            <select aria-label={`Task name ${di+1}.${ti+1}`} value={t.taskName} disabled={!!busy||fillAttempted}
                              onChange={e=>updateTask(di,ti,{taskName:e.target.value})}>
                              {(aceFields.taskNames.includes(t.taskName) ? aceFields.taskNames : [t.taskName, ...aceFields.taskNames])
                                .map(n=><option key={n} value={n}>{n}</option>)}
                            </select>
                          </div>
                          <div className="task-inline-times">
                            <label>From <input aria-label={`Start ${di+1}.${ti+1}`} type="time" value={t.start} disabled={!!busy||fillAttempted} onChange={e=>updateTask(di,ti,{start:e.target.value})}/></label>
                            <span className="time-arrow">→</span>
                            <label>To <input aria-label={`End ${di+1}.${ti+1}`} type="time" value={t.end} disabled={!!busy||fillAttempted} onChange={e=>updateTask(di,ti,{end:e.target.value})}/></label>
                          </div>
                        </div>
                        <div className="task-ace-fields">
                          <label>Client
                            <PickList label={`Client ${di+1}.${ti+1}`} noun="client" value={t.client||''} options={aceFields.clients} disabled={!!busy||fillAttempted}
                              onChange={client=>updateTask(di,ti,{client})}/>
                          </label>
                          <label>Module
                            <PickList label={`Module ${di+1}.${ti+1}`} noun="module" value={t.module||''} options={aceFields.modules} disabled={!!busy||fillAttempted}
                              onChange={module=>updateTask(di,ti,{module})}/>
                          </label>
                        </div>
                        <textarea
                          aria-label={`Description ${di+1}.${ti+1}`}
                          value={t.description}
                          maxLength={500}
                          disabled={!!busy||fillAttempted}
                          onChange={e=>updateTask(di,ti,{description:e.target.value})}
                        />
                        <div className="task-bottom">
                          <label>Ticket
                            <select aria-label={`Ticket ${di+1}.${ti+1}`} disabled={!!busy||fillAttempted} value={t.ticket||''} onChange={e=>updateTask(di,ti,tagTask(t,e.target.value,tickets))}>
                              <option value="">No ticket</option>
                              {ticketOptions(t.ticket, tickets).map(o=><option key={o.value} value={o.value} title={o.title}>{o.label}</option>)}
                            </select>
                          </label>
                          <span className="counter">{t.description.length}/500</span>
                        </div>
                        {t.matchReason && <small className="match-reason">{t.matchReason}</small>}
                        {t.evidence && <small className="evidence">Based on: {t.evidence}</small>}
                      </div>
                    </div>
                  ))}
                </article>
              ))}
            </div>

            {issues.length>0 && <div className="error" role="alert">{issues.map(i=><p key={i}>{i}</p>)}</div>}
            {adjustableDays.length>0 && <button className="ghost" disabled={!!busy} onClick={() => {
              setPlans(current => current.map(adjustLongDay)); setEdited(e => ({...e, ...Object.fromEntries(adjustableDays.map(p => [p.date, true]))}));
              setConfirmed(false);
            }}>Adjust {adjustableDays.length} overlong {adjustableDays.length===1?'day':'days'} to 9h 15m</button>}

            {untaggedCount > 0 && !fillAttempted && (
              <div className="draft-notice panel ticket-gap">
                <span><b>{untaggedCount} {untaggedCount===1?'task has':'tasks have'} no ticket.</b> Draft a ticket for each, check them on Create tasks and create them in ACE; you come back here with the rows tagged.</span>
                <button className="primary" disabled={!!busy} onClick={() => onCreateTickets(untagged)}>Review &amp; create tickets ↗</button>
              </div>
            )}
            {linkNotice && <p className="hint">{linkNotice}</p>}

            <div className="fill-bar panel">
              <div>
                <label className="check">
                  <input type="checkbox" checked={confirmed} disabled={!!busy} onChange={e=>setConfirmed(e.target.checked)}/> I reviewed the tasks, dates, tickets, and time allocation.
                </label>
                <small>{health?.saveEnabled
                  ? 'Fills every row, checks each one, then clicks Save in ACE and re-reads the date to confirm.'
                  : 'Fills every row into ACE draft and stops. Review and Save in ACE browser.'}</small>
              </div>
              <button
                className="primary"
                disabled={!!busy||issues.length>0||!confirmed}
                onClick={fillPlans}
              >
                {busy.includes('Filling')?busy:(results?.days?.length&&results.days.every(d=>d.status==='filled'))?'Re-verify ACE draft ↗':fillAttempted?'Resume fill ↗':health?.saveEnabled?'Fill & save in ACE ↗':'Fill in ACE ↗'}
              </button>
            </div>
          </section>
        )}

        {results && (
          <section className="panel result" aria-live="polite">
            <h2>Portal handoff</h2>
            {results.days.map(day=>{
              const saved = savedDays[day.date]?.status === 'filled';
              const meta=saved ? {cls:'ok',label:'Saved in ACE ✓'} : {saved:{cls:'ok',label:'Saved in ACE ✓'},unconfirmed:{cls:'bad',label:'Save not confirmed — check ACE'},filled:{cls:'skip',label:'Draft filled — waiting for ACE Save'},skipped:{cls:'skip',label:'Skipped — this date already has entries'},interrupted:{cls:'bad',label:'Needs review — this date was not filled'}}[day.status]||{cls:'',label:day.status};
              return (
                <article className={'result-day '+meta.cls} key={day.date}>
                  <div className="result-head">
                    <strong>{new Date(day.date+'T12:00:00').toLocaleDateString('en-IN',{weekday:'long',day:'numeric',month:'long',year:'numeric'})}</strong>
                    <span className={'result-badge '+meta.cls}>{meta.label}</span>
                  </div>
                  <p>{saved ? savedDays[day.date].reason : day.message}</p>
                  {day.status==='skipped'&&day.gridRows.length>0&&(
                    <div className="existing">
                      <small>This date already has {day.gridRows.length} {day.gridRows.length===1?'entry':'entries'} in ACE, left untouched:</small>
                      <ol>{day.gridRows.map((r,i)=><li key={i}><span className="ex-time">{r.start}–{r.end}</span> {r.description}</li>)}</ol>
                      <small>To let the assistant fill this date, remove these in the ACE portal first, then run it again.</small>
                    </div>
                  )}
                  {day.status==='filled'&&!saved&&(
                    <>
                      <div className="fill-action-box">
                        <div>
                          <strong>The rows are in the ACE draft.</strong>
                          <p>Switch to your open ACE browser window, review the entries in the grid, and click the blue <b>Save</b> button to finalize.</p>
                        </div>
                      </div>
                      <small>{day.gridRows.length} {day.gridRows.length===1?'row':'rows'} filled, not saved — review and click Save in ACE.</small>
                    </>
                  )}
                  {day.screenshotUrl&&(
                    <div><a className="screenshot-link" href={day.screenshotUrl} target="_blank" rel="noreferrer">📸 View filled grid screenshot proof ↗</a></div>
                  )}
                </article>
              );
            })}
            {results.notStarted.length>0&&<p className="warning">{results.stopped?'Stopped by you. ':''}Not started: {results.notStarted.join(', ')}</p>}
            {!health?.saveEnabled&&<p className="warning">Keep the backend and ACE tabs open until you have saved each day. Nothing has been submitted by this app.</p>}
          </section>
        )}
      </div>
    </main>

    {busy && <div role="status" className="status"><span className="spinner"/>{busy}</div>}
  </div>;
}

const MODES = [['dashboard','Dashboard'], ['timesheet','Timesheet'], ['ideas','Ticket ideas'], ['tasks','Create tasks'], ['assign','Ticket assignment'], ['settings','Settings']];

function Root() {
  // The dashboard is the landing page every time the app opens.
  const [mode, setMode] = useState('dashboard');
  const [jump, setJump] = useState(null);
  const [ideaNotes, setIdeaNotes] = useState(null);
  const [ticketJob, setTicketJob] = useState(null);
  const [linked, setLinked] = useState(null);
  const [settingsAt, setSettingsAt] = useState(0);
  const [listsAt, setListsAt] = useState(0);  // when ACE's client and module lists were last read, in any tab
  const [setup, setSetup] = useState(null);  // {configured, hiddenTabs} from /settings
  const [updated, setUpdated] = useState(null);  // {text, titles, hasNew} after an update
  const daysInUseRef = useRef([]);  // the dates the user changed or is acting on in Timesheet, sent with the page poll
  const [version, setVersion] = useState(null);  // {number, date, commit, note} from /health
  const [online, setOnline] = useState(navigator.onLine);
  // ACE and the AI helpers need the internet: say so as soon as Windows reports the connection gone.
  useEffect(() => {
    const on = () => setOnline(true), off = () => setOnline(false);
    window.addEventListener('online', on); window.addEventListener('offline', off);
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off); };
  }, []);
  // A new user (no ACE login or name saved yet) gets the three-step welcome instead of the tabs.
  useEffect(() => { api('/settings').then(setSetup).catch(() => setSetup({configured: true, hiddenTabs: []})); }, []);
  // After the app updated itself, say so once.
  useEffect(() => {
    api('/health').then(h => {
      let seen = null, seenKey = '';
      try {
        seen = localStorage.getItem('ace-seen-version'); localStorage.setItem('ace-seen-version', h.version?.commit || '');
        seenKey = localStorage.getItem('ace-seen-whats-new') || '';
        if (WHATS_NEW[0]) localStorage.setItem('ace-seen-whats-new', entryKey(WHATS_NEW[0]));
      } catch { /* private window */ }
      setUpdated(updateMessage(h.version, seen, seenKey));
      setVersion(h.version || null);
    }).catch(() => {});
  }, []);
  // The daily watcher opens the page at /?review=DAY, or (page already open) /health reports pendingReview.
  const configured = !!setup?.configured;
  const reviewDay = day => {setJump({date: day, at: Date.now(), review: true}); setMode('timesheet');};
  useEffect(() => {
    if (!configured) return;
    const day = reviewFromSearch(location.search);
    if (day) {
      reviewDay(day);
      try {history.replaceState(null, '', location.pathname);} catch { /* ignore */ }
    }
    let active = true;
    // Polled while the tab is hidden too: a page in a background tab is still open, so the watcher must not
    // open a second one.
    const check = async () => {
      try {
        const h = await api(pollPath(daysInUseRef.current));
        if (!active || !h.pendingReview) return;
        reviewDay(h.pendingReview);
        await api('/review/seen', {day: h.pendingReview});
      } catch (_) { /* Older servers have no pendingReview; try again later. */ }
    };
    check();
    const timer = setInterval(check, 15000);
    return () => {active = false; clearInterval(timer);};
  }, [configured]);
  if (!setup) return <div className="boot" aria-label="Loading ACE Assistant"><span className="logo">a.</span></div>;
  if (!setup.configured) return <Welcome version={versionLine(version)} onDone={s => {setSetup(s); setMode('dashboard'); setSettingsAt(Date.now());}}/>;
  // All screens stay mounted so switching never discards a plan or an open fill.
  // The shared top bar; each tab renders it first, then its own PageHeader.
  const modeSwitch = <TopBar tabs={visibleModes(MODES, setup.hiddenTabs, mode)} mode={mode} onMode={setMode} account={setup.name}
    version={version}/>;
  const fillDay = date => {setJump({date, at: Date.now()}); setMode('timesheet');};
  const listsRead = () => setListsAt(Date.now());
  const draftIdeas = notes => {setIdeaNotes({notes, at: Date.now()}); setMode('tasks');};
  const createTickets = rows => {setTicketJob({rows, at: Date.now()}); setMode('tasks');};
  const ticketsLinked = (result, back) => {setLinked({...result, at: Date.now()}); if (back) setMode('timesheet');};
  return <>
    <div hidden={mode!=='dashboard'}><Dashboard modeSwitch={modeSwitch} onFillDay={fillDay} active={mode==='dashboard'}/></div>
    <div hidden={mode!=='timesheet'}><App onDaysInUse={d => {daysInUseRef.current = d;}} modeSwitch={modeSwitch} jump={jump} linked={linked} onCreateTickets={createTickets} settingsAt={settingsAt} listsAt={listsAt}/></div>
    <div hidden={mode!=='ideas'}><TicketIdeas modeSwitch={modeSwitch} onDraft={draftIdeas}/></div>
    <div hidden={mode!=='tasks'}><TaskApp modeSwitch={modeSwitch} ideaNotes={ideaNotes} ticketJob={ticketJob} onLinked={ticketsLinked} settingsAt={settingsAt} listsAt={listsAt} onListsRead={listsRead}/></div>
    <div hidden={mode!=='assign'}><TicketAssign modeSwitch={modeSwitch}/></div>
    <div hidden={mode!=='settings'}><Settings modeSwitch={modeSwitch} onListsRead={listsRead} onSaved={s => {setSetup(s); setSettingsAt(Date.now());}}/></div>
    <AceActivity/>
    {!online && <div role="alert" className="offline-note">
      <b>You're offline.</b> ACE and the AI helpers need the internet. Your work here is kept; try again when you're connected.
    </div>}
    {updated && <div role="status" className="update-note">
      <span>{updated.hasNew ? <><b>{updated.text}</b> {updated.titles.join(', ')}</> : <><b>ACE Assistant was updated.</b> {updated.text}</>}</span>
      {updated.hasNew && <button onClick={() => {
        setUpdated(null); setMode('settings');
        setTimeout(() => document.getElementById('settings-whatsnew')?.scrollIntoView({behavior: 'smooth', block: 'start'}), 100);
      }}>See what's new</button>}
      <button className="ghost" onClick={() => setUpdated(null)}>OK</button>
    </div>}
  </>;
}

createRoot(document.getElementById('root')).render(<Root/>);
