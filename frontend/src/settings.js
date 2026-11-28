// Pure helpers for the Settings tab (tested in settings.test.js).

// Adds or removes one folder, keeping order (the first folder is the main one) and ignoring case on Windows.
export function toggleFolder(folders, folder, on) {
  const same = f => f.toLowerCase().replace(/[\\/]+$/, '') === folder.toLowerCase().replace(/[\\/]+$/, '');
  const rest = folders.filter(f => !same(f));
  return on ? [...rest, folder] : rest;
}

// What is still missing before the settings can be saved, in plain words.
export function settingsProblems(form, passwordSaved) {
  const problems = [];
  if (!form.username.trim()) problems.push('Enter your ACE user name.');
  if (!form.password && !passwordSaved) problems.push('Enter your ACE password.');
  if (form.name.trim().length < 2) problems.push('Enter your name as it appears in ACE.');
  if (!form.folders.length) problems.push('Choose at least one folder or drive.');
  if (typeof form.tsClient === 'string' && !form.tsClient.trim()) problems.push('Choose your ACE client.');
  if (typeof form.tsModule === 'string' && !form.tsModule.trim()) problems.push('Choose your ACE module.');
  return problems;
}

// The settings sent to POST /settings from what the server returned plus the user's edits.
export function settingsPayload(form) {
  return {username: form.username.trim(), password: form.password, name: form.name.trim(),
    gitAuthor: form.gitAuthor.trim(), sources: form.sources, folders: form.folders, agent: form.agent,
    speechKey: form.speechKey.trim(), autoSave: !!form.autoSave, shift: form.shift === '9' ? '9' : '10',
    tsClient: form.tsClient.trim(), tsModule: form.tsModule.trim(), tsTaskName: form.tsTaskName};
}

export function formFrom(settings) {
  return {username: settings.username || '', password: '', name: settings.name || '',
    gitAuthor: settings.gitAuthor || '', folders: settings.folders || [], agent: settings.agent || '',
    sources: (settings.sources || []).filter(s => s.on && s.available).map(s => s.id), speechKey: '', autoSave: !!settings.autoSave,
    shift: settings.shift === '9' ? '9' : '10',
    // Your own ACE timesheet fields; the defaults are the developers' values.
    tsClient: settings.tsClient || 'Augastam (New Product)', tsModule: settings.tsModule || 'Augastam ai',
    tsTaskName: settings.tsTaskName || 'New Requirement'};
}
