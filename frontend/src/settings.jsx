import React, {useEffect, useState} from 'react';
import {api} from './api';
import {LUNCH_OPTIONS, OPTIONAL_TABS, autoFillAllowed, formFrom, settingsPayload, settingsProblems, switchChange, toggleFolder} from './settings';
import {PageHeader} from './layout';
import {AiTools} from './ai-tools';
import {WHATS_NEW} from './whats-new';

const SECTIONS = [['account', 'Your ACE account'], ['sources', 'What the app may read'], ['folders', 'Folders and drives'],
  ['timesheet', 'Timesheet'], ['tabs', 'Tabs'], ['ai', 'AI helper'], ['whatsnew', 'What\'s new'], ['more', 'More (optional)']];

// The Settings tab: everything a new user sets once, kept in their own .env on this PC.
export function Settings({modeSwitch, onSaved}) {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState(null);
  const [typedFolder, setTypedFolder] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [login, setLogin] = useState(null);  // {ok, text} from the last login check

  const load = body => { setSettings(body); setForm(formFrom(body)); };
  useEffect(() => { api('/settings').then(load).catch(e => setError(e.message)); }, []);

  const header = action => <PageHeader title="Settings" description="Saved only on this computer. App updates never change them.">{action}</PageHeader>;
  if (!form) return <div className="app">{modeSwitch}{header(null)}
    <main className="dash">{error ? <div role="alert" className="error">{error}</div> : <p>Loading settings…</p>}</main>
  </div>;

  const set = patch => { setForm(f => ({...f, ...patch})); setMessage(''); };
  const setSource = (id, on) => set({sources: on ? [...form.sources, id] : form.sources.filter(s => s !== id)});
  const setFolder = (folder, on) => set({folders: toggleFolder(form.folders, folder, on)});
  const hasFolder = folder => toggleFolder(form.folders, folder, false).length < form.folders.length;
  const problems = settingsProblems(form, settings.passwordSaved);

  async function pickFolder() {
    setError('');
    try {
      const {folder} = await api('/settings/pick-folder', {});
      if (folder) setFolder(folder, true);
    } catch (e) { setError(e.message); }
  }

  // Reads ACE's client and module lists (the same refresh Create tasks uses), keeping the edits on this page.
  async function loadLists() {
    setBusy('Reading lists from ACE…'); setError('');
    try {
      await api('/task-options/refresh', {});
      setSettings(await api('/settings'));
    } catch (e) { setError(e.message); } finally { setBusy(''); }
  }

  async function testLogin() {
    setBusy('Signing in to ACE… (about 20 seconds)'); setLogin(null);
    try { setLogin({ok: true, text: (await api('/settings/test-login', {})).message}); }
    catch (e) { setLogin({ok: false, text: e.message}); } finally { setBusy(''); }
  }

  async function save() {
    setBusy('Saving…'); setError(''); setMessage('');
    try {
      const body = await api('/settings', settingsPayload(form));
      load(body.settings);
      setMessage(body.restart
        ? 'Saved. Close ACE Assistant and open it again so it signs in to ACE with the new login.'
        : 'Saved. The next draft uses these settings.');
      onSaved?.(body.settings);
      if (body.restart) await testLogin();  // a new login: say straight away whether ACE accepts it
    } catch (e) { setError(e.message); } finally { setBusy(''); }
  }
  const showTab = (key, on) => set({hiddenTabs: on ? form.hiddenTabs.filter(t => t !== key) : [...form.hiddenTabs, key]});

  return <div className="app">
    {modeSwitch}
    {header(<>
      {message && <span role="status" className="page-note">{message}</span>}
      <button className="primary" disabled={!!busy || problems.length > 0} onClick={save}>{busy || 'Save settings'}</button>
    </>)}
    <main className="dash">
     <div className="settings-layout">
      <nav className="settings-nav" aria-label="Settings sections">
        {SECTIONS.map(([id, label]) => <a key={id} href={'#settings-' + id}
          onClick={e => { e.preventDefault(); document.getElementById('settings-' + id)?.scrollIntoView({behavior: 'smooth', block: 'start'}); }}>{label}</a>)}
      </nav>
      <div className="settings">
      <section id="settings-account" className="panel dash-summary">
        <h3>Your ACE account</h3>
        <div className="settings-grid">
          <label>ACE user name<input value={form.username} autoComplete="username"
            onChange={e => set({username: e.target.value})}/></label>
          <label>ACE password<input type="password" value={form.password} autoComplete="current-password"
            placeholder={settings.passwordSaved ? 'Saved — leave empty to keep it' : ''}
            onChange={e => set({password: e.target.value})}/></label>
          <label>Your name as it appears in ACE<input value={form.name} placeholder="e.g. Asha Rao"
            onChange={e => set({name: e.target.value})}/></label>
        </div>
        <small>Your name is ticked in “Assign To” on tickets you create, and is used to find tickets assigned to you.</small>
        <div className="pick-tools">
          <button disabled={!!busy || !settings.configured} onClick={testLogin}
            title={settings.configured ? 'Signs in to ACE in the background to check the saved login. Changes nothing in ACE.' : 'Save your login first'}>
            Test my ACE login</button>
          {login && <span role="status" className={login.ok ? 'covered' : 'error-text'}>{login.ok ? '✓ ' : ''}{login.text}</span>}
        </div>
      </section>

      <section id="settings-sources" className="panel dash-summary">
        <h3>What the app may look at to draft your day</h3>
        <p className="dash-muted">All of these are on by default; untick anything you don't want read. Only the day you
          are drafting is read, and nothing is sent anywhere except to your AI helper.</p>
        {settings.sources.map(s => <label key={s.id} className="check settings-source">
          <input type="checkbox" disabled={!s.available} checked={form.sources.includes(s.id)}
            onChange={e => setSource(s.id, e.target.checked)}/>
          <span><b>{s.label}</b>{!s.available && <em> — not found on this computer</em>}<br/><small>{s.help}</small></span>
        </label>)}
      </section>

      <section id="settings-folders" className="panel dash-summary">
        <h3>Folders and drives</h3>
        <p className="dash-muted">The app looks at the documents, files and code you changed in these places that day. To
          start with: Documents, Desktop and Downloads, the folders most people use every day. Tick a whole drive if your
          work is elsewhere (Windows, program files and app data are always skipped), or add a folder. The first one is
          your main folder.</p>
        <div className="pick-tools">
          {settings.drives.map(d => <label key={d} className="check">
            <input type="checkbox" checked={hasFolder(d)} onChange={e => setFolder(d, e.target.checked)}/>Whole {d} drive
          </label>)}
        </div>
        <ul className="settings-folders">
          {form.folders.map((f, i) => <li key={f}><span>{f}{i === 0 && <em> (main)</em>}</span>
            <button className="ghost" onClick={() => setFolder(f, false)}>Remove</button></li>)}
          {!form.folders.length && <li><em>No folders chosen yet.</em></li>}
        </ul>
        <div className="pick-tools">
          <button onClick={pickFolder}>Add a folder…</button>
          <input aria-label="Folder path" placeholder="or paste a folder path, e.g. C:\Users\you\Documents"
            value={typedFolder} onChange={e => setTypedFolder(e.target.value)}/>
          <button disabled={!typedFolder.trim()}
            onClick={() => { setFolder(typedFolder.trim(), true); setTypedFolder(''); }}>Add</button>
        </div>
      </section>

      <section id="settings-timesheet" className="panel dash-summary">
        <h3>Timesheet</h3>
        <p className="dash-muted"><b>Your start time</b></p>
        <input type="time" min="07:00" max="12:00" step="300" value={form.start} onChange={e => set({start: e.target.value})}/>
        <small>Your first row starts at this time.</small>
        <label className="check"><input type="checkbox" checked={!!form.startFromPc} onChange={e => set({startFromPc: e.target.checked})}/>Start from when my PC is switched on</label>
        <small>ACE Assistant notes the first time it runs each morning and starts that day's timesheet then.</small>
        <p className="dash-muted"><b>Lunch break</b></p>
        <select value={form.lunch} onChange={e => set({lunch: e.target.value})}>
          {LUNCH_OPTIONS.map(v => <option key={v} value={v}>{v === 'off' ? 'No lunch break' : v}</option>)}
        </select>
        <small>A 60-minute gap in your timesheet. You still get 9 hours of work rows.</small>
        <p className="dash-muted"><b>Your timesheet rows in ACE</b></p>
        <div className="settings-grid">
          <label>Name of Client<input list="settings-clients" value={form.tsClient}
            onChange={e => set({tsClient: e.target.value})}/></label>
          <label>Module<input list="settings-modules" value={form.tsModule}
            onChange={e => set({tsModule: e.target.value})}/></label>
          <label>Task Name<select value={form.tsTaskName} onChange={e => set({tsTaskName: e.target.value})}>
            {(settings.taskNames || [form.tsTaskName]).map(n => <option key={n} value={n}>{n}</option>)}
          </select></label>
        </div>
        <datalist id="settings-clients">{[...new Set(settings.clients || [])].map(c => <option key={c} value={c.trim()}/>)}</datalist>
        <datalist id="settings-modules">{[...new Set(settings.modules || [])].map(m => <option key={m} value={m.trim()}/>)}</datalist>
        <small>Every row starts with these; you can change the Task Name of a row before filling.</small>
        {!settings.clients?.length && <div className="pick-tools">
          <button disabled={!!busy || !settings.configured} onClick={loadLists}>Load lists from ACE</button>
          <small>{settings.configured ? 'Reads the client and module names from ACE once, so you can pick yours.'
            : 'Save your ACE login first, then load the client and module lists.'}</small>
        </div>}
        <label className="check settings-source">
          <input type="checkbox" checked={!!form.autoSave} onChange={e => set(switchChange({autoSave: e.target.checked}))}/>
          <span><b>Save timesheets in ACE automatically</b><br/><small>After Fill has checked every row, the app clicks Save in ACE and checks the saved rows. Off: you click Save in ACE yourself.</small></span>
        </label>
        <label className="check settings-source">
          <input type="checkbox" checked={!!form.autoFill && autoFillAllowed(form)} disabled={!autoFillAllowed(form)}
            onChange={e => set({autoFill: e.target.checked})}/>
          <span><b>Fill and save my timesheet myself if it isn't done by 10:30</b><br/><small>Only past days that are still empty in ACE and already have a draft. Needs "Save timesheets in ACE automatically" and "Draft my day at the end of my shift and catch up on missed days" on. Mark holidays and leave on the Dashboard so they are not filled.</small></span>
        </label>
        <label className="check settings-source">
          <input type="checkbox" checked={form.reminder !== false} onChange={e => set(switchChange({reminder: e.target.checked}))}/>
          <span><b>Draft my day at the end of my shift and catch up on missed days</b><br/><small>ACE Assistant starts when you sign in. After your shift it drafts the day with your AI helper and opens it for you to review. Nothing is saved in ACE until you press Fill, unless you switch on filling by 10:30 above.</small></span>
        </label>
      </section>

      <section id="settings-tabs" className="panel dash-summary">
        <h3>Tabs</h3>
        <p className="dash-muted">Dashboard, Timesheet and Settings are always shown. Untick the tabs you don't use.</p>
        {OPTIONAL_TABS.map(([key, label, help]) => <label key={key} className="check settings-source">
          <input type="checkbox" checked={!form.hiddenTabs.includes(key)} onChange={e => showTab(key, e.target.checked)}/>
          <span><b>{label}</b><br/><small>{help}</small></span>
        </label>)}
      </section>

      <section id="settings-ai" className="panel dash-summary">
        <h3>AI helper</h3>
        <AiTools value={form.agent} onChange={agent => set({agent})}/>
      </section>

      <section id="settings-whatsnew" className="panel dash-summary">
        <h3>What's new</h3>
        {WHATS_NEW.slice(0, 5).map(e => <div key={e.date + e.title} className="whats-new-entry">
          <b>{e.title}</b> <small>{new Date(e.date + 'T12:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'})}</small>
          <ul>{e.items.map(i => <li key={i}>{i}</li>)}</ul>
        </div>)}
      </section>

      <details id="settings-more" className="panel dash-summary">
        <summary><h3 style={{display: 'inline'}}>More (optional)</h3></summary>
        <div className="settings-grid">
          <label>Voice typing key (Sarvam)<input type="password" value={form.speechKey}
            placeholder={settings.speechKeySaved ? 'Saved — leave empty to keep it' : 'Only needed for the microphone button'}
            onChange={e => set({speechKey: e.target.value})}/></label>
          <label>Your name in git commits (developers)<input value={form.gitAuthor}
            onChange={e => set({gitAuthor: e.target.value})}/></label>
        </div>
      </details>

      <section className="panel dash-summary">
        {error && <div role="alert" className="error">{error}</div>}
        {message && <div role="status" className="covered">{message}</div>}
        {problems.length > 0 && <div className="warning">{problems.map(p => <div key={p}>{p}</div>)}</div>}
        <div><button className="primary" disabled={!!busy || problems.length > 0} onClick={save}>{busy || 'Save settings'}</button></div>
      </section>
      </div>
     </div>
    </main>
  </div>;
}
