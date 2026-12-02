// What changed for people using ACE Assistant, newest first. Every user-facing release adds an entry here
// (plain, modest words, one sentence per item, no version numbers: the version comes from the git commit count).
import {updateNote} from './settings';

export const WHATS_NEW = [
  {date: '2026-12-02', title: 'Timesheets that fill themselves', items: [
    'After your day ends the app drafts your timesheet, and in the morning it checks the days you missed, then sends a notification that opens the day.',
    'You can set your own start time, or start from when your PC is switched on.',
    'You can add an optional 60-minute lunch break.',
    'If you switch it on, the app fills and saves past empty days by 10:30 from their drafts.',
    'This What\'s new list now shows in Settings and after an update.',
  ]},
];

// Entries dated after the date the person last saw (none on the first run, when that date is empty).
export function newEntries(list, seenDate) {
  if (!seenDate) return [];
  return list.filter(e => e.date > seenDate);
}

// The update note: null when nothing changed; with newer entries their titles and a link, else today's one-line note.
export function updateMessage(version, seenCommit, seenDate, list = WHATS_NEW) {
  const note = updateNote(version, seenCommit);
  if (note === null) return null;
  const fresh = newEntries(list, seenDate);
  if (!fresh.length) return {text: note, titles: [], hasNew: false};
  const number = version.number ? ` to version ${version.number}` : '';
  return {text: `ACE Assistant was updated${number}.`, titles: fresh.map(e => e.title), hasNew: true};
}

// The page poll URL; `day` is the date the Timesheet tab has open so auto-fill leaves that day alone.
export function pollPath(day) {
  return day ? `/health?page=1&day=${encodeURIComponent(day)}` : '/health?page=1';
}
