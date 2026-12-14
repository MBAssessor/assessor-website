import React, { useEffect, useId, useRef, useState } from 'react';
import { useWorkWindowActive } from './WorkWindowContext';
import { defaultFilters, validateFilters, validateSettings } from './emJournalFilterProfiles.mjs';
import { columnLabel, defaultColumns } from './emJournalColumns.mjs';
import { moveVisibleColumn } from './avildaEmReference.mjs';
import AvildaColumnPicker from './AvildaColumnPicker';
import AvildaFilterPanel from './AvildaFilterPanel';
import AvildaPrintSettings from './AvildaPrintSettings';
import AvildaSortGrouping, { sortNames } from './AvildaSortGrouping';
import './AvildaProfileManager.css';

const defaultSettings = () => ({ show_count: true, unique_records: false, max_records: 50, record_window: 'first', private: true });
const tabs = ['Filtravimas', 'Stulpeliai', 'Rūšiavimas / Grupavimas', 'Nustatymai', 'Spausdinimas'];
const statuses = { '': 'Visos', draft: 'Juodraštis', validated: 'Patikrinta', frozen: 'Užfiksuota', submitted: 'Pateikta', accepted: 'Priimta', rejected: 'Atmesta', closed: 'Uždaryta' };
const cloneColumns = value => (value || defaultColumns()).map(c => ({ ...c }));

