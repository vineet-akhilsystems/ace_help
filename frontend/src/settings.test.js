import {describe, expect, it} from 'vitest';
import {OPTIONAL_TABS, aiChip, autoFillAllowed, formFrom, settingsPayload, settingsProblems, switchChange, toggleFolder, updateNote, versionLine, visibleModes} from './settings';

describe('toggleFolder', () => {
  it('adds at the end and removes regardless of case or trailing slash', () => {
    expect(toggleFolder(['C:\\Work'], 'D:\\', true)).toEqual(['C:\\Work', 'D:\\']);
    expect(toggleFolder(['C:\\Work', 'D:\\'], 'd:', false)).toEqual(['C:\\Work']);
    expect(toggleFolder(['C:\\Work'], 'c:\\work\\', true)).toEqual(['c:\\work\\']);
  });
});

describe('settingsProblems', () => {
  const form = {username: 'asha', password: '', name: 'Asha Rao', folders: ['C:\\Docs']};
  it('needs a password only when none is saved', () => {
    expect(settingsProblems(form, true)).toEqual([]);
    expect(settingsProblems(form, false)).toEqual(['Enter your ACE password.']);
  });
  it('lists every missing field', () => {
    expect(settingsProblems({username: ' ', password: 'x', name: 'A', folders: []}, true)).toHaveLength(3);
  });
});

describe('formFrom', () => {
  it('ticks only sources that are on and present on this PC, and never fills secrets', () => {
    const form = formFrom({username: 'asha', sources: [{id: 'email', on: true, available: false},
      {id: 'browser', on: true, available: true}, {id: 'recent', on: false, available: true}]});
    expect(form.sources).toEqual(['browser']);
    expect(form.password).toBe('');
    expect(settingsPayload(form)).toMatchObject({username: 'asha', password: '', speechKey: ''});
  });
});

describe('autoFill', () => {
  it('round-trips and is off unless saved on', () => {
    expect(settingsPayload(formFrom({username: 'asha', autoFill: true, autoSave: true})).autoFill).toBe(true);
    expect(settingsPayload(formFrom({username: 'asha', autoSave: true})).autoFill).toBe(false);
  });
  it('needs auto-save and the daily draft, in the saved settings and in the form', () => {
    expect(autoFillAllowed(formFrom({username: 'asha', autoSave: true}))).toBe(true);
    expect(autoFillAllowed(formFrom({username: 'asha', autoSave: true, reminder: false}))).toBe(false);
    expect(autoFillAllowed(formFrom({username: 'asha', autoSave: false}))).toBe(false);
    expect(settingsPayload(formFrom({username: 'asha', autoFill: true, autoSave: true, reminder: false})).autoFill).toBe(false);
    expect(settingsPayload(formFrom({username: 'asha', autoFill: true})).autoFill).toBe(false);
  });
  it('is cleared when auto-save or the daily draft is unticked, and kept otherwise', () => {
    expect(switchChange({reminder: false})).toEqual({reminder: false, autoFill: false});
    expect(switchChange({autoSave: false})).toEqual({autoSave: false, autoFill: false});
    expect(switchChange({reminder: true})).toEqual({reminder: true});
    expect(switchChange({autoSave: true})).toEqual({autoSave: true});
  });
});

describe('autoSave', () => {
  it('is read into the form and sent in the payload', () => {
    const form = formFrom({username: 'asha', autoSave: true});
    expect(form.autoSave).toBe(true);
    expect(settingsPayload(form).autoSave).toBe(true);
    expect(settingsPayload(formFrom({username: 'asha'})).autoSave).toBe(false);
  });
});

describe('ACE timesheet fields', () => {
  it('default to the developer values and are sent trimmed', () => {
    const form = formFrom({username: 'asha'});
    expect([form.tsClient, form.tsModule, form.tsTaskName]).toEqual(['Augastam (New Product)', 'Augastam ai', 'New Requirement']);
    const own = formFrom({username: 'asha', tsClient: 'Akhil HR', tsModule: 'Recruitment', tsTaskName: 'Conduct Interview'});
    expect(settingsPayload({...own, tsClient: ' Akhil HR '})).toMatchObject(
      {tsClient: 'Akhil HR', tsModule: 'Recruitment', tsTaskName: 'Conduct Interview'});
  });
  it('need a client and a module', () => {
    const form = {username: 'asha', password: '', name: 'Asha Rao', folders: ['C:\Docs'], tsClient: ' ', tsModule: ''};
    expect(settingsProblems(form, true)).toEqual(['Choose your ACE client.', 'Choose your ACE module.']);
  });
});

