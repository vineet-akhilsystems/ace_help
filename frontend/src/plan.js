export function minute(time) {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) return NaN;
  const [h,m] = time.split(':').map(Number); return h * 60 + m;
}
export function total(tasks) {
  const sum = tasks.reduce((n,t) => n + minute(t.end) - minute(t.start), 0);
  if (!Number.isFinite(sum) || sum < 0) return '00:00';
  return `${String(Math.floor(sum/60)).padStart(2,'0')}:${String(sum%60).padStart(2,'0')}`;
}
const clock = m => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
// Minutes of work: the rows added up, a lunch gap not counted.
const workSum = tasks => tasks.reduce((n, t) => n + minute(t.end) - minute(t.start), 0);
export function adjustLongDay(plan) {
  const tasks = plan.tasks || [];
  if (!tasks.length) return plan;
  const sum = workSum(tasks);
  if (!Number.isFinite(sum) || sum < 570) return plan;
  if (tasks.some((task, i) => i && minute(task.start) < minute(tasks[i - 1].end))) return plan;
  const last = tasks.at(-1);
  const adjustedEnd = minute(last.end) - (sum - 555);
  if (minute(last.start) >= adjustedEnd) return plan;
  const updated = tasks.map((task, i) => i === tasks.length - 1 ? {...task, end: clock(adjustedEnd)} : task);
  return {...plan, tasks: updated, totalHours: total(updated)};
}
const clockText = clock;
// Mirrors validate_day in backend/app_rules.py: rows in order, at most one 30-60 minute gap (12:00-15:00), 9:00 to under 9:30 of work.
export function validation(plans, window = [585, 600]) {
  const issues = [];
  for (const p of plans) {
    const fail = msg => issues.push(`${p.date}: ${msg}`);
    if (!p.tasks.length) { fail('Add at least one task.'); continue; }
    const first = minute(p.tasks[0].start);
    if (!(first >= window[0] && first <= window[1])) fail(`Start between ${clockText(window[0])} and ${clockText(window[1])}.`);
    let cursor = first, worked = 0;
    const gaps = [];
    for (const t of p.tasks) {
      if (!t.description.trim() || t.description.length > 500) fail('Each description needs 1–500 characters.');
      if (t.ticket && !t.description.startsWith(`[${t.ticket}] `)) fail('The selected ticket must prefix its description.');
      const start = minute(t.start), end = minute(t.end);
      if (!(end > start) || start < cursor) fail('Times must be in order, without overlaps, and end after they start.');
      else if (start > cursor) gaps.push([cursor, start]);
      worked += end - start;
      cursor = end;
    }
    if (gaps.length > 1) fail('Only one gap (lunch) is allowed between tasks.');
    else if (gaps.length) {
      const [from, to] = gaps[0];
      if (!(to - from >= 30 && to - from <= 60 && from >= 720 && to <= 900))
        fail('A gap must last 30 to 60 minutes, start at 12:00 or later and end by 15:00.');
    }
    if (!(worked >= 540 && worked < 570)) fail('Total must be at least 9 hours and below 9 hours 30 minutes.');
  }
  return [...new Set(issues)];
}
// A row tagged with a ticket takes that ticket's client and module (when ACE listed them).
export function tagTask(task, ticket, tickets = []) {
  const text = task.description.replace(/^\[ASPL-\d{5,8}\]\s*/, '');
  const prefix = ticket ? `[${ticket}] ` : '';
  const found = ticket && tickets.find(t => t.ticket === ticket);
  const fields = found?.client?.trim() ? {client: found.client.trim(), ...(found.module?.trim() ? {module: found.module.trim()} : {})} : {};
  return {...task, ...fields, ticket: ticket || null, matchReason: ticket ? 'Selected by you.' : null,
    description: prefix + text.slice(0, 500 - prefix.length)};
}
// Each row needs a client and module that ACE knows (lists: {clients, modules} from GET /settings; empty: not read yet).
export function aceFieldIssues(plans, lists = {}) {
  const issues = [];
  for (const p of plans) p.tasks.forEach((t, i) => {
    for (const [field, label, choices] of [['client', 'client', lists.clients], ['module', 'module', lists.modules]]) {
      const value = (t[field] || '').trim();
      if (!value) issues.push(`${p.date}, row ${i + 1}: choose the ${label}.`);
      else if (choices?.length && !choices.some(c => optionKey(c) === optionKey(value)))
        issues.push(`${p.date}, row ${i + 1}: "${value}" is not an ACE ${label}. Pick one from the list.`);
    }
  });
  return issues;
}
// Condenses selected activity into one line per day and project, so "select all" fits the 20,000-character notes.
export function ideaNotes(items, manual = '') {
  const groups = new Map();
  for (const item of items) {
    const key = `${item.date} · ${item.repo || 'other work'}`;
    const kinds = groups.get(key) || new Map();
    const name = item.kind === 'commit' ? `"${item.title}"` : item.title.replace(/^[^:]+:\s*/, '');
    kinds.set(item.kind, [...(kinds.get(item.kind) || []), name]);
    groups.set(key, kinds);
  }
  const lines = [...groups].map(([key, kinds]) => key + ': ' + [...kinds].map(([kind, names]) =>
    `${kind}: ${[...new Set(names)].slice(0, 12).join(', ')}${names.length > 12 ? ` (+${names.length - 12} more)` : ''}`).join('; ') + '.');
  const head = 'Work I did that has no ACE ticket yet. Create one ticket per distinct piece of work and combine items that belong to the same work.';
  return [head, ...lines, ...(manual.trim() ? [manual.trim()] : [])].join('\n').slice(0, 20000);
}
// Drafts from your own past work ask "Have you completed this?"; the answer sets the ACE status.
// (The Target Date stays in the future: ACE rejects one before now.)
// Last sentence of a drafted Employee Remark; mirrors STATUS_DONE / STATUS_OPEN in backend/app_tasks.py.
export const STATUS_NOTES = {done: 'Status: completed and delivered from my side.', open: 'Status: in progress from my side.'};
// Keeps that status sentence true when the ticket's status changes; text the user rewrote is left alone.
export function syncStatusNote(task) {
  const remark = task.employeeRemarks || '';
  const done = /^completed$/i.test(String(task.status || '').trim());
  const [want, other] = done ? [STATUS_NOTES.done, STATUS_NOTES.open] : [STATUS_NOTES.open, STATUS_NOTES.done];
  return remark.includes(other) ? {...task, employeeRemarks: remark.replace(other, want)} : task;
}
// ACE ticket guideline (2026-12-09): a ticket about an issue needs its root cause (RCA) and the permanent fix in
// Employee Remarks, and a keyword naming the issue for the weekly report. Reminders only; they never block a save.
const ISSUE = /\b(bugs?|fix(e[sd])?|fixing|errors?|crash(e[sd])?|broken|not (working|saving|showing|loading|opening|printing))\b/i;
const RCA = /\b(root cause|rca)\b/i;
export function guidelineHints(task) {
  const hints = [];
  const issue = /^bug$/i.test(String(task.taskType || '').trim()) || ISSUE.test(task.description || '');
  if (issue && !RCA.test(task.employeeRemarks || ''))
    hints.push('ACE guideline: add the root cause (RCA) and the permanent fix to Employee Remarks, e.g. "Root cause: … Permanent fix: …".');
  if ((task.keyword || '').includes(','))
    hints.push('ACE guideline: make the keyword the name of the issue, e.g. "Prescription Print Issue", not a list of words.');
  return hints;
}
export function markDone(task, done, statuses) {
  return syncStatusNote({...task, done, status: snapOption(done ? 'Completed' : 'Open', statuses)});
}
// Drafted descriptions that admit the work is unfinished stay Open; everything else is Completed.
// Phrases are specific to unfinished work: bare "still", "remains", "needs to" or "worked on" also appear in finished work.
const IN_PROGRESS = new RegExp('\\b(' + [
  'still (needs?|has|have|to|in progress|pending|being|not)',
  'in progress', 'not yet',
  'pending (review|approval|testing|deployment|QA|from|on)', '(is|are) pending',
  'remain(s|ing)? (to be|open|unfinished|pending)',
  'to be (done|tested|configured|deployed)', '(has|have|needs?) to be',
  'will continue', 'ongoing work', 'work is ongoing',
  'need(s)? to (finish|complete|fix|test|check|deploy|review|update|add|do)',
  'still (waiting|open|blocked)', 'await(ing|s)', 'work remains', '(item|task|point|issue|bug)s? remaining',
  'not (finished|complete|completed|done|working)', 'blocked', 'on hold',
].join('|') + ')\\b', 'i');
// The agent writes "worked on" / "investigated" for anything not shown as finished (VOICE in agent_context.py), so
// those count as unfinished unless the same text also says something was finished.
const UNFINISHED_VERB = /\b(worked on|investigated|started|began|continued|looked into|working on)\b/i;
const FINISHING_VERB = /\b(shipped|deployed|delivered|completed|finished|fixed|resolved|released|switched (it )?on|merged|pushed)\b/i;
export function stillInProgress(text) {
  const s = String(text || '');
  return IN_PROGRESS.test(s) || (UNFINISHED_VERB.test(s) && !FINISHING_VERB.test(s));
}
// Ticks every draft and answers "Have you completed this?" from its own description.
export function autoMarkDone(tasks, statuses) {
  return tasks.map(t => ({...markDone(t, !stillInProgress(t.description), statuses), pick: true}));
}
export function completionIssues(tasks, numbers = tasks.map((_, i) => i + 1)) {
  return tasks.map((t, i) => t.askDone && t.done == null ? `Task ${numbers[i]}: answer "Have you completed this?"` : null).filter(Boolean);
}
// "Task 1: choose X." … "Task 16: choose X." → "Tasks 1–16: choose X." so a long batch stays readable.
export function groupIssues(issues) {
  const groups = new Map(), other = [];
  for (const issue of issues) {
    const m = /^Task (\d+): (.*)$/.exec(issue);
    if (m) groups.set(m[2], [...(groups.get(m[2]) || []), Number(m[1])]);
    else other.push(issue);
  }
  const ranges = ns => ns.sort((a, b) => a - b).reduce((out, n) => {
    const last = out.at(-1);
    if (last && n === last[1] + 1) last[1] = n; else out.push([n, n]);
    return out;
  }, []).map(([a, b]) => a === b ? `${a}` : `${a}–${b}`).join(', ');
  return [...other, ...[...groups].map(([msg, ns]) => `${ns.length > 1 ? 'Tasks' : 'Task'} ${ranges(ns)}: ${msg}`)];
}
// Review-only fields that never go to ACE.
export function aceTask({warnings, link, askDone, done, pick, existingTicket, outcome, linkedTicket, workDate, ...task}) {
  return {...task, effortDays:Number(task.effortDays), warnings:[]};
}
// Timesheet rows that still need an ACE ticket, grouped by day for /tasks/from-timesheet.
export function ticketlessRows(plans) {
  return plans.map(p => ({date:p.date, tasks:p.tasks.map((t, index) => ({index, description:t.description,
    minutes:minute(t.end) - minute(t.start), ...(t.client ? {client:t.client} : {}), ...(t.module ? {module:t.module} : {})})).filter(t => !p.tasks[t.index].ticket && t.minutes > 0)}))
    .filter(d => d.tasks.length);
}
// Tags each linked row with the ticket the user saved for it; returns the plans and how many rows changed.
export function applyTicketLinks(plans, links) {
  let applied = 0;
  const next = plans.map(p => {
    const mine = links.filter(l => l.date === p.date && l.ticket);
    if (!mine.length) return p;
    const tasks = p.tasks.map((t, i) => {
      const link = mine.find(l => l.index === i);
      if (!link || t.ticket) return t;
      applied++;
      return {...tagTask(t, link.ticket), matchReason:'New ticket you created for this work.'};
    });
    return {...p, tasks};
  });
  return {plans:next, applied};
}

