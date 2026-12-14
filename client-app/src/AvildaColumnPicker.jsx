import React, { useEffect, useId, useRef, useState } from 'react';
import { useWorkWindowActive } from './WorkWindowContext';
import { avildaEmChooser } from './avildaEmReference.mjs';
import './AvildaColumnPicker.css';

const searchText = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('lt');

export default function AvildaColumnPicker({ columns, busy = false, onInclude, onClose }) {
  const uid = useId();
  const active = useWorkWindowActive(), activeRef = useRef(active);
  activeRef.current = active;
  const dialog = useRef(null);
  const opener = useRef(null), focusedElement = useRef(null);
  const search = useRef(null);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState(() => columns.filter(c => c.visible).map(c => c.id));
  const [focused, setFocused] = useState('Sistema');
  const catalog = [...avildaEmChooser, { id: 'transport', label: 'Pristatymas', extra: true }];
  const shown = catalog.filter(c => searchText(c.label).includes(searchText(query.trim())));

  useEffect(() => {
    const node = dialog.current;
    if (!active) { if (node.open) node.close(); return; }
    if (!opener.current) opener.current = document.activeElement;
    node.showModal();
    if (focusedElement.current?.isConnected) focusedElement.current.focus();
    else search.current?.focus();
    return () => {
      if (node.contains(document.activeElement)) focusedElement.current = document.activeElement;
      if (node.open) node.close();
      if (activeRef.current && opener.current?.isConnected) opener.current.focus();
    };
  }, [active]);

  function toggle(id, checked) {
    if (busy || !columns.some(c => c.id === id)) return;
    setSelected(ids => checked ? [...new Set([...ids, id])] : ids.filter(value => value !== id));
  }
  function include(event) {
    event.preventDefault();
    if (busy || !selected.length) return;
    onInclude(columns.map(c => ({ ...c, visible: selected.includes(c.id) })));
  }

  return <dialog ref={dialog} className="avilda-column-picker" aria-labelledby={`${uid}-title`} onCancel={event => { event.preventDefault(); onClose(); }}>
    <header className="avcp-titlebar"><span id={`${uid}-title`}>Pridėti stulpelius</span><button type="button" aria-label="Uždaryti stulpelių pasirinkimą" onClick={onClose}>×</button></header>
    <form onSubmit={include}>
      <div className="avcp-toolbar">
        <div className="avcp-catalog-tools"><button type="button" disabled title="TODO: veiksmo reikšmė dar nepatvirtinta" aria-label="Katalogo veiksmas aukštyn — TODO">⌃</button><button type="button" disabled title="TODO: veiksmo reikšmė dar nepatvirtinta" aria-label="Katalogo atnaujinimo veiksmas — TODO">↔</button></div>
        <label className="avcp-search"><span className="avcp-sr-only">Ieškoti stulpelio</span><input ref={search} type="search" value={query} disabled={busy} onChange={event => setQuery(event.target.value)} autoComplete="off"/><span aria-hidden="true">⌕</span></label>
      </div>
      <ul className="avcp-list" aria-label="Stulpelių katalogas">
        {shown.map(c => {
          const available = !!c.id && columns.some(column => column.id === c.id);
          const reason = c.unavailable || 'Šio profilio versijoje laukas dar neprijungtas.';
          return <li key={c.label} className={`${focused === c.label ? 'avcp-focused ' : ''}${!available ? 'avcp-unavailable ' : ''}${c.extra ? 'avcp-extra' : ''}`} onClick={() => setFocused(c.label)} title={!available ? `TODO: ${reason}` : c.extra ? 'Papildomas Web Assessor laukas' : undefined}>
            <label><input type="checkbox" aria-label={`${c.label} matomas`} disabled={busy || !available} checked={available && selected.includes(c.id)} onFocus={() => setFocused(c.label)} onChange={event => toggle(c.id, event.target.checked)}/><span>{c.label}</span></label>
            {!available && <small>TODO · Dar neprijungta</small>}{c.extra && <small>Web Assessor</small>}
          </li>;
        })}
        {!shown.length && <li className="avcp-empty" role="status">Stulpelių nerasta.</li>}
      </ul>
      <footer><span className="avcp-selection" role="status">{selected.length ? `Pasirinkta: ${selected.length}` : 'Pasirinkite bent vieną stulpelį.'}</span><div><button type="submit" disabled={busy || !selected.length}>Įtraukti</button><button type="button" onClick={onClose}>Nutraukti</button></div></footer>
    </form>
  </dialog>;
}
