import React, {useEffect, useState} from 'react';

const DAILY = [
  ['Open Timesheet and pick the day.', 'Yesterday is a good habit; the Dashboard shows every day still missing.'],
  ['Get a draft.', 'Press “Draft with agent” and the AI helper reads your day. Or type or speak what you did, one line per task, and press “Make rows from my notes”.'],
  ['Check the rows.', 'Fix anything wrong: wording, times, task name or ticket. Then tick “I reviewed…”.'],
  ['Fill in ACE.', 'The app types the rows into ACE and checks them. With auto-save on it also clicks Save; otherwise click Save in ACE yourself.'],
  ['See it on the Dashboard.', 'Green days are saved in ACE. Red or amber days still need work.'],
];
const GOOD_TO_KNOW = [
  'Nothing is saved in ACE until you press Fill (or Create selected for tickets), unless you switch on filling by 10:30 in Settings.',
  'While the app works in ACE, a bar at the bottom right says what it is doing; press Stop to end it after the current day or ticket.',
  'Your login and choices stay on this computer. Change them any time in Settings.',
  'The app updates itself; you will see a short note when it has.',
];

// "How to use" next to the tabs: the daily routine in five steps.
export function HelpButton({version = ''}) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const close = e => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [open]);
  return <>
    <button className="ghost help-button" onClick={() => setOpen(true)} title="How to use ACE Assistant">Help</button>
    {open && <div className="help-backdrop" onClick={() => setOpen(false)}>
      <div className="panel help-panel" role="dialog" aria-modal="true" aria-labelledby="help-title" onClick={e => e.stopPropagation()}>
        <div className="help-head">
          <h2 id="help-title">How to use ACE Assistant</h2>
          <button className="ghost" onClick={() => setOpen(false)} aria-label="Close">Close</button>
        </div>
        <h3>Every day</h3>
        <ol className="help-steps">{DAILY.map(([title, text]) => <li key={title}><b>{title}</b> {text}</li>)}</ol>
        <h3>Good to know</h3>
        <ul>{GOOD_TO_KNOW.map(text => <li key={text}>{text}</li>)}</ul>
        {version && <p className="help-version">ACE Assistant {version}</p>}
      </div>
    </div>}
  </>;
}