// Defaults for tickets that back your own work (Ticket ideas, timesheet rows).
export const OWN_WORK = {taskType:'New Requirement', priority:'Medium', client:'Augastam (New Product)', module:'Augastam ai', status:'Open'};
// The same with the person's own client and module from Settings (GET /task-options -> ownWork).
export function ownWorkDefaults(own = {}) {
  return {...OWN_WORK, ...(own.client ? {client: own.client} : {}), ...(own.module ? {module: own.module} : {})};
}

export const TASK_REQUIRED = {taskType:'Task Type', priority:'Priority', client:'Client Name', module:'Module', status:'Task Status'};
export const TASK_MAX = 30;
const optionKey = s => String(s ?? '').replace(/\s+/g, ' ').trim().toLowerCase();
// The names a pick list offers for what was typed (null or blank: all of them): every typed word must be in the name.
export function pickOptions(options, query) {
  const words = optionKey(query).split(' ').filter(Boolean);
  const seen = new Set();
  return (options || []).filter(o => {
    const key = optionKey(o);
    if (!key || seen.has(key) || !words.every(w => key.includes(w))) return false;
    seen.add(key);
    return true;
  });
}
// Which offered name Enter takes: the exact one typed, else the first; none while the box is empty.
export function firstPick(found, typed) {
  if (!optionKey(typed) || !found.length) return -1;
  return Math.max(0, found.findIndex(o => optionKey(o) === optionKey(typed)));
}
// ACE option texts carry stray spaces ("Cloud LIS "); match loosely, keep ACE's exact text.
export function snapOption(value, choices) {
  if (!value || !choices) return value;
  if (choices.includes(value)) return value;
  return choices.find(c => optionKey(c) === optionKey(value)) ?? value;
}
export function taskIssues(tasks, options, numbers = tasks.map((_, i) => i + 1), now = new Date()) {
  const issues = [];
  if (tasks.length > TASK_MAX) issues.push(`ACE fills at most ${TASK_MAX} tasks at a time; remove ${tasks.length - TASK_MAX}.`);
  tasks.forEach((t, i) => {
    const fail = msg => issues.push(`Task ${numbers[i]}: ${msg}`);
    for (const [field, label] of Object.entries(TASK_REQUIRED)) {
      if (!t[field]) fail(`choose ${label}.`);
      else if (options && !options[field]?.includes(snapOption(t[field], options[field]))) fail(`${label} "${t[field]}" is not an ACE option.`);
    }
    if (t.frdNature && options && !options.frdNature?.includes(snapOption(t.frdNature, options.frdNature))) fail('FRD Nature is not an ACE option.');
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(t.targetDate || '')) fail('set Target Date.');
    else if (new Date(t.targetDate) < now) fail('Target Date must be later than now (ACE replaces a past date).');
    if (!(Number(t.effortDays) > 0 && Number(t.effortDays) <= 365)) fail('Effort in Days must be above 0.');
    for (const [field, label] of [['keyword','Keyword'],['description','Description'],['clientRemarks','Client Remarks'],['employeeRemarks','Employee Remarks']])
      if (!t[field]?.trim()) fail(`${label} is required.`);
    if ((t.keyword || '').trim().length > 25) fail('Keyword must be 25 characters or fewer (ACE cuts the rest).');
  });
  if (!tasks.length) issues.push('Add at least one task.');
  return issues;
}
// After Create selected in ACE: return to the Timesheet only when the batch had timesheet rows and every ticket sent
// came back with its number (results are in the order sent; a missing one was not started). Otherwise stay here so
// the problem stays in view.
export function backToTimesheet(sent, results) {
  return sent.some(t => t.link) && sent.every((_, k) => !!results[k]?.ticket);
}

// Ticket dropdown choices: number, status and a short description, so a person can pick the right ticket
// without remembering numbers. A chosen ticket missing from the list stays first, with just its number.
export function ticketOptions(current, tickets, max = 110) {
  const options = tickets.map(({ticket, description = '', status = ''}) => {
    const text = [ticket, status, description.replace(/\s+/g, ' ').trim()].filter(Boolean).join(' · ');
    return {value: ticket, label: text.length > max ? text.slice(0, max - 1).trimEnd() + '…' : text, title: description};
  });
  return current && !tickets.some(t => t.ticket === current)
    ? [{value: current, label: current, title: ''}, ...options] : options;
}
