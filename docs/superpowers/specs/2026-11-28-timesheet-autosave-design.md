# Timesheet auto-save after a verified fill — design (small change)

Asked for and approved by the user on 2026-11-28 ("in the last of the automation you need to click on the save button
too"; "after I approve it, it will fill in ACE"). Reverses the rule "timesheets are never saved by the app" for users
who switch the setting on.

## Why
The user reviews and approves the day's draft in the app, presses Fill, and then still has to switch to ACE and press
Save on every day. They want Fill to finish the job.

## Goals
- When the setting is on, a day whose fill passed every check is saved in ACE by clicking `btnSave`.
- After Save, the app re-reads the date on a fresh page and confirms ACE kept exactly the plan's rows.
- Result per day: `saved` ("Saved in ACE ✓") or `unconfirmed` ("Save not confirmed — check ACE"), never silent.
- Every save is in `runtime/audit.jsonl` with `submitted: true`.
- Setting `ACE_TIMESHEET_AUTOSAVE` (Settings tab switch), default off; on for this user's PC. Colleagues' copies
  track `main`, so nobody starts auto-saving without choosing it.

## Non-goals / anti-goals
- No save when anything in the fill failed (interrupted day, mismatched grid, zero-length rows ACE kept, date changed).
- No save of a day that already had saved entries (it is skipped, as today).
- No change to drafting; no auto-draft schedule yet (step 3 of the roadmap).

## Approaches
1. **Chosen — save at the end of `fill_one` behind a setting, verify on a fresh page.** Reuses the existing row
   verification and injected-row removal; one extra click and one read.
2. A separate "Save" button in the app after Fill — rejected: the user asked for one step.
3. Always save, no setting — rejected: colleagues would start auto-saving on their next update.

## Design
- `backend/app_timesheet.py`: `fill(plans, save=False)` → `fill_one(plan, save)`. After the rows are verified and
  injected rows removed: re-check date and grid (exactly the plan's rows), audit `before_save`, click
  `#…btnSave`, `settle`, then open a fresh page with `session.background(PATH)`, set the date, read the grid,
  drop ACE's injected zero-length rows, and compare with the plan (same count, `prefix_matches`). Audit `saved`
  (`submitted: true`) or `save_unconfirmed`. Close the fresh page; forget the draft tab for that date.
- `backend/main.py`: `/fill` passes `save=timesheet_autosave()`; `/health` `saveEnabled` reports it.
- Settings: `autoSave` in `SettingsUpdate` / `read_settings` / `save_settings` → `ACE_TIMESHEET_AUTOSAVE`.
- Frontend: Settings switch; Fill button reads "Fill & save in ACE ↗" when on; day cards show `saved` /
  `unconfirmed`; the "Nothing has been submitted by this app" note only when saving is off.
- `CLAUDE.md` rule updated; `docs/ace-portal-reference.md` notes what Save was observed to do once known.
