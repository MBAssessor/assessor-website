import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import * as profiles from '../src/emJournalFilterProfiles.mjs';
import * as columns from '../src/emJournalColumns.mjs';
import * as reference from '../src/avildaEmReference.mjs';
import {clearFilterSelection} from '../src/avildaFilterSelection.mjs';

const require = createRequire(new URL('../package.json', import.meta.url));
const code = require('esbuild').transformSync(readFileSync(new URL('../src/AvildaProfileManager.jsx', import.meta.url), 'utf8'), { loader: 'jsx', format: 'cjs' }).code;
const Picker = () => {};
const Sort = () => {};
const Print = () => {};
const Filter = () => {};
const sortNames = { last_message_at: 'Paskutinio pranešimo data', created_at: 'Sukūrimo data', updated_at: 'Atnaujinimo data', lrn: 'LRN', mrn: 'MRN' };
const id = '11111111-1111-4111-8111-111111111111';
const plain = value => JSON.parse(JSON.stringify(value));
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };

function mount(extra = {}) {
  const hooks = [], effects = [], saves = [], applies = [], listeners = new Map();
  let cursor = 0, closes = 0, restored = 0, printed = 0, workActive = true;
  const previous = { isConnected: true, focus() { restored++; } };
  const React = {
    createElement: (type, props, ...children) => ({ type, props: { ...props, children } }),
    useState(initial) { const i = cursor++; if (!(i in hooks)) hooks[i] = typeof initial === 'function' ? initial() : initial; return [hooks[i], value => { hooks[i] = typeof value === 'function' ? value(hooks[i]) : value; }]; },
    useRef(initial) { const i = cursor++; if (!(i in hooks)) hooks[i] = { current: initial }; return hooks[i]; },
    useId() { const i = cursor++; if (!(i in hooks)) hooks[i] = 'avp-test'; return hooks[i]; },
    useEffect(fn, deps) { const i = cursor++, old = hooks[i]; if (old && deps.every((v, j) => Object.is(v, old.deps[j]))) return; old?.cleanup?.(); effects.push(() => { hooks[i] = { deps, cleanup: fn() }; }); },
  };
  const document = { activeElement: previous, addEventListener: (type, fn) => listeners.set(type, fn), removeEventListener: type => listeners.delete(type), getElementById: () => null };
  const mod = { exports: {} };
  vm.runInNewContext(code, { module: mod, exports: mod.exports, document, window: { print: () => printed++ },
    require: name => name === 'react' ? React : name === './WorkWindowContext' ? { useWorkWindowActive: () => workActive } : name === './emJournalFilterProfiles.mjs' ? profiles : name === './emJournalColumns.mjs' ? columns : name === './avildaEmReference.mjs' ? reference : name === './AvildaColumnPicker' ? Picker : name === './AvildaPrintSettings' ? Print : name === './AvildaFilterPanel' ? Filter : name === './AvildaSortGrouping' ? { __esModule: true, default: Sort, sortNames } : name === './AvildaProfileManager.css' ? {} : assert.fail(`Unexpected dependency: ${name}`),
  });
  const props = { profiles: [], actorId: 37, activeId: null, filters: profiles.defaultFilters(), settings: profiles.defaultSettings(), columns: columns.defaultColumns(),
    onClose: () => { closes++; }, onSave: async payload => { saves.push(payload); return true; }, onApply: async selected => { applies.push(selected); return true; }, ...extra };
  const nodes = (tree, type) => { const found = []; function walk(node) { if (Array.isArray(node)) return node.forEach(walk); if (!node || typeof node !== 'object') return; if (node.type === type) found.push(node); walk(node.props?.children); } walk(tree); return found; };
  const text = node => Array.isArray(node) ? node.map(text).join('') : node && typeof node === 'object' ? text(node.props?.children) : node == null ? '' : String(node);
  const button = (tree, label) => { const result = nodes(tree, 'button').find(n => text(n) === label || n.props['aria-label'] === label); assert.ok(result, label); return result; };
  const input = (tree, label) => { const result = nodes(tree, 'input').find(n => n.props['aria-label'] === label); assert.ok(result, label); return result; };
  const labelled = (tree, label, type = 'input') => { const wrapper = nodes(tree, 'label').find(n => text(n).startsWith(label)); assert.ok(wrapper, label); const result = nodes(wrapper, type)[0]; assert.ok(result, `${label}: ${type}`); return result; };
  const draw = () => { cursor = 0; const tree = mod.exports.default(props); while (effects.length) effects.shift()(); return tree; };
  const name = tree => nodes(tree, 'input').find(n => n.props.maxLength === 80);
  const submit = tree => { assert.equal(nodes(tree, 'form').length, 1); return nodes(tree, 'form')[0].props.onSubmit({ preventDefault() {} }); };
  return { props, draw, nodes, text, button, input, labelled, name, submit, saves, applies, setWorkActive: value => { workActive = value; },
    picker: tree => nodes(tree, Picker)[0], printing: tree => nodes(tree, Print)[0], sorting: tree => nodes(tree, Sort)[0], filtering: tree => nodes(tree, Filter)[0], get closes() { return closes; }, get restored() { return restored; }, get printed() { return printed; },
    key: event => listeners.get('keydown')?.({ preventDefault() {}, stopPropagation() {}, ...event }),
    unmount: () => hooks.forEach(hook => hook?.cleanup?.()),
  };
}

