# Own start time, start from PC switch-on, and a lunch break — design (small project)

Asked for by the user on 2026-12-01: "there should be provision to change the time, like 8:45 … based on the time when
the laptop was on till 9 hours; also 1 hour is usually a break for lunch, after 12–3." The user chose option B (lunch
is a gap; the day still has 9:00–9:30 of work rows) and asked me to decide the rest ("go with the recommended").

## Why
Today the timesheet only knows the 9–6 and 10–7 shifts (first row 08:45 or 09:45) and writes one unbroken block of
rows with no lunch. People start at other times and take lunch.

## Decisions
- **Start time** `ACE_START=HH:MM` (Settings "Your start time", 07:00–12:00). Unset → from the old `ACE_SHIFT`
  (`'9'` → 08:45, else 09:45), so nobody's timesheet changes on update. The first row may start up to 15 minutes later
  (window `[start, start+15]`), as today.
- **Start from PC switch-on** `ACE_START_FROM_PC=1` (Settings switch, default off). The launcher's watcher records the
  first time it runs each day at or after 05:00 in `runtime/day_start.json` (`{"YYYY-MM-DD": "HH:MM"}`, 30 days kept),
  rounded **up** to 5 minutes and clamped to 07:00–12:00. Drafts for a day use that time when recorded, else
  `ACE_START`. With this on, the first-row window is 07:00–12:15 (any recorded time fits; edits stay possible).
- **Lunch** `ACE_LUNCH=HH:MM` or `off` (Settings, choices 12:00–14:00 in 15-minute steps, **default `off`** so
  colleagues are unchanged; the user switches it on). Allocation keeps 9:00–9:30 of work and puts one 60-minute gap at
  the task boundary closest to the lunch time that lies within 12:00–14:00; when no boundary lies there, the task that
  spans the lunch time is split into two rows (same description, ticket and task name) around the gap.
- **Validation** (backend `validate_day`, frontend `validation`): rows in order; at most **one** gap, 30–60 minutes,
  starting at or after 12:00 and ending at or before 15:00; no overlaps; work total (sum of rows) ≥ 09:00 and < 09:30;
  `totalHours` = sum of rows. A day without a gap is still valid.
- **Evening draft time** = start + 9 h 15 min (unchanged for the old shifts: 18:00 / 19:00), +1 h when a lunch
  break is set (asked 2026-12-01), using the day's start
  (recorded PC time when that mode is on). Catch-up from start − 30 min. `ACE_DAILY_WATCH_AT` still overrides.
- `/health.shift` keeps `{start, earliest, latest}` (today's) and adds `lunch` (`"HH:MM"` or null).

## Non-goals
- Reading Windows boot/log-on events (the watcher's first run is the switch-on time on every OS).
- Lunch of a length other than 60 minutes in drafts (users may edit it to 30–60).

## Risk to watch
ACE has only been filled with gap-free days. The first fill with a lunch gap should be watched; if ACE rejects or
alters a gap, the rows must be re-checked (`debugging-ace-fills`).

## Approaches
1. **Chosen — rules in `app_rules` (one row-placement helper used by both allocators), mirrored in `plan.js`.**
2. A lunch "row" (option C) — rejected by the user's choice of B.
3. Shift the whole day later instead of a gap — rejected: no visible lunch.
