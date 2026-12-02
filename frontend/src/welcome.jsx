import React, {useEffect, useState} from 'react';
import {api} from './api';
import {LUNCH_OPTIONS, OPTIONAL_TABS, formFrom, settingsPayload, settingsProblems} from './settings';
import {AiTools} from './ai-tools';

const STEPS = ['Sign in to ACE', 'Your timesheet', 'AI helper', 'Tabs'];

// First run: three short steps instead of the whole Settings page. Everything stays changeable in Settings.
export function Welcome({onDone, version = ''}) {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState(null);
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [loginOk, setLoginOk] = useState('');

  useEffect(() => {
    api('/settings').then(s => { setSettings(s); setForm(formFrom(s)); }).catch(e => setError(e.message));
  }, []);
  // The client and module lists come from ACE: read them once the login works.
  useEffect(() => {
    if (step === 1 && settings && !settings.clients?.length) loadLists();
  }, [step]);  // eslint-disable-line react-hooks/exhaustive-deps

  if (!form) return <div className="welcome"><div className="panel welcome-card">
    {error ? <div role="alert" className="error">{error}</div> : <p>Loading…</p>}</div></div>;

  const set = patch => { setForm(f => ({...f, ...patch})); setError(''); };
  const loginProblems = settingsProblems(form, settings.passwordSaved).filter(p => !p.includes('client') && !p.includes('module') && !p.includes('start time'));
  const timesheetProblems = settingsProblems(form, settings.passwordSaved).filter(p => p.includes('client') || p.includes('module') || p.includes('start time'));

  async function save() {
    const body = await api('/settings', settingsPayload(form));
    setSettings(body.settings);
    return body.settings;
  }

  async function signIn() {
    setBusy('Signing in to ACE… (about 20 seconds)'); setError(''); setLoginOk('');
    try {
      await save();
      setLoginOk((await api('/settings/test-login', {})).message);
      setForm(f => ({...f, password: ''}));
      setStep(1);
    } catch (e) { setError(e.message); } finally { setBusy(''); }
  }

  async function loadLists() {
    setBusy('Reading the client and module lists from ACE…'); setError('');
    try {
      await api('/task-options/refresh', {});
      setSettings(await api('/settings'));
    } catch (e) { setError(`Could not read the lists from ACE: ${e.message} You can type your client and module instead.`); }
    finally { setBusy(''); }
  }

  async function next(last = false) {
    setBusy('Saving…'); setError('');
    try {
      const saved = await save();
      if (last) onDone(saved); else setStep(s => s + 1);
    } catch (e) { setError(e.message); } finally { setBusy(''); }
  }

  const showTab = (key, on) => set({hiddenTabs: on ? form.hiddenTabs.filter(t => t !== key) : [...form.hiddenTabs, key]});

  return <div className="welcome">
    <div className="panel welcome-card">
      <div className="welcome-head">
        <span className="brand"><span className="logo">a.</span> ACE Assistant</span>
        <h1>Welcome! Let's set you up</h1>
        <p className="dash-muted">Four short steps. Your login and choices stay on this computer only, and you can
          change them later in Settings.</p>
        <ol className="welcome-steps">
          {STEPS.map((label, i) => <li key={label} className={i === step ? 'current' : i < step ? 'done' : ''}>
            <span>{i < step ? '✓' : i + 1}</span>{label}</li>)}
        </ol>
      </div>

      {step === 0 && <section>
        <div className="settings-grid">
          <label>ACE user name<input value={form.username} autoComplete="username" autoFocus
            onChange={e => set({username: e.target.value})}/></label>
          <label>ACE password<input type="password" value={form.password} autoComplete="current-password"
            placeholder={settings.passwordSaved ? 'Saved — leave empty to keep it' : ''}
            onChange={e => set({password: e.target.value})}/></label>
          <label>Your name as it appears in ACE<input value={form.name} placeholder="e.g. Asha Rao"
            onChange={e => set({name: e.target.value})}/></label>
        </div>
        <small>The same login you use on ace.akhilsystems.com. The app signs in once to check it; nothing is changed in ACE.</small>
        {loginProblems.length > 0 && <div className="warning">{loginProblems.map(p => <div key={p}>{p}</div>)}</div>}
        <div className="welcome-actions">
          <button className="primary" disabled={!!busy || loginProblems.length > 0} onClick={signIn}>{busy || 'Save and check my login'}</button>
        </div>
      </section>}

      {step === 1 && <section>
        {loginOk && <div role="status" className="covered">✓ {loginOk}</div>}
        <p><b>Your start time</b></p>
        <input type="time" min="07:00" max="12:00" step="300" value={form.start} onChange={e => set({start: e.target.value})}/>
        <small>Your first row starts at this time.</small>
        <p><b>Lunch break</b></p>
        <select value={form.lunch} onChange={e => set({lunch: e.target.value})}>
          {LUNCH_OPTIONS.map(v => <option key={v} value={v}>{v === 'off' ? 'No lunch break' : v}</option>)}
        </select>
        <small>A 60-minute gap in your timesheet. You still get 9 hours of work rows.</small>
        <p><b>What your timesheet rows say in ACE</b></p>
        <div className="settings-grid">
          <label>Name of Client<input list="welcome-clients" value={form.tsClient} onChange={e => set({tsClient: e.target.value})}/></label>
          <label>Module<input list="welcome-modules" value={form.tsModule} onChange={e => set({tsModule: e.target.value})}/></label>
          <label>Usual task<select value={form.tsTaskName} onChange={e => set({tsTaskName: e.target.value})}>
            {(settings.taskNames || [form.tsTaskName]).map(n => <option key={n} value={n}>{n}</option>)}
          </select></label>
        </div>
        <datalist id="welcome-clients">{[...new Set(settings.clients || [])].map(c => <option key={c} value={c.trim()}/>)}</datalist>
        <datalist id="welcome-modules">{[...new Set(settings.modules || [])].map(m => <option key={m} value={m.trim()}/>)}</datalist>
        <small>Pick the client and module you write your timesheet against in ACE. Not sure? Ask your manager; you can change it later.</small>
        <label className="check settings-source">
          <input type="checkbox" checked={!!form.autoSave} onChange={e => set({autoSave: e.target.checked})}/>
          <span><b>Save my timesheet in ACE for me</b><br/><small>After filling, the app checks every row and clicks Save in ACE.
            Leave it off to click Save in ACE yourself.</small></span>
        </label>
        {timesheetProblems.length > 0 && <div className="warning">{timesheetProblems.map(p => <div key={p}>{p}</div>)}</div>}
        <div className="welcome-actions">
          <button className="ghost" disabled={!!busy} onClick={() => setStep(0)}>Back</button>
          <button className="primary" disabled={!!busy || timesheetProblems.length > 0} onClick={() => next()}>{busy || 'Next'}</button>
        </div>
      </section>}

      {step === 2 && <section>
        <AiTools value={form.agent} onChange={agent => set({agent})} autoTest/>
        <div className="welcome-actions">
          <button className="ghost" disabled={!!busy} onClick={() => setStep(1)}>Back</button>
          <button className="primary" disabled={!!busy} onClick={() => next()}>{busy || 'Next'}</button>
        </div>
      </section>}

      {step === 3 && <section>
        <p><b>What the app reads to draft your day</b></p>
        <p className="dash-muted">Everything is on to start with: your Documents, Desktop and Downloads folders, sent
          and received email subjects, meetings including Teams, the documents you opened anywhere (Word, Excel,
          PowerPoint, PDF…), browser page titles and your AI chats. Only the day being drafted is read, and passwords
          and app data are never read. Change any of it, or add whole drives, in Settings.</p>
        <p><b>Which tabs do you need?</b></p>
        <p className="dash-muted">Dashboard, Timesheet and Settings are always shown. Untick the tabs you don't use.</p>
        {OPTIONAL_TABS.map(([key, label, help]) => <label key={key} className="check settings-source">
          <input type="checkbox" checked={!form.hiddenTabs.includes(key)} onChange={e => showTab(key, e.target.checked)}/>
          <span><b>{label}</b><br/><small>{help}</small></span>
        </label>)}
        <label className="check settings-source">
          <input type="checkbox" checked={form.reminder !== false} onChange={e => set({reminder: e.target.checked})}/>
          <span><b>Draft my day at the end of my shift and catch up on missed days</b><br/><small>ACE Assistant starts when you sign in. After your shift it drafts the day with your AI helper and opens it for you to review. Nothing is saved in ACE until you press Fill or switch on filling by 10:30 in Settings.</small></span>
        </label>
        <div className="welcome-actions">
          <button className="ghost" disabled={!!busy} onClick={() => setStep(2)}>Back</button>
          <button className="primary" disabled={!!busy} onClick={() => next(true)}>{busy || 'Finish and open my dashboard'}</button>
        </div>
      </section>}

      {error && <div role="alert" className="error">{error}</div>}
      {version && <p className="welcome-version">ACE Assistant {version}</p>}
    </div>
  </div>;
}