test('hiding a workspace preserves staged profile input and isolates Escape until reactivation', () => {
  const u = mount({ initialEditing: true }); let view = u.draw();
  u.name(view).props.onChange({ target: { value: 'Neišsaugotas profilis' } });
  u.setWorkActive(false); view = u.draw();
  u.key({ key: 'Escape' });
  assert.equal(u.closes, 0); assert.equal(u.saves.length, 0); assert.equal(u.applies.length, 0);
  assert.equal(u.name(view).props.value, 'Neišsaugotas profilis');
  u.setWorkActive(true); view = u.draw();
  assert.equal(u.name(view).props.value, 'Neišsaugotas profilis');
  u.key({ key: 'Escape' }); assert.equal(u.closes, 1);
});

test('Bendras is a real default only; copying it saves a new private profile with explicit defaults', async () => {
  const u = mount(); let view = u.draw();
  assert.match(u.text(view), /Bendras37/);
  assert.equal(u.nodes(view, 'tr').length, 17); // Two headers, one real profile and fourteen columns.
  assert.equal(u.saves.length, 0); assert.equal(u.applies.length, 0);
  u.button(view, 'Redaguoti').props.onClick(); view = u.draw();
  assert.equal(u.name(view).props.value, '');
  u.name(view).props.onChange({ target: { value: 'Mano profilis' } }); view = u.draw();
  u.button(view, 'Nustatymai').props.onClick(); view = u.draw();
  assert.equal(u.labelled(view, 'Rodyti įrašų skaičių').props.checked, true);
  assert.equal(u.labelled(view, 'Išrinkti tik unikalius').props.checked, false);
  assert.equal(u.labelled(view, 'Privatus').props.checked, true);
  assert.equal(u.labelled(view, 'Privatus').props.disabled, true);
  await u.submit(view);
  assert.equal(u.saves[0].id, null);
  assert.deepEqual(plain(u.saves[0].settings), profiles.defaultSettings());
  assert.deepEqual(plain(u.saves[0].filters), profiles.defaultFilters());
  assert.equal(u.closes, 0); assert.equal(u.applies.length, 0);
});

test('tabs preserve real filters, settings and independent column order/visibility/30px width/wrap in the save payload', async () => {
  const u = mount({ initialEditing: true }); let view = u.draw();
  u.name(view).props.onChange({ target: { value: 'Darbinis' } });
  u.filtering(view).props.onChange({ ...u.filtering(view).props.value, q: '26LT', reading: 'unread' });
  u.button(view, 'Rūšiavimas / Grupavimas').props.onClick(); view = u.draw();
  u.sorting(view).props.onChange('lrn', 'asc'); view = u.draw();
  assert.equal(u.sorting(view).props.filters.sort, 'lrn');
  u.button(view, 'Stulpeliai').props.onClick(); view = u.draw();
  u.input(view, `${columns.columnLabel('lrn')} plotis`).props.onChange({ target: { value: '30' } });
  u.button(view, 'Pridėti stulpelius').props.onClick(); view = u.draw();
  u.picker(view).props.onInclude(u.picker(view).props.columns.map(c => c.id === 'mrn' ? { ...c, visible: false } : c)); view = u.draw();
  u.input(view, `${columns.columnLabel('lrn')} laužyti eilutes`).props.onChange({ target: { checked: true } });
  u.button(view, `${columns.columnLabel('lrn')} aukštyn`).props.onClick(); view = u.draw();
  u.button(view, 'Nustatymai').props.onClick(); view = u.draw();
  u.labelled(view, 'Rodyti įrašų skaičių').props.onChange({ target: { checked: false } });
  u.labelled(view, 'Išrinkti tik unikalius').props.onChange({ target: { checked: true } });
  u.labelled(view, 'Maksimalus').props.onChange({ target: { value: '100' } });
  u.labelled(view, 'Paskutiniai įrašai').props.onChange(); view = u.draw();
  await u.submit(view);
  const saved = plain(u.saves[0]);
  assert.deepEqual(saved.settings, { show_count: false, unique_records: true, max_records: 100, record_window: 'last', private: true });
  assert.equal(saved.filters.q, '26LT'); assert.equal(saved.filters.reading, 'unread'); assert.equal(saved.filters.sort, 'lrn'); assert.equal(saved.filters.direction, 'asc');
  assert.deepEqual(saved.columns[0], { id: 'lrn', visible: true, width: 30, wrap: true });
  assert.equal(saved.columns.find(c => c.id === 'mrn').visible, false);
  assert.deepEqual(u.props.columns, columns.defaultColumns());
  assert.equal(u.applies.length, 0);
});

