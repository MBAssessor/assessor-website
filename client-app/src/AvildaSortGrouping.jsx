import React, { useEffect, useId, useRef, useState } from 'react';
import { avildaEmChooser } from './avildaEmReference.mjs';
import './AvildaSortGrouping.css';

export const sortNames = Object.freeze({ last_message_at: 'Paskutinio pranešimo data', created_at: 'Sukūrimo data', updated_at: 'Atnaujinimo data', lrn: 'LRN', mrn: 'MRN' });
const bindings = { 'Numeris (LRN)': 'lrn', MRN: 'mrn', Data: 'created_at', 'Paskutinio pranešimo data': 'last_message_at' };
const fields = [...avildaEmChooser.map(c => ({ key: bindings[c.label] || null, label: c.label === 'Data' ? 'Sukūrimo data' : c.label })), { key: 'updated_at', label: 'Atnaujinimo data' }];
const normalized = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('lt');

export default function AvildaSortGrouping({ filters, onChange, onPickerOpenChange, busy = false }) {
  const uid = useId();
  const fieldButton = useRef(null);
  const search = useRef(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [field, setField] = useState('');
  const [direction, setDirection] = useState('asc');
  const filtered = fields.filter(c => normalized(c.label).includes(normalized(query.trim())));
  const defaultRule = filters.sort === 'last_message_at' && filters.direction === 'desc';

  useEffect(() => () => onPickerOpenChange?.(false), []);
  useEffect(() => { if (open) search.current?.focus(); }, [open]);
  function setPicker(value) { setOpen(value); onPickerOpenChange?.(value); if (!value) fieldButton.current?.focus(); }
  function choose(key) { if (busy || !Object.hasOwn(sortNames, key)) return; setField(key); setPicker(false); }
  function confirm() {
    if (busy || !Object.hasOwn(sortNames, field)) return;
    onChange(field, direction); setField(''); setDirection('asc'); setPicker(false); setQuery('');
  }

  return <div className="avp-sort-grouping">
    <fieldset className="avsg-section"><legend>Rūšiavimas</legend>
      <div className="avsg-rule-row">
        <div className="avsg-rule" aria-label="Taikoma rūšiavimo taisyklė"><span><strong>{sortNames[filters.sort]}</strong><br/>{filters.direction === 'asc' ? 'Didėjimo' : 'Mažėjimo'}</span><button type="button" disabled={busy || defaultRule} aria-label="Atkurti numatytą rūšiavimą" title="Atkurti: paskutinio pranešimo data, mažėjimo tvarka" onClick={() => { onChange('last_message_at', 'desc'); setField(''); setPicker(false); }}>×</button></div>
        <div className="avsg-field" onKeyDown={event => { if (event.key === 'Escape' && open) { event.preventDefault(); event.stopPropagation(); setPicker(false); } }}>
          <button ref={fieldButton} type="button" className="avsg-field-button" aria-label="Rūšiavimo laukas" aria-haspopup="listbox" aria-expanded={open} aria-controls={`${uid}-fields`} disabled={busy} onClick={() => { setPicker(!open); setQuery(''); }}>{field ? sortNames[field] : 'Laukas…'}<span aria-hidden="true">▾</span></button>
          {open && <div className="avsg-field-popup">
            <label htmlFor={`${uid}-search`}>Ieškoti rūšiavimo lauko</label><input ref={search} id={`${uid}-search`} type="search" value={query} onChange={event => setQuery(event.target.value)} autoComplete="off" onKeyDown={event => { if (event.key === 'Enter') event.preventDefault(); }}/>
            <div role="listbox" id={`${uid}-fields`} aria-label="Rūšiavimo laukų sąrašas">{filtered.map(c => <button type="button" role="option" aria-selected={c.key !== null && c.key === field} disabled={busy || !c.key} key={c.label} onClick={() => choose(c.key)}>{c.label}{!c.key && <small>TODO · Dar neprijungta</small>}{c.key === 'created_at' && <small>Įrašo sukūrimo data</small>}{c.key === 'updated_at' && <small>Web Assessor</small>}</button>)}{!filtered.length && <p role="status">Laukų nerasta.</p>}</div>
          </div>}
        </div>
        <select aria-label="Rūšiavimo kryptis" value={direction} disabled={busy} onChange={event => setDirection(event.target.value)}><option value="asc">Didėjimo</option><option value="desc">Mažėjimo</option></select>
        <button type="button" className="avsg-check" aria-label="Patvirtinti rūšiavimo taisyklę" title="Patvirtinti pasirinktą lauką ir kryptį" disabled={busy || !field} onClick={confirm}>✔</button>
      </div>
      <p className="avsg-note">Viena taisyklė. × atkuria numatytą rūšiavimą; varnelė pritaiko pasirinkimą šio profilio juodraščiui.</p>
    </fieldset>
    <fieldset className="avsg-section avsg-group"><legend>Grupavimas <small>TODO · Dar neprijungta</small></legend>
      <div className="avsg-rule-row"><div className="avsg-empty-rule">Grupavimo nėra</div><button type="button" disabled aria-label="Grupavimo laukas — TODO" className="avsg-field-button">Laukas…<span aria-hidden="true">▾</span></button><select disabled aria-label="Grupavimo kryptis — TODO"><option>Didėjimo</option></select><button type="button" className="avsg-check" disabled aria-label="Patvirtinti grupavimą — TODO">✔</button></div>
      <label className="avsg-totals"><input type="checkbox" disabled/>Rodyti tik grupių sumas <small>TODO</small></label>
      <div className="avsg-headers"><strong>Grupavimo antraštės:</strong><div className="avsg-header-tools"><button type="button" disabled aria-label="Pridėti grupavimo antraštę — TODO">＋</button><button type="button" disabled aria-label="Pašalinti grupavimo antraštę — TODO">×</button></div><table><thead><tr><th>Pavadinimas</th></tr></thead><tbody><tr><td>TODO · Grupavimo antraštės dar neprijungtos</td></tr></tbody></table></div>
      <p className="avsg-note">Grupavimas, kelių laukų taisyklės ir grupių sumos šiame etape nepatvirtintos. Šios parinktys nesaugomos profilyje.</p>
    </fieldset>
  </div>;
}
