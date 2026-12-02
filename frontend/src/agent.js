// Helpers for drafting a day with the user's own coding agent.
export function agentPayload({date, toDate, range, notes, perDayMode, perDay, agent}) {
  return {fromDate:date, toDate:range ? toDate : null, agent,
    notes:perDayMode && range ? '' : notes, perDay:perDayMode && range ? perDay : {}};
}

// Drafts the agent submitted (for example from chat) that this browser has not shown yet.
export function newDrafts(list, seen) {
  return list.filter(d => !seen[d.date] || d.createdAt > seen[d.date]);
}

// Never overwrite a plan the user has edited; offer the incoming draft instead.
export function mergeIncomingDraft(plans, draft, edited) {
  const index = plans.findIndex(p => p.date === draft.date);
  if (index >= 0 && edited)
    return {plans, notice:`A new draft from your agent for ${draft.date} is ready. Load it?`};
  const next = index >= 0 ? plans.map((p, i) => i === index ? draft : p) : [...plans, draft];
  return {plans:next.sort((a, b) => a.date.localeCompare(b.date)), notice:null};
}

// Per-browser conveniences only; storage can be unavailable, so never let it break the page.
export function readStored(key, fallback) {
  try {
    const value = localStorage.getItem(key);
    return value === null ? fallback : JSON.parse(value);
  } catch (_) {
    return fallback;
  }
}
export function writeStored(key, value) {
  try {localStorage.setItem(key, JSON.stringify(value));} catch (_) { /* ignore */ }
}

// The watcher opens the page at /?review=YYYY-MM-DD; only a real date counts.
export function reviewFromSearch(search) {
  const value = new URLSearchParams(search || '').get('review');
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}

// Load the stored draft straight away (switching to its date), unless that would wipe edits on any day in view or
// interrupt a running fill/draft: then only offer it. `edited` is the {date: true} map of days changed by hand.
export function reviewAction({edited, busy}) {
  return busy || Object.values(edited || {}).some(Boolean) ? 'offer' : 'load';
}

// The days the open page reports with its poll, so the morning auto-fill leaves them alone: only days the user
// changed or is acting on (edited rows, a fill running or waiting to resume, a recording or a draft run for the days
// in view). A plan that is only loaded, such as the morning review, is not reported, so it is still filled. Days the
// last fill saved or found with entries, or that ACE now shows filled (`savedDays`), are done and never reported.
export function daysInUse({plans = [], edited = {}, filling = false, recording = false, drafting = false, viewDays = [],
  results = null, savedDays = {}}) {
  const planned = plans.map(p => p.date).filter(Boolean);
  const settled = new Set([
    ...(results?.days || []).filter(d => d.status === 'saved' || d.status === 'skipped').map(d => d.date),
    ...Object.keys(savedDays).filter(d => savedDays[d]?.status === 'filled'),
  ]);
  const days = [...planned.filter(d => edited[d]), ...(filling ? planned : []), ...(recording || drafting ? viewDays : [])];
  return [...new Set(days.filter(d => d && !settled.has(d)))].sort();
}