test('cancel discards edits without mutating parent profile, filters, settings or columns', () => {
  const entry = { id, name: 'Išsaugotas', filters: { ...profiles.defaultFilters(), q: 'ORIGINAL' }, settings: profiles.defaultSettings(), columns: columns.defaultColumns() };
  const u = mount({ profiles: [entry], activeId: id }), before = plain(u.props); let view = u.draw();
  u.button(view, 'Redaguoti').props.onClick(); view = u.draw();
  u.name(view).props.onChange({ target: { value: 'Pakeistas' } });
  u.filtering(view).props.onChange({ ...u.filtering(view).props.value, q: 'DRAFT' });
  u.button(view, 'Stulpeliai').props.onClick(); view = u.draw();
  u.input(view, `${columns.columnLabel('lrn')} plotis`).props.onChange({ target: { value: '30' } });
  u.button(view, 'Nutraukti').props.onClick(); view = u.draw();
  assert.equal(u.nodes(view, 'form').length, 0);
  assert.deepEqual(plain(u.props), before); assert.equal(u.saves.length, 0); assert.equal(u.applies.length, 0);
  u.button(view, 'Redaguoti').props.onClick(); view = u.draw();
  assert.equal(u.name(view).props.value, 'Išsaugotas'); assert.equal(u.filtering(view).props.value.q, 'ORIGINAL');
});

test('pending save is locked and false/rejected outcomes retain the draft without closing or applying', async () => {
  for (const failure of ['false', 'reject']) {
    const wait = deferred(); let writes = 0;
    const u = mount({ initialEditing: true, onSave: () => { writes++; return wait.promise; } }); let view = u.draw();
    u.name(view).props.onChange({ target: { value: 'Laukiantis' } }); view = u.draw();
    const oldSubmit = u.nodes(view, 'form')[0].props.onSubmit;
    const saving = u.submit(view); view = u.draw();
    assert.equal(u.nodes(view, 'fieldset')[0].props.disabled, true);
    assert.equal(u.button(view, 'Taikyti').props.disabled, true);
    assert.equal(u.button(view, 'Uždaryti').props.disabled, true);
    await oldSubmit({ preventDefault() {} }); assert.equal(writes, 1);
    u.key({ key: 'Escape' }); assert.equal(u.closes, 0);
    if (failure === 'false') wait.resolve(false); else wait.reject(new Error('synthetic'));
    await saving; view = u.draw();
    assert.equal(u.name(view).props.value, 'Laukiantis');
    assert.ok(u.nodes(view, 'p').some(n => n.props.role === 'alert'));
    assert.equal(u.closes, 0); assert.equal(u.applies.length, 0);
  }
});

test('apply closes only after true receipt; default ID is null and false outcome stays open', async () => {
  for (const result of [false, true]) {
    const wait = deferred(), selected = [];
    const u = mount({ onApply: value => { selected.push(value); return wait.promise; } }); let view = u.draw();
    const applying = u.button(view, 'Taikyti').props.onClick(); view = u.draw();
    assert.deepEqual(selected, [null]); assert.equal(u.closes, 0); assert.equal(u.button(view, 'Taikyti').props.disabled, true);
    wait.resolve(result); await applying; view = u.draw();
    assert.equal(u.closes, result ? 1 : 0);
    if (!result) assert.ok(u.nodes(view, 'p').some(n => n.props.role === 'alert'));
  }
});