export default function AvildaProfileManager({ profiles = [], activeId = null, actorId, filters, settings, columns, busy = false, initialEditing = false, onCollectPrint, printScope, onClose, onApply, onSave }) {
  const uid = useId();
  const active = useWorkWindowActive(), activeRef = useRef(active);
  activeRef.current = active;
  const dialog = useRef(null);
  const opener = useRef(null), focusedElement = useRef(null);
  const nameInput = useRef(null);
  const mounted = useRef(false);
  const inFlight = useRef(false);
  const closeRef = useRef(onClose);
  const blockedRef = useRef(busy);
  const pickerOpenRef = useRef(false);
  const sortPickerOpenRef = useRef(false);
  const [selectedId, setSelectedId] = useState(activeId);
  const [draft, setDraft] = useState(() => {
    if (!initialEditing) return null;
    const source = profiles.find(p => p.id === activeId);
    return { id: source?.id ?? null, name: source?.name || '', filters: { ...(filters || source?.filters || defaultFilters()) },
      settings: { ...defaultSettings(), ...(settings || source?.settings), private: true }, columns: cloneColumns(columns || source?.columns) };
  });
  const [tab, setTab] = useState(0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [columnPicker, setColumnPicker] = useState(false);
  const [selectedColumn, setSelectedColumn] = useState(null);
  const [listCollapsed, setListCollapsed] = useState(false);
  const blocked = busy || pending;
  const editing = draft !== null;
  closeRef.current = onClose;
  blockedRef.current = blocked;
  pickerOpenRef.current = columnPicker;
  const common = { id: null, name: 'Bendras', filters: defaultFilters(), settings: defaultSettings(), columns: defaultColumns() };
  const entries = [common, ...profiles];
  const selected = entries.find(p => p.id === selectedId) || common;
  const shownColumns = cloneColumns(selected.columns || columns);

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    if (!active) return;
    if (!opener.current) opener.current = document.activeElement;
    if (focusedElement.current?.isConnected) focusedElement.current.focus();
    else dialog.current?.focus();
    const handleKey = event => {
      if (!activeRef.current || pickerOpenRef.current || (event.key === 'Escape' && sortPickerOpenRef.current)) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        if (!blockedRef.current) closeRef.current();
      }
      if (event.key !== 'Tab' || !dialog.current) return;
      const focusable = [...dialog.current.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex="0"]')]
        .filter(el => el.getClientRects().length > 0);
      if (!focusable.length) { event.preventDefault(); dialog.current.focus(); return; }
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog.current)) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', handleKey, true);
    return () => {
      document.removeEventListener('keydown', handleKey, true);
      if (dialog.current?.contains(document.activeElement)) focusedElement.current = document.activeElement;
      if (activeRef.current && opener.current?.isConnected) opener.current.focus();
    };
  }, [active]);

  useEffect(() => { if (active && editing && !pickerOpenRef.current) nameInput.current?.focus(); }, [editing, active]);
  useEffect(() => { if (!editing) setSelectedId(activeId); }, [activeId, editing]);

  function edit(mode) {
    const source = mode === 'current' ? { filters: filters || defaultFilters(), settings: settings || defaultSettings(), columns: columns || defaultColumns() }
      : mode === 'new' ? common : selected;
    setDraft({ id: mode === 'edit' ? source.id : null, name: mode === 'edit' && source.id !== null ? source.name : '',
      filters: { ...source.filters }, settings: { ...defaultSettings(), ...source.settings, private: true }, columns: cloneColumns(source.columns || columns) });
    setTab(0); setError(''); setColumnPicker(false); setSelectedColumn(null);
  }
  const setSetting = (key, value) => setDraft(d => ({ ...d, settings: { ...d.settings, [key]: value } }));
  const setColumn = (id, key, value) => setDraft(d => ({ ...d, columns: d.columns.map(c => c.id === id ? { ...c, [key]: value } : c) }));

  async function save(event) {
    event.preventDefault();
    if (blocked || inFlight.current) return;
    let payload;
    try {
      const name = draft.name.trim();
      if (!name || name.length > 80 || [...name].some(c => c.charCodeAt(0) < 32)) throw new Error('Įrašykite pavadinimą (1–80 ženklų).');
      if (profiles.some(p => p.id !== draft.id && p.name.toLowerCase() === name.toLowerCase()) || name.toLowerCase() === 'bendras') throw new Error('Šis pavadinimas jau naudojamas. Pasirinkite kitą.');
      const checkedFilters = validateFilters(draft.filters);
      if (!Number.isInteger(draft.settings.max_records) || draft.settings.max_records < 1 || draft.settings.max_records > 100) throw new Error('Maksimalus įrašų skaičius turi būti nuo 1 iki 100.');
      if (!draft.columns.some(c => c.visible)) throw new Error('Pasirinkite bent vieną matomą stulpelį.');
      if (draft.columns.some(c => !Number.isInteger(c.width) || c.width < 30 || c.width > 640)) throw new Error('Stulpelio plotis turi būti nuo 30 iki 640 px.');
      payload = { ...draft, name, filters: checkedFilters, settings: validateSettings({ ...draft.settings, private: true }), columns: cloneColumns(draft.columns) };
    } catch (e) { setError(e.message); return; }
    inFlight.current = true; setPending(true); setError('');
    try {
      const saved = await onSave(payload);
      if (mounted.current) {
        if (saved === true) { setDraft(null); if (payload.id !== null) setSelectedId(payload.id); }
        else setError('Profilis neišsaugotas. Patikrinkite pranešimą žurnale; pakeitimai palikti šiame lange.');
      }
    } catch { if (mounted.current) setError('Nepavyko išsaugoti profilio. Pakeitimai palikti šiame lange.'); }
    finally { inFlight.current = false; if (mounted.current) setPending(false); }
  }
  async function apply() {
    if (blocked || draft || inFlight.current) return;
    inFlight.current = true; setPending(true); setError('');
    try { const applied = await onApply(selected.id); if (mounted.current) { if (applied === true) onClose(); else setError('Profilis nepritaikytas. Patikrinkite žurnalo pranešimą.'); } }
    catch { if (mounted.current) setError('Nepavyko pritaikyti profilio.'); }
    finally { inFlight.current = false; if (mounted.current) setPending(false); }
  }
  function tabKey(event, index) {
    let next;
    if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
    if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = tabs.length - 1;
    if (next !== undefined) { event.preventDefault(); setTab(next); document.getElementById(`${uid}-tab-${next}`)?.focus(); }
  }

  return <div className="avp-backdrop"><section className="avp-dialog" ref={dialog} tabIndex={-1} role="dialog" aria-modal={!columnPicker} aria-hidden={columnPicker || undefined} inert={columnPicker || undefined} aria-labelledby={`${uid}-title`} aria-busy={blocked}>
    <header className="avp-titlebar"><span id={`${uid}-title`}>Pridėti stulpelius</span><button type="button" aria-label="Uždaryti profilių langą" disabled={blocked} onClick={onClose}>×</button></header>
    <div className={`avp-body${draft ? ' avp-editing' : ''}${listCollapsed ? ' avp-list-collapsed' : ''}`}>
      <aside className="avp-list">
        <div className="avp-toolbar" role="toolbar" aria-label="Profilių veiksmai">
          <div><button type="button" disabled={blocked || !!draft} onClick={() => edit('new')}>Naujas</button><button type="button" disabled={blocked || !!draft} onClick={() => edit('current')}>Pagal einamąjį</button><button type="button" disabled={blocked || !!draft} onClick={() => edit('edit')}>Redaguoti</button><span title="Profilių šalinimas šiame etape neprieinamas"><button type="button" disabled>Pašalinti</button></span></div><small>Veiksmai</small>
        </div>
        <div className="avp-table-scroll"><table className="avp-table avp-profiles"><thead><tr>{['Pavadinimas', 'Vartotojas', 'Aplankas', 'Optimizacija', 'Sisteminis', 'Išsaugoti automatiškai'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead><tbody>
          {entries.map(p => <tr key={p.id || 'common'} className={p.id === selected.id ? 'avp-selected' : ''}>
            <td><button type="button" aria-pressed={p.id === selected.id} disabled={blocked || !!draft} onClick={() => { setSelectedId(p.id); setError(''); }}>{p.name}</button></td>
            <td>{actorId ?? '—'}</td><td></td><td>—</td><td className="avp-center">{p.id === null ? 'Taip' : 'Ne'}</td><td className="avp-center">Ne</td>
          </tr>)}
        </tbody></table></div>
      </aside>
      <button type="button" className="avp-collapse" aria-label={listCollapsed ? 'Išskleisti profilių sąrašą' : 'Suskleisti profilių sąrašą'} aria-expanded={!listCollapsed} onClick={() => setListCollapsed(v => !v)}>{listCollapsed ? '▶' : '◀'}</button>
      {draft ? <form className="avp-editor" onSubmit={save}>
        <fieldset disabled={blocked} className="avp-editor-fields">
          <div className="avp-name"><label htmlFor={`${uid}-name`}>Pavadinimas:</label><input ref={nameInput} id={`${uid}-name`} maxLength={80} value={draft.name} onChange={e => setDraft(d => ({ ...d, name: e.target.value }))} required /><label title="Greito pasirinkimo veikimas turimoje medžiagoje nepatvirtintas"><input type="checkbox" disabled />Greitas pasirinkimas</label></div>
          {draft.id === null && selected.id === null && <p className="avp-note">„Bendras“ nekeičiamas. Išsaugokite kopiją nauju pavadinimu.</p>}
          <div className="avp-tabs" role="tablist" aria-label="Profilio nustatymai">{tabs.map((label, index) => <button type="button" role="tab" id={`${uid}-tab-${index}`} aria-controls={`${uid}-panel-${index}`} aria-selected={tab === index} tabIndex={tab === index ? 0 : -1} key={label} onClick={() => setTab(index)} onKeyDown={e => tabKey(e, index)}>{label}</button>)}</div>
          <div className="avp-panel" role="tabpanel" id={`${uid}-panel-${tab}`} aria-labelledby={`${uid}-tab-${tab}`}>
            {tab === 0 && <AvildaFilterPanel value={draft.filters} busy={blocked} onChange={filters => setDraft(d => ({ ...d, filters }))}/>}
            {tab === 1 && <>
              <div className="avp-column-toolbar" role="toolbar" aria-label="Stulpelių veiksmai">
                <button type="button" aria-label="Pridėti stulpelius" aria-expanded={columnPicker} onClick={() => setColumnPicker(v => !v)}>＋</button>
                <button type="button" aria-label="Pašalinti pasirinktą stulpelį" disabled={!draft.columns.some(c => c.id === selectedColumn && c.visible) || draft.columns.filter(c => c.visible).length < 2} onClick={() => { setColumn(selectedColumn, 'visible', false); setSelectedColumn(null); }}>×</button>
              </div>
              <div className="avp-column-scroll"><table className="avp-table avp-columns"><thead><tr>{['Tvarka', 'Pavadinimas', 'Plotis', 'Laužyti eilutes'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{draft.columns.filter(c => c.visible).map((c, index, visible) => <tr key={c.id} className={selectedColumn === c.id ? 'avp-column-selected' : ''}>
                <td className="avp-reorder"><button type="button" aria-label={`${columnLabel(c.id)} aukštyn`} disabled={index === 0} onClick={() => setDraft(d => ({ ...d, columns: moveVisibleColumn(d.columns, c.id, -1) }))}>↑</button><button type="button" aria-label={`${columnLabel(c.id)} žemyn`} disabled={index === visible.length - 1} onClick={() => setDraft(d => ({ ...d, columns: moveVisibleColumn(d.columns, c.id, 1) }))}>↓</button></td>
                <th scope="row"><button type="button" aria-label={`Pasirinkti stulpelį ${columnLabel(c.id)}`} aria-pressed={selectedColumn === c.id} onClick={() => setSelectedColumn(c.id)}>{columnLabel(c.id)}</button></th>
                <td><input type="number" aria-label={`${columnLabel(c.id)} plotis`} min={30} max={640} step={1} required value={c.width} onChange={e => setColumn(c.id, 'width', e.target.value === '' ? '' : Number(e.target.value))} /></td><td className="avp-center"><input type="checkbox" aria-label={`${columnLabel(c.id)} laužyti eilutes`} checked={c.wrap} onChange={e => setColumn(c.id, 'wrap', e.target.checked)} /></td>
              </tr>)}</tbody></table></div>
            </>}
            {tab === 2 && <AvildaSortGrouping filters={draft.filters} busy={blocked} onPickerOpenChange={value => { sortPickerOpenRef.current = value; }} onChange={(sort, direction) => setDraft(d => ({ ...d, filters: { ...d.filters, sort, direction } }))}/>}
            {tab === 3 && <fieldset className="avp-settings avp-settings-reference" aria-describedby={`${uid}-settings-scope`}><legend>Nustatymai</legend>
              <label><input type="checkbox" checked={draft.settings.show_count} onChange={e => setSetting('show_count', e.target.checked)} />Rodyti įrašų skaičių</label>
              <label title="Web Assessor unikalumas pagal įrašo ID; Avildos atrankos algoritmas nepatvirtintas"><input type="checkbox" checked={draft.settings.unique_records} onChange={e => setSetting('unique_records', e.target.checked)} />Išrinkti tik unikalius įrašus</label>
              <div className="avp-record-window"><label>Maksimalus įrašų skaičius:<input type="number" min={1} max={100} step={1} required aria-describedby={`${uid}-settings-scope`} value={draft.settings.max_records} onChange={e => setSetting('max_records', e.target.value === '' ? '' : Number(e.target.value))} /></label><div className="avp-window-choices" role="radiogroup" aria-label="Įrašų langas"><label><input type="radio" name={`${uid}-window`} checked={draft.settings.record_window === 'first'} onChange={() => setSetting('record_window', 'first')} />Pirmieji įrašai</label><label><input type="radio" name={`${uid}-window`} checked={draft.settings.record_window === 'last'} onChange={() => setSetting('record_window', 'last')} />Paskutiniai įrašai</label></div></div>
              <p className="avp-settings-todo"><span aria-hidden="true">⚠</span><span>TODO · Avildos optimalaus limito ir našumo perspėjimo taisyklė nepatvirtinta.</span></p>
              <label title="Profiliai visada priklauso tik prisijungusiam darbuotojui"><input type="checkbox" checked disabled />Privatus</label>
              <p className="avp-settings-scope" id={`${uid}-settings-scope`}>Web Assessor: 1–100 įrašų puslapyje; unikalumas pagal įrašo ID. Atitiktis Avildos bendram limitui ir unikalumo taisyklei — TODO. Profilis privatus, išsaugomas tik paspaudus „Išsaugoti“.</p>
            </fieldset>}
            {tab === 4 && <AvildaPrintSettings value={draft.settings.print_settings} busy={blocked} onCollect={onCollectPrint} printScope={printScope} onChange={value => setSetting('print_settings', value)}/>}
          </div>
        </fieldset>
        <div className="avp-editor-actions"><button type="submit" disabled={blocked}>{pending ? 'Vykdoma…' : 'Išsaugoti'}</button><button type="button" disabled={blocked} onClick={() => { setDraft(null); setError(''); }}>Nutraukti</button></div>
      </form> : <section className="avp-preview" aria-label="Pasirinkto profilio peržiūra"><p>Pavadinimas: <strong>{selected.name}</strong></p><div className="avp-column-scroll"><table className="avp-table"><thead><tr><th scope="col">Pavadinimas</th><th scope="col">Plotis</th><th scope="col">Matomas</th><th scope="col">Laužyti eilutes</th></tr></thead><tbody>{shownColumns.map(c => <tr key={c.id}><th scope="row">{columnLabel(c.id)}</th><td>{c.width}</td><td>{c.visible ? 'Taip' : 'Ne'}</td><td>{c.wrap ? 'Taip' : 'Ne'}</td></tr>)}</tbody></table></div><p>Filtras: <strong>{[selected.filters.q, selected.filters.status && statuses[selected.filters.status], selected.filters.date_from && `Nuo ${selected.filters.date_from}`, selected.filters.date_to && `Iki ${selected.filters.date_to}`, selected.filters.reading === 'read' ? 'Skaityti' : selected.filters.reading === 'unread' ? 'Neskaityti' : ''].filter(Boolean).join('; ') || 'Nėra'}</strong></p><p>Rūšiavimas: <strong>{selected.filters.direction === 'asc' ? 'Didėjimo' : 'Mažėjimo'} tvarka pagal: {sortNames[selected.filters.sort]}</strong></p></section>}
    </div>
    {error && <p className="avp-error" role="alert">{error}</p>}
    <footer className="avp-footer"><button type="button" disabled={blocked || !!draft} onClick={apply}>Taikyti</button><button type="button" disabled={blocked} onClick={onClose}>Uždaryti</button></footer>
  </section>{columnPicker && draft && <AvildaColumnPicker columns={draft.columns} busy={blocked} onInclude={columns => { setDraft(d => ({ ...d, columns })); setColumnPicker(false); }} onClose={() => setColumnPicker(false)}/>}</div>;
}
