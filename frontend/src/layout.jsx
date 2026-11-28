import React from 'react';
import {HelpButton} from './help';
import {versionLine} from './settings';

// The same top bar on every tab: brand, tabs, Help, and whose ACE account the app uses (design: Header).
export function TopBar({tabs, mode, onMode, account, version}) {
  return <header className="topbar">
    <div className="brand-group">
      <span className="brand"><span className="logo">a.</span> ACE <span className="brand-sub">Assistant</span>
        {version?.number && <span className="version-chip" title={versionLine(version) + ' · updates itself'}>v{version.number}</span>}
      </span>
      <div className="switch mode-switch" role="tablist" aria-label="Workspace">
        {tabs.map(([key, label]) => <button key={key} role="tab" aria-selected={mode === key}
          className={mode === key ? 'selected' : ''} onClick={() => onMode(key)}>{label}</button>)}
      </div>
      <HelpButton version={versionLine(version)}/>
    </div>
    {account && <span className="account-chip" title="The ACE account this app uses (change it in Settings)">
      <i/><b>ACE account</b> {account}</span>}
  </header>;
}

// Title, one line on what the page is for, and the page's main actions on the right (design: Page Header).
export function PageHeader({title, description, children}) {
  return <div className="page-header">
    <div className="page-title">
      <h1>{title}</h1>
      {description && <p>{description}</p>}
    </div>
    {children && <div className="page-actions">{children}</div>}
  </div>;
}

// 1-2-3 progress: steps up to `current` are done or in progress.
export function Stepper({steps, current}) {
  return <ol className="stepper" aria-label="Progress">
    {steps.map((label, i) => <li key={label} className={i < current ? 'done' : i === current ? 'current' : ''}
      aria-current={i === current ? 'step' : undefined}>
      <span>{i < current ? '✓' : i + 1}</span>{label}
    </li>)}
  </ol>;
}