test('invalid width, maximum and duplicate name are rejected before persistence', async () => {
  const u = mount({ initialEditing: true }); let view = u.draw();
  u.name(view).props.onChange({ target: { value: 'Bendras' } }); view = u.draw(); await u.submit(view);
  assert.equal(u.saves.length, 0);
  u.name(view).props.onChange({ target: { value: 'Tikras' } }); u.button(view, 'Stulpeliai').props.onClick(); view = u.draw();
  u.input(view, `${columns.columnLabel('lrn')} plotis`).props.onChange({ target: { value: '29' } }); view = u.draw(); await u.submit(view);
  assert.equal(u.saves.length, 0);
  u.input(view, `${columns.columnLabel('lrn')} plotis`).props.onChange({ target: { value: '30' } }); u.button(view, 'Nustatymai').props.onClick(); view = u.draw();
  u.labelled(view, 'Maksimalus').props.onChange({ target: { value: '0' } }); view = u.draw(); await u.submit(view);
  assert.equal(u.saves.length, 0); assert.equal(u.closes, 0);
});

test('unmount ignores a late apply receipt and restores prior focus; print is explicit', async () => {
  const wait = deferred(), u = mount({ onApply: () => wait.promise }); let view = u.draw();
  const applying = u.button(view, 'Taikyti').props.onClick();
  u.unmount(); wait.resolve(true); await applying;
  assert.equal(u.closes, 0); assert.equal(u.restored, 1);

});

test('separate picker receives the existing draft and Escape does not close its parent', () => {
  assert.equal(reference.avildaEmReference.length, 21);
  assert.equal(reference.avildaEmReference.filter(c => !c.id).length, 8);
  const u = mount({ initialEditing: true }); let view = u.draw();
  u.button(view, 'Stulpeliai').props.onClick(); view = u.draw();
  u.button(view, 'Pridėti stulpelius').props.onClick(); view = u.draw();
  assert.deepEqual(plain(u.picker(view).props.columns), u.props.columns);
  assert.equal(u.nodes(view, 'section')[0].props.inert, true);
  u.key({ key: 'Escape' }); assert.equal(u.closes, 0);
  u.picker(view).props.onClose(); view = u.draw();
  assert.equal(u.picker(view), undefined); assert.equal(u.saves.length, 0);
  u.key({ key: 'Escape' }); assert.equal(u.closes, 1);
});

test('remove and re-add preserve hidden column width, wrap and stable ID; cancel makes no write', () => {
  const cols = columns.defaultColumns().map(c => c.id === 'mrn' ? { ...c, width: 333, wrap: true } : c);
  const u = mount({ initialEditing: true, columns: cols }); let view = u.draw();
  u.button(view, 'Stulpeliai').props.onClick(); view = u.draw();
  u.button(view, 'Pasirinkti stulpelį MRN').props.onClick(); view = u.draw();
  assert.equal(u.button(view, 'Pašalinti pasirinktą stulpelį').props.disabled, false);
  u.button(view, 'Pašalinti pasirinktą stulpelį').props.onClick(); view = u.draw();
  assert.equal(u.nodes(view, 'input').some(n => n.props['aria-label'] === 'MRN plotis'), false);
  u.button(view, 'Pridėti stulpelius').props.onClick(); view = u.draw();
  assert.equal(u.picker(view).props.columns.find(c => c.id === 'mrn').visible, false);
  u.picker(view).props.onInclude(u.picker(view).props.columns.map(c => c.id === 'mrn' ? { ...c, visible: true } : c)); view = u.draw();
  assert.equal(u.input(view, 'MRN plotis').props.value, 333);
  assert.equal(u.input(view, 'MRN laužyti eilutes').props.checked, true);
  u.button(view, 'Nutraukti').props.onClick();
  assert.deepEqual(u.props.columns, cols); assert.equal(u.saves.length, 0);
});

