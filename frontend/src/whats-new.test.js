import {describe, expect, it} from 'vitest';
import {WHATS_NEW, entryKey, newEntries, pollPath, updateMessage} from './whats-new';

const list = [{date: '2026-12-02', title: 'B', items: ['b']}, {date: '2026-11-20', title: 'A', items: ['a']}];

describe('WHATS_NEW', () => {
  it('is newest first, starts with the fill-today reminder release and has no version numbers', () => {
    expect(WHATS_NEW[0].date).toBe('2026-12-09');
    expect(WHATS_NEW[0].title).toBe('A reminder to fill today before you leave');
    expect(WHATS_NEW[1].title).toBe('Tickets follow the new ACE guideline');
    const dates = WHATS_NEW.map(e => e.date);
    expect([...dates].sort().reverse()).toEqual(dates);
    expect(JSON.stringify(WHATS_NEW)).not.toMatch(/\b1\.\d+\b/);
  });
});

describe('entryKey and newEntries', () => {
  it('lists the entries before the seen key, so a same-day second entry shows', () => {
    const l = [{date: '2026-12-02', title: 'C'}, {date: '2026-12-02', title: 'B'}, {date: '2026-11-20', title: 'A'}];
    expect(entryKey(l[1])).toBe('2026-12-02 B');
    expect(newEntries(l, '2026-12-02 B').map(e => e.title)).toEqual(['C']);
    expect(newEntries(l, '2026-12-02 C')).toEqual([]);
    expect(newEntries(l, '2026-11-20 A').map(e => e.title)).toEqual(['C', 'B']);
  });
  it('shows only the latest entry when no key is stored (an upgrade from an older version)', () => {
    expect(newEntries(list, '').map(e => e.title)).toEqual(['B']);
    expect(newEntries(list, null).map(e => e.title)).toEqual(['B']);
    expect(newEntries(list, 'unknown').map(e => e.title)).toEqual(['B']);
  });
});

describe('updateMessage', () => {
  const version = {commit: 'abc', number: '1.60', note: 'Subject'};
  it('lists new titles with a link to what is new', () => {
    expect(updateMessage(version, 'old', '2026-11-20 A', list)).toEqual(
      {text: 'ACE Assistant was updated to version 1.60.', titles: ['B'], hasNew: true});
  });
  it('shows the latest entry on an upgrade with no stored key', () => {
    expect(updateMessage(version, 'old', '', list).titles).toEqual(['B']);
  });
  it('falls back to the one-line note with no new entries', () => {
    expect(updateMessage(version, 'old', '2026-12-02 B', list)).toEqual({text: 'Now version 1.60. Subject', titles: [], hasNew: false});
  });
  it('is null for a new user or when the version was seen', () => {
    expect(updateMessage(version, null, '', list)).toBeNull();
    expect(updateMessage(version, 'abc', '2026-11-20 A', list)).toBeNull();
  });
});

describe('pollPath', () => {
  it('adds every open day, comma separated, only when there are some', () => {
    expect(pollPath([])).toBe('/health?page=1');
    expect(pollPath('')).toBe('/health?page=1');
    expect(pollPath(['2026-12-01'])).toBe('/health?page=1&day=2026-12-01');
    expect(pollPath(['2026-12-01', '2026-12-02'])).toBe('/health?page=1&day=2026-12-01,2026-12-02');
  });
});
