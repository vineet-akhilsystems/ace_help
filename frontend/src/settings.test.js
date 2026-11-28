import {describe, expect, it} from 'vitest';
import {formFrom, settingsPayload, settingsProblems, toggleFolder} from './settings';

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

describe('shift', () => {
  it('defaults to 10 and is sent in the payload', () => {
    expect(formFrom({username: 'asha'}).shift).toBe('10');
    expect(formFrom({username: 'asha', shift: '9'}).shift).toBe('9');
    expect(settingsPayload(formFrom({username: 'asha', shift: '9'})).shift).toBe('9');
    expect(settingsPayload(formFrom({username: 'asha'})).shift).toBe('10');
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