test('last visible column cannot be removed; movement skips hidden columns and preserves full settings', () => {
  const cols = columns.defaultColumns().map(c => ({ ...c, visible: c.id === 'lrn' }));
  const u = mount({ initialEditing: true, columns: cols }); let view = u.draw();
  u.button(view, 'Stulpeliai').props.onClick(); view = u.draw();
  u.button(view, 'Pasirinkti stulpelį Numeris (LRN)').props.onClick(); view = u.draw();
  assert.equal(u.button(view, 'Pašalinti pasirinktą stulpelį').props.disabled, true);
  u.button(view, 'Pridėti stulpelius').props.onClick(); view = u.draw();
  assert.equal(u.picker(view).props.columns.filter(c => c.visible).length, 1);
  u.picker(view).props.onClose(); view = u.draw();
  const source = columns.defaultColumns().map(c => c.id === 'lrn' ? { ...c, visible: false, width: 333 } : c);
  const moved = reference.moveVisibleColumn(source, 'mrn', -1);
  assert.deepEqual(moved.filter(c => c.visible).slice(0, 2).map(c => c.id), ['mrn', 'open']);
  assert.deepEqual(moved.find(c => c.id === 'lrn'), source.find(c => c.id === 'lrn'));
  assert.deepEqual(columns.validateColumns(moved), moved);
  assert.equal(source[0].id, 'open');
});


test('settings preserve nondefault personal values; cancel writes nothing and restores saved values', () => {
  const savedSettings = { show_count: false, unique_records: true, max_records: 2, record_window: 'last', private: true };
  const entry = { id, name: 'Saugotas', filters: profiles.defaultFilters(), settings: savedSettings, columns: columns.defaultColumns() };
  const before = plain(entry), u = mount({ profiles: [entry], activeId: id, settings: savedSettings, initialEditing: true }); let view = u.draw();
  u.button(view, 'Nustatymai').props.onClick(); view = u.draw();
  assert.equal(u.labelled(view, 'Rodyti įrašų skaičių').props.checked, false);
  assert.equal(u.labelled(view, 'Išrinkti tik unikalius').props.checked, true);
  assert.equal(u.labelled(view, 'Maksimalus').props.value, 2);
  assert.equal(u.labelled(view, 'Paskutiniai įrašai').props.checked, true);
  assert.match(u.text(view), /TODO · Avildos optimalaus limito/);
  u.labelled(view, 'Maksimalus').props.onChange({ target: { value: '100' } });
  u.labelled(view, 'Pirmieji įrašai').props.onChange(); view = u.draw();
  u.button(view, 'Nutraukti').props.onClick(); view = u.draw();
  assert.deepEqual(entry, before); assert.equal(u.saves.length, 0); assert.equal(u.applies.length, 0);
  u.button(view, 'Redaguoti').props.onClick(); view = u.draw();
  u.button(view, 'Nustatymai').props.onClick(); view = u.draw();
  assert.equal(u.labelled(view, 'Maksimalus').props.value, 2);
  assert.equal(u.labelled(view, 'Paskutiniai įrašai').props.checked, true);
});

test('settings changes save only existing settings contract with filters and custom columns intact', async () => {
  const cols = columns.defaultColumns().map(c => c.id === 'mrn' ? { ...c, visible: false, width: 333, wrap: true } : c);
  const entry = { id, name: 'Saugotas', filters: { ...profiles.defaultFilters(), sort: 'mrn', direction: 'asc' }, settings: profiles.defaultSettings(), columns: cols };
  const before = plain(entry), u = mount({ profiles: [entry], activeId: id, filters: entry.filters, settings: entry.settings, columns: cols, initialEditing: true }); let view = u.draw();
  u.button(view, 'Nustatymai').props.onClick(); view = u.draw();
  u.labelled(view, 'Rodyti įrašų skaičių').props.onChange({ target: { checked: false } });
  u.labelled(view, 'Išrinkti tik unikalius').props.onChange({ target: { checked: true } });
  u.labelled(view, 'Maksimalus').props.onChange({ target: { value: '100' } });
  u.labelled(view, 'Paskutiniai įrašai').props.onChange(); view = u.draw();
  assert.equal(u.saves.length, 0); assert.equal(u.labelled(view, 'Privatus').props.disabled, true);
  await u.submit(view);
  assert.equal(u.saves.length, 1);
  assert.deepEqual(plain(u.saves[0].settings), { show_count: false, unique_records: true, max_records: 100, record_window: 'last', private: true });
  assert.deepEqual(plain(u.saves[0].filters), before.filters); assert.deepEqual(plain(u.saves[0].columns), before.columns); assert.deepEqual(entry, before);
  profiles.validateSettings(plain(u.saves[0].settings));
});

