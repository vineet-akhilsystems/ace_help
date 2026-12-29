// What changed for people using ACE Assistant, newest first. Every user-facing release adds an entry here
// (plain, modest words, one sentence per item, no version numbers: the version comes from the git commit count).
import {updateNote} from './settings';

export const WHATS_NEW = [
  {date: '2026-12-29', title: 'Choosing another client works again', items: [
    'Clicking Client or Module now shows the whole ACE list, also when the row already has a name; type to narrow it.',
    'After you read the lists from ACE, every tab offers them straight away, without reloading the page.',
  ]},
  {date: '2026-12-09', title: 'A reminder to fill today before you leave', items: [
    'Today\'s timesheet is now drafted 30 minutes before your day ends, so you can fill it before you leave.',
    'Until your day ends, a reminder comes every 15 minutes while today is still empty in ACE.',
  ]},
  {date: '2026-12-09', title: 'Tickets follow the new ACE guideline', items: [
    'Drafted tickets now get a keyword that names the issue, such as "Prescription Print Issue", for the weekly report.',
    'For an issue, Employee Remarks now give the root cause and the permanent fix when your notes say them.',
    'Create tasks reminds you when a ticket about an issue has no root cause in Employee Remarks.',
  ]},
  {date: '2026-12-09', title: 'A clearer Setup on new computers', items: [
    'Setup now shows its six steps as a checklist that ticks off as each one finishes.',
    'Ace, the app\'s green tile, keeps you company while it installs: his eyes follow your mouse and he answers a click.',
  ]},
  {date: '2026-12-08', title: 'Leave and filled days are kept safe', items: [
    'Days you mark as leave and the days found filled in ACE are now kept even when Windows or another program holds the file for a moment.',
    'If a check of ACE fails, a day already found filled stays filled instead of showing "Could not check ACE".',
  ]},
  {date: '2026-12-08', title: 'Check timesheet tickets before they are created', items: [
    'Review & create tickets on the Timesheet now opens the drafts on Create tasks, so you can change the status, client or anything else first.',
    'Nothing is saved in ACE until you press Create selected in ACE.',
    'Once the tickets are saved, the app goes back to your timesheet day with the rows tagged, ready to fill.',
    'If a past working day is still empty in ACE, you get a reminder every 30 minutes until 11:00, then every hour until your day ends.',
    'The app now also runs in the background on a Mac, with the same daily drafts and notifications.',
  ]},
  {date: '2026-12-04', title: 'A client for each timesheet row', items: [
    'Each row in your plan now has its own client and module, so one day can cover work for several clients.',
    'A row with a ticket takes the ticket\'s client; other rows take the client their description names, and you can change it before filling.',
    'The single client, module and task name in Settings are gone.',
  ]},
  {date: '2026-12-02', title: 'Timesheets that fill themselves', items: [
    'After your day ends the app drafts your timesheet, and in the morning it checks the days you missed, then sends a notification that opens the day.',
    'You can set your own start time, or start from when your PC is switched on.',
    'You can add an optional 60-minute lunch break.',
    'If you switch it on, the app fills and saves past empty days by 10:30 from their drafts.',
    'This What\'s new list now shows in Settings and after an update.',
  ]},
];

// The marker stored as `ace-seen-whats-new`: one entry's identity (the list is newest first).
export const entryKey = e => `${e.date} ${e.title}`;

// Entries listed before the seen key (newest first, so those are the newer ones). With no stored key, or one no
// longer in the list (an upgrade from a version that did not store it), only the latest entry.
export function newEntries(list, seenKey) {
  const at = seenKey ? list.findIndex(e => entryKey(e) === seenKey) : -1;
  return at < 0 ? list.slice(0, 1) : list.slice(0, at);
}

// The update note: null when nothing changed; with newer entries their titles and a link, else today's one-line note.
export function updateMessage(version, seenCommit, seenKey, list = WHATS_NEW) {
  const note = updateNote(version, seenCommit);
  if (note === null) return null;
  const fresh = newEntries(list, seenKey);
  if (!fresh.length) return {text: note, titles: [], hasNew: false};
  const number = version.number ? ` to version ${version.number}` : '';
  return {text: `ACE Assistant was updated${number}.`, titles: fresh.map(e => e.title), hasNew: true};
}

// The page poll URL; `days` are the dates the user changed or is acting on (daysInUse), so auto-fill leaves them alone.
export function pollPath(days) {
  const list = [days].flat().filter(Boolean);
  return list.length ? `/health?page=1&day=${list.map(encodeURIComponent).join(',')}` : '/health?page=1';
}
