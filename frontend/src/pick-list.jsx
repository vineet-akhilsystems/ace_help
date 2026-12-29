import React, {useEffect, useId, useRef, useState} from 'react';
import {firstPick, pickOptions} from './plan';

// A text box with ACE's list under it (clients, modules). Clicking it always offers the whole list, also when a name
// is already filled in; a browser datalist then offers only the names that match the box. Typing narrows the list.
export function PickList({label, noun, value, options, disabled, onChange, placeholder}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState(null);  // null: nothing typed since the list opened
  const [active, setActive] = useState(-1);
  const id = useId(), listRef = useRef(null);
  const shown = open && !disabled;
  const found = shown ? pickOptions(options, query) : [];

  const show = () => {
    if (shown) return;
    setQuery(null); setOpen(true);
    setActive(pickOptions(options, null).findIndex(o => o.trim() === (value || '').trim()));
  };
  const pick = option => {onChange(option); setOpen(false);};
  useEffect(() => {if (shown) listRef.current?.scrollIntoView({block:'nearest'});}, [shown]);
  useEffect(() => {
    if (shown) listRef.current?.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'});
  }, [shown, active]);

  function onKeyDown(e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (!shown) show();
      else if (found.length) setActive(a => e.key === 'ArrowDown' ? Math.min(a + 1, found.length - 1) : Math.max(a - 1, 0));
    } else if (e.key === 'Enter' && shown) {
      e.preventDefault();
      if (found[active] !== undefined) pick(found[active]);
    } else if (e.key === 'Escape' && shown) {
      e.preventDefault(); setOpen(false);
    }
  }

  return <span className="pick-list">
    <input role="combobox" aria-label={label} aria-expanded={shown} aria-controls={id} aria-autocomplete="list"
      aria-activedescendant={shown && found[active] !== undefined ? `${id}-${active}` : undefined}
      autoComplete="off" value={value} disabled={disabled} placeholder={placeholder}
      onFocus={e => e.target.select()} onClick={show} onBlur={() => setOpen(false)} onKeyDown={onKeyDown}
      onChange={e => {
        const typed = e.target.value;
        onChange(typed); setQuery(typed); setActive(firstPick(pickOptions(options, typed), typed)); setOpen(true);
      }}/>
    {/* preventDefault keeps the focus in the box, and stops the surrounding label from clicking it open again. */}
    {shown && <span className="pick-menu" id={id} role="listbox" aria-label={`ACE ${noun}s`} ref={listRef}
      onMouseDown={e => e.preventDefault()} onClick={e => e.preventDefault()}>
      {found.map((o, i) => <span key={o} id={`${id}-${i}`} role="option" aria-selected={i === active}
        className={i === active ? 'active' : ''} onClick={() => pick(o)}>{o.trim()}</span>)}
      {!found.length && <span className="pick-empty">{options?.length ? `No ACE ${noun} matches "${query}".`
        : `The ${noun} list has not been read from ACE yet. Load it in Settings, or type the exact name.`}</span>}
    </span>}
  </span>;
}