test('print changes are staged, optional settings save with old profile fields preserved, invalid print is rejected',async()=>{
 const entry={id,name:'Print',filters:profiles.defaultFilters(),settings:profiles.defaultSettings(),columns:columns.defaultColumns()};const before=plain(entry);
 const u=mount({profiles:[entry],activeId:id,initialEditing:true});let view=u.draw();u.button(view,'Spausdinimas').props.onClick();view=u.draw();
 const {defaultPrintSettings}=await import('../src/emJournalPrint.mjs');
 u.printing(view).props.onChange({...defaultPrintSettings(),paper:'A3'});view=u.draw();assert.equal(u.saves.length,0);
 await u.submit(view);assert.equal(u.saves[0].settings.print_settings.paper,'A3');assert.deepEqual(entry,before);
 assert.deepEqual(plain(u.saves[0].columns),before.columns);assert.deepEqual(plain(u.saves[0].filters),before.filters);
 const invalid=mount({initialEditing:true});view=invalid.draw();invalid.name(view).props.onChange({target:{value:'Invalid'}});invalid.button(view,'Spausdinimas').props.onClick();view=invalid.draw();invalid.printing(view).props.onChange({...defaultPrintSettings(),margin_top:-1});view=invalid.draw();await invalid.submit(view);assert.equal(invalid.saves.length,0);
});

test('sort field popup Escape is delegated and cancel preserves a stored nondefault rule', () => {
  const entry = { id, name: 'Saugotas', filters: { ...profiles.defaultFilters(), sort: 'mrn', direction: 'asc' }, settings: profiles.defaultSettings(), columns: columns.defaultColumns() };
  const before = plain(entry), u = mount({ profiles: [entry], activeId: id, filters: entry.filters, initialEditing: true }); let view = u.draw();
  u.button(view, 'Rūšiavimas / Grupavimas').props.onClick(); view = u.draw();
  assert.equal(u.sorting(view).props.filters.sort, 'mrn');
  u.sorting(view).props.onPickerOpenChange(true); u.key({ key: 'Escape' }); assert.equal(u.closes, 0);
  u.sorting(view).props.onPickerOpenChange(false);
  u.sorting(view).props.onChange('lrn', 'desc'); view = u.draw();
  u.button(view, 'Nutraukti').props.onClick(); view = u.draw();
  assert.deepEqual(entry, before); assert.equal(u.saves.length, 0); assert.equal(u.applies.length, 0);
});

test('clear selection stages only filters, retains profile identity/custom widths/settings, and cancel restores saved selection', async () => {
  const cols=columns.defaultColumns().map(c=>c.id==='mrn'?{...c,width:333,wrap:true,visible:false}:c);
  const settings={...profiles.defaultSettings(),max_records:17,record_window:'last'};
  const filter={...profiles.defaultFilters(),q:'SAVED',status:'draft',reading:'unread',date_from:'2026-10-01',date_to:'2026-10-24',sort:'mrn',direction:'asc'};
  const entry={id,name:'Asmeninis',filters:filter,settings,columns:cols},before=plain(entry);
  const u=mount({profiles:[entry],activeId:id,filters:filter,settings,columns:cols,initialEditing:true});let view=u.draw();
  u.filtering(view).props.onChange(clearFilterSelection(u.filtering(view).props.value));view=u.draw();
  assert.deepEqual(plain(u.filtering(view).props.value),{...profiles.defaultFilters(),sort:'mrn',direction:'asc'});assert.equal(u.saves.length,0);assert.equal(u.applies.length,0);
  u.button(view,'Stulpeliai').props.onClick();view=u.draw();assert.equal(u.input(view,'Numeris (LRN) plotis').props.value,150);
  u.button(view,'Nutraukti').props.onClick();view=u.draw();u.button(view,'Redaguoti').props.onClick();view=u.draw();assert.deepEqual(plain(u.filtering(view).props.value),filter);
  assert.deepEqual(entry,before);assert.equal(u.saves.length,0);
  u.filtering(view).props.onChange(clearFilterSelection(u.filtering(view).props.value));view=u.draw();await u.submit(view);
  assert.equal(u.saves.length,1);assert.equal(u.saves[0].id,id);assert.equal(u.saves[0].name,entry.name);
  assert.deepEqual(plain(u.saves[0].columns),cols);assert.deepEqual(plain(u.saves[0].settings),settings);assert.deepEqual(plain(u.saves[0].filters),{...profiles.defaultFilters(),sort:'mrn',direction:'asc'});assert.deepEqual(entry,before);
});
