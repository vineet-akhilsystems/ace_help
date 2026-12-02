// Pure helpers for the Settings tab (tested in settings.test.js).

// Adds or removes one folder, keeping order (the first folder is the main one) and ignoring case on Windows.
export function toggleFolder(folders, folder, on) {
  const same = f => f.toLowerCase().replace(/[\\/]+$/, '') === folder.toLowerCase().replace(/[\\/]+$/, '');
  const rest = folders.filter(f => !same(f));
  return on ? [...rest, folder] : rest;
}

const startOk = t => /^([01]\d|2[0-3]):[0-5]\d$/.test(t) && t >= '07:00' && t <= '12:00';

// What is still missing before the settings can be saved, in plain words.
export function settingsProblems(form, passwordSaved) {
  const problems = [];
  if (!form.username.trim()) problems.push('Enter your ACE user name.');
  if (!form.password && !passwordSaved) problems.push('Enter your ACE password.');
  if (form.name.trim().length < 2) problems.push('Enter your name as it appears in ACE.');
  if (typeof form.start === 'string' && !startOk(form.start)) problems.push('Enter a start time between 07:00 and 12:00.');
  if (!form.folders.length) problems.push('Choose at least one folder or drive.');
  if (typeof form.tsClient === 'string' && !form.tsClient.trim()) problems.push('Choose your ACE client.');
  if (typeof form.tsModule === 'string' && !form.tsModule.trim()) problems.push('Choose your ACE module.');
  return problems;
}

// Lunch break choices: 'off', then 12:00 to 14:00 in 15-minute steps.
export const LUNCH_OPTIONS = ['off', ...Array.from({length: 9}, (_, i) => clock(720 + i * 15))];
function clock(m) { return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`; }

// Filling by 10:30 runs in the daily draft's morning check and saves through auto-save, so it needs both on.
export function autoFillAllowed(form) {
  return !!form.autoSave && form.reminder !== false;
}

// A change to a timesheet switch; unticking auto-save or the daily draft also unticks filling by 10:30.
export function switchChange(change) {
  return change.autoSave === false || change.reminder === false ? {...change, autoFill: false} : change;
}

// The settings sent to POST /settings from what the server returned plus the user's edits.
export function settingsPayload(form) {
  return {username: form.username.trim(), password: form.password, name: form.name.trim(),
    gitAuthor: form.gitAuthor.trim(), sources: form.sources, folders: form.folders, agent: form.agent,
    speechKey: form.speechKey.trim(), autoSave: !!form.autoSave, autoFill: !!form.autoFill && autoFillAllowed(form), start: form.start, startFromPc: !!form.startFromPc, lunch: form.lunch || 'off',
    tsClient: form.tsClient.trim(), tsModule: form.tsModule.trim(), tsTaskName: form.tsTaskName,
    hiddenTabs: form.hiddenTabs || [], reminder: form.reminder !== false};
}

export function formFrom(settings) {
  return {username: settings.username || '', password: '', name: settings.name || '',
    gitAuthor: settings.gitAuthor || '', folders: settings.folders || [], agent: settings.agent || '',
    sources: (settings.sources || []).filter(s => s.on && s.available).map(s => s.id), speechKey: '', autoSave: !!settings.autoSave, autoFill: !!settings.autoFill,
    start: settings.start || (settings.shift === '9' ? '08:45' : '09:45'), startFromPc: !!settings.startFromPc,
    lunch: settings.lunch || 'off',
    // Your own ACE timesheet fields; the defaults are the developers' values.
    tsClient: settings.tsClient || 'Augastam (New Product)', tsModule: settings.tsModule || 'Augastam ai',
    tsTaskName: settings.tsTaskName || 'New Requirement',
    hiddenTabs: settings.hiddenTabs || [], reminder: settings.reminder !== false};
}

// Tabs a person may hide when they do not use them (Dashboard, Timesheet and Settings always stay).
export const OPTIONAL_TABS = [
  ['ideas', 'Ticket ideas', 'Finds work in your files that may need an ACE ticket (mostly for developers).'],
  ['tasks', 'Create tasks', 'Drafts ACE tickets from your notes and creates the ones you pick.'],
  ['assign', 'Ticket assignment', 'Creates tickets for other people from the team bug sheet (team leads).'],
];

// The tabs to show: hidden ones are left out unless it is the open one (a cross-tab jump may open it).
export function visibleModes(modes, hidden = [], current = '') {
  return modes.filter(([key]) => key === current || !hidden.includes(key));
}

// The "updated" note to show once after an update: null on the first run and when this version was already seen.
export function updateNote(version, seenCommit) {
  if (!version?.commit || !seenCommit || seenCommit === version.commit) return null;
  const now = version.number ? `Now version ${version.number}. ` : '';
  return now + (version.note || 'A new version is running.');
}

// "Version 1.58 · 28 Nov 2026 · a4f0436" for Help, the welcome and the top bar's tooltip ('' while unknown).
export function versionLine(version) {
  if (!version?.number) return '';
  const day = version.date ? new Date(version.date + 'T12:00:00').toLocaleDateString('en-GB',
    {day: 'numeric', month: 'short', year: 'numeric'}) : '';
  return ['Version ' + version.number, day, version.commit].filter(Boolean).join(' · ');
}

// The status chip of one AI helper: what the person sees next to its name.
export function aiChip(tool, result, working) {
  if (working === 'install') return {text: 'Installing…', tone: 'busy'};
  if (working === 'test') return {text: 'Testing…', tone: 'busy'};
  if (!tool.installed) return {text: 'Not installed', tone: 'off'};
  const states = {ready: ['Working', 'ok'], signin: ['Not signed in', 'warn'], offline: ['No internet', 'bad'],
    limit: ['Plan limit reached', 'warn'], error: ['Not working', 'bad'], missing: ['Not installed', 'off']};
  const [text, tone] = states[result?.state] || ['Installed · not tested', 'off'];
  return {text, tone};
}
