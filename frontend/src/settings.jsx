import React, {useEffect, useState} from 'react';
import {api} from './api';
import {formFrom, settingsPayload, settingsProblems, toggleFolder} from './settings';

// The Settings tab: everything a new user sets once, kept in their own .env on this PC.
export function Settings({modeSwitch, onSaved}) {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState(null);
  const [typedFolder, setTypedFolder] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const load = body => { setSettings(body); setForm(formFrom(body)); };
  useEffect(() => { api('/settings').then(load).catch(e => setError(e.message)); }, []);

  if (!form) return <div className="app"><header><div className="brand-group">
    <span className="brand"><span className="logo">a.</span> ACE <span className="brand-sub">/ settings</span></span>
    {modeSwitch}</div></header>
    <main className="dash">{error ? <div role="alert" className="error">{error}</div> : <p>Loading settings…</p>}</main>
  </div>;

  const set = patch => { setForm(f => ({...f, ...patch})); setMessage(''); };
  const setSource = (id, on) => set({sources: on ? [...form.sources, id] : form.sources.filter(s => s !== id)});
  const setFolder = (folder, on) => set({folders: toggleFolder(form.folders, folder, on)});
  const hasFolder = folder => toggleFolder(form.folders, folder, false).length < form.folders.length;
  const problems = settingsProblems(form, settings.passwordSaved);
  const installedAgents = settings.agents.filter(a => a.installed);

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

  async function save() {
    setBusy('Saving…'); setError(''); setMessage('');
    try {
      const body = await api('/settings', settingsPayload(form));
      load(body.settings);
      setMessage(body.restart
        ? 'Saved. Close ACE Assistant and open it again so it signs in to ACE with the new login.'
        : 'Saved. The next draft uses these settings.');
      onSaved?.(body.settings);
    } catch (e) { setError(e.message); } finally { setBusy(''); }
  }

  return <div className="app">
    <header><div className="brand-group">
      <span className="brand"><span className="logo">a.</span> ACE <span className="brand-sub">/ settings</span></span>
      {modeSwitch}
    </div></header>
    <main className="dash settings">
      {!settings.configured && <section className="panel dash-summary">
        <h2>Welcome to ACE Assistant</h2>
        <p>Fill in this page once. Your login and choices stay on this computer only, and app updates never change them.</p>
      </section>}

      <section className="panel dash-summary">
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
      </section>

      <section className="panel dash-summary">
        <h3>What the app may look at to draft your day</h3>
        <p className="dash-muted">Only the day you are drafting is read, and nothing is sent anywhere except to the AI helper below.</p>
        {settings.sources.map(s => <label key={s.id} className="check settings-source">
          <input type="checkbox" disabled={!s.available} checked={form.sources.includes(s.id)}
            onChange={e => setSource(s.id, e.target.checked)}/>
          <span><b>{s.label}</b>{!s.available && <em> — not found on this computer</em>}<br/><small>{s.help}</small></span>
        </label>)}
      </section>

      <section className="panel dash-summary">
        <h3>Folders and drives</h3>
        <p className="dash-muted">The app looks at file names, documents and code changes you made in these places that day.
          The first one is your main folder.</p>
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

      <section className="panel dash-summary">
        <h3>Timesheet</h3>
        <p className="dash-muted"><b>Your shift</b></p>
        {[['9', '9 am – 6 pm'], ['10', '10 am – 7 pm']].map(([value, label]) => <label key={value} className="check">
          <input type="radio" name="shift" checked={form.shift === value} onChange={() => set({shift: value})}/>{label}
        </label>)}
        <small>Your timesheet starts 15 minutes before your shift: 08:45 or 09:45.</small>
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
          <input type="checkbox" checked={!!form.autoSave} onChange={e => set({autoSave: e.target.checked})}/>
          <span><b>Save timesheets in ACE automatically</b><br/><small>After Fill has checked every row, the app clicks Save in ACE and checks the saved rows. Off: you click Save in ACE yourself.</small></span>
        </label>
      </section>

      <section className="panel dash-summary">
        <h3>AI helper</h3>
        {installedAgents.length ? installedAgents.map(a => <label key={a.id} className="check">
          <input type="radio" name="agent" checked={form.agent === a.id} onChange={() => set({agent: a.id})}/>{a.label}
        </label>) : <p className="warning">No AI helper is installed on this computer, so “Draft with agent” is off.
          Ask your IT team to install Claude Code or Codex, then close and reopen ACE Assistant.
          You can still type or dictate your day in the Timesheet tab.</p>}
      </section>

      <details className="panel dash-summary">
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
    </main>
  </div>;
}
