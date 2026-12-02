import {describe, expect, it} from 'vitest';
import {WHATS_NEW, newEntries, pollPath, updateMessage} from './whats-new';

const list = [{date: '2026-12-02', title: 'B', items: ['b']}, {date: '2026-11-20', title: 'A', items: ['a']}];

describe('WHATS_NEW', () => {
  it('is newest first, starts with the auto-fill release and has no version numbers', () => {
    expect(WHATS_NEW[0].date).toBe('2026-12-02');
    expect(WHATS_NEW[0].title).toBe('Timesheets that fill themselves');
    expect(WHATS_NEW[0].items).toHaveLength(5);
    const dates = WHATS_NEW.map(e => e.date);
    expect([...dates].sort().reverse()).toEqual(dates);
    expect(JSON.stringify(WHATS_NEW)).not.toMatch(/\b1\.\d+\b/);
  });
});

describe('newEntries', () => {
  it('returns entries dated after the seen date, none when nothing was seen', () => {
    expect(newEntries(list, '2026-11-20').map(e => e.title)).toEqual(['B']);
    expect(newEntries(list, '2026-12-02')).toEqual([]);
    expect(newEntries(list, '2026-01-01').map(e => e.title)).toEqual(['B', 'A']);
    expect(newEntries(list, '')).toEqual([]);
    expect(newEntries(list, null)).toEqual([]);
  });
});

describe('updateMessage', () => {
  const version = {commit: 'abc', number: '1.60', note: 'Subject'};
  it('lists new titles with a link to what is new', () => {
    expect(updateMessage(version, 'old', '2026-11-20', list)).toEqual(
      {text: 'ACE Assistant was updated to version 1.60.', titles: ['B'], hasNew: true});
  });
  it('falls back to the one-line note with no new entries', () => {
    expect(updateMessage(version, 'old', '2026-12-02', list)).toEqual({text: 'Now version 1.60. Subject', titles: [], hasNew: false});
  });
  it('is null on first run or when the version was seen', () => {
    expect(updateMessage(version, null, '', list)).toBeNull();
    expect(updateMessage(version, 'abc', '2026-11-20', list)).toBeNull();
  });
});

describe('pollPath', () => {
  it('adds the open day only when there is one', () => {
    expect(pollPath('')).toBe('/health?page=1');
    expect(pollPath('2026-12-01')).toBe('/health?page=1&day=2026-12-01');
  });
});