describe('tabs a person hides', () => {
  const modes = [['dashboard', 'Dashboard'], ['timesheet', 'Timesheet'], ['ideas', 'Ticket ideas'],
    ['tasks', 'Create tasks'], ['assign', 'Ticket assignment'], ['settings', 'Settings']];
  it('leaves hidden tabs out, except the one that is open', () => {
    expect(visibleModes(modes, ['ideas', 'assign']).map(m => m[0])).toEqual(['dashboard', 'timesheet', 'tasks', 'settings']);
    expect(visibleModes(modes, ['tasks'], 'tasks').map(m => m[0])).toContain('tasks');
    expect(OPTIONAL_TABS.map(t => t[0])).toEqual(['ideas', 'tasks', 'assign']);
  });
  it('round-trips hidden tabs and the reminder through the form', () => {
    const form = formFrom({username: 'asha', hiddenTabs: ['assign'], reminder: false});
    expect(settingsPayload(form)).toMatchObject({hiddenTabs: ['assign'], reminder: false});
    expect(settingsPayload(formFrom({username: 'asha'}))).toMatchObject({hiddenTabs: [], reminder: true});
  });
});

describe('updateNote', () => {
  it('shows once, after the version changed', () => {
    const version = {commit: 'b11ad57', note: 'Implement ACE job tracking'};
    expect(updateNote(version, null)).toBeNull();  // first run: nothing to announce
    expect(updateNote(version, 'b11ad57')).toBeNull();
    expect(updateNote(version, '7227f73')).toBe('Implement ACE job tracking');
    expect(updateNote({...version, number: '1.33'}, '7227f73')).toBe('Now version 1.33. Implement ACE job tracking');
    expect(updateNote(null, '7227f73')).toBeNull();
  });
});

describe('aiChip', () => {
  const tool = {id: 'claude', installed: true};
  it('says plainly where each AI helper stands', () => {
    expect(aiChip({installed: false}, null)).toEqual({text: 'Not installed', tone: 'off'});
    expect(aiChip(tool, null)).toEqual({text: 'Installed · not tested', tone: 'off'});
    expect(aiChip(tool, {state: 'ready'})).toEqual({text: 'Working', tone: 'ok'});
    expect(aiChip(tool, {state: 'signin'}).text).toBe('Not signed in');
    expect(aiChip(tool, {state: 'offline'}).text).toBe('No internet');
    expect(aiChip(tool, {state: 'ready'}, 'test').text).toBe('Testing…');
  });
});

describe('versionLine', () => {
  it('names the number, the date of the code and the commit', () => {
    expect(versionLine({number: '1.58', date: '2026-11-28', commit: 'a4f0436'})).toBe('Version 1.58 · 28 Nov 2026 · a4f0436');
    expect(versionLine(null)).toBe('');
  });
});

describe('start time and lunch', () => {
  it('defaults and round trip', () => {
    expect(formFrom({username: 'asha'})).toMatchObject({start: '09:45', startFromPc: false, lunch: 'off'});
    expect(formFrom({username: 'asha', shift: '9'}).start).toBe('08:45');
    const form = formFrom({username: 'asha', start: '08:30', startFromPc: true, lunch: '13:00'});
    expect(settingsPayload(form)).toMatchObject({start: '08:30', startFromPc: true, lunch: '13:00'});
    expect(settingsPayload(form)).not.toHaveProperty('shift');
  });
});

describe('start time problems', () => {
  const base = formFrom({username: 'asha', name: 'Asha K', folders: ['C:\\Work']});
  const msg = 'Enter a start time between 07:00 and 12:00.';
  it('blocks an empty, malformed or out-of-range start', () => {
    for (const start of ['', '9:45', '06:55', '12:05', '13:00']) {
      expect(settingsProblems({...base, start}, true)).toContain(msg);
    }
  });
  it('accepts 07:00, 09:45 and 12:00', () => {
    for (const start of ['07:00', '09:45', '12:00']) expect(settingsProblems({...base, start}, true)).not.toContain(msg);
  });
});
