import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import * as reference from '../src/avildaEmReference.mjs';
import { defaultColumns } from '../src/emJournalColumns.mjs';
const require = createRequire(new URL('../package.json', import.meta.url));
const code = require('esbuild').transformSync(readFileSync(new URL('../src/AvildaColumnPicker.jsx', import.meta.url), 'utf8'), { loader: 'jsx', format: 'cjs' }).code;
const plain = x => JSON.parse(JSON.stringify(x));
function mount(columns = defaultColumns()) {
  let cursor = 0, closed = 0, restored = 0, searched = 0;
  const hooks = [], effects = [], included = [];
  const modal = { open: false, contains() { return false; }, showModal() { this.open = true; }, close() { this.open = false; } };
  const React = {
    createElement(type, props, ...children) { if (props?.ref) props.ref.current = type === 'dialog' ? modal : { focus() { searched++; } }; return { type, props: { ...props, children } }; },
    useState(initial) { const i = cursor++; if (!(i in hooks)) hooks[i] = typeof initial === 'function' ? initial() : initial; return [hooks[i], v => { hooks[i] = typeof v === 'function' ? v(hooks[i]) : v; }]; },
    useRef(initial) { const i = cursor++; if (!(i in hooks)) hooks[i] = { current: initial }; return hooks[i]; },
    useId() { cursor++; return 'picker-test'; },
    useEffect(fn, deps) { const i = cursor++; if (hooks[i]) return; effects.push(() => { hooks[i] = { cleanup: fn(), deps }; }); },
  };
  const mod = { exports: {} };
  vm.runInNewContext(code, { module: mod, exports: mod.exports, document: { activeElement: { isConnected: true, focus() { restored++; } } },
    require: n => n === 'react' ? React : n === './WorkWindowContext' ? { useWorkWindowActive: () => true } : n === './avildaEmReference.mjs' ? reference : n.endsWith('.css') ? {} : assert.fail(n) });
  const props = { columns, onInclude: value => included.push(value), onClose: () => { closed++; } };
  const draw = () => { cursor = 0; const tree = mod.exports.default(props); while (effects.length) effects.shift()(); return tree; };
  const nodes = (tree, type) => { const result = []; const walk = n => { if (Array.isArray(n)) return n.forEach(walk); if (!n || typeof n !== 'object') return; if (n.type === type) result.push(n); walk(n.props?.children); }; walk(tree); return result; };
  const text = n => Array.isArray(n) ? n.map(text).join('') : n && typeof n === 'object' ? text(n.props?.children) : n == null ? '' : String(n);
  const input = (t, label) => { const n = nodes(t, 'input').find(n => n.props['aria-label'] === label); assert.ok(n, label); return n; };
  const button = (t, label) => nodes(t, 'button').find(n => text(n) === label);
  const submit = t => nodes(t, 'form')[0].props.onSubmit({ preventDefault() {} });
  return { props, draw, nodes, text, input, button, submit, included, modal,
    get closed() { return closed; }, get searched() { return searched; }, get restored() { return restored; },
    unmount: () => hooks.forEach(h => h?.cleanup?.()) };
}
test('native modal contains original ordered 21 fields, 8 disabled TODOs and separate delivery field', () => {
  const u = mount(), t = u.draw();
  assert.equal(u.modal.open, true); assert.equal(u.searched, 1);
  assert.deepEqual(reference.avildaEmChooser.slice(0, 4).map(c => c.label), ['Sistema', 'Numeris (LRN)', 'MRN', 'Tipas']);
  assert.equal(u.nodes(t, 'input').filter(n => n.props.type === 'checkbox').length, 22);
  assert.equal(reference.avildaEmChooser.filter(c => !c.id).length, 8);
  for (const c of reference.avildaEmChooser.filter(c => !c.id)) { assert.equal(u.input(t, `${c.label} matomas`).props.disabled, true); assert.equal(u.input(t, `${c.label} matomas`).props.checked, false); }
  assert.match(u.text(t), /TODO · Dar neprijungta/);
  assert.equal(u.input(t, 'Pristatymas matomas').props.checked, true);
});
test('search ignores Lithuanian accents and preserves selections outside current results', () => {
  const u = mount(); let t = u.draw();
  u.input(t, 'MRN matomas').props.onChange({ target: { checked: false } }); t = u.draw();
  u.nodes(t, 'input').find(n => n.props.type === 'search').props.onChange({ target: { value: 'vezejas' } }); t = u.draw();
  assert.equal(u.nodes(t, 'input').filter(n => n.props.type === 'checkbox').length, 1); assert.ok(u.input(t, 'Vežėjas matomas'));
  u.submit(t); const result = u.included[0];
  assert.equal(result.find(c => c.id === 'mrn').visible, false); assert.equal(result.find(c => c.id === 'lrn').visible, true);
});
test('selection is staged; cancel and native Escape preserve input columns without including', () => {
  const columns = defaultColumns(), before = plain(columns), u = mount(columns); let t = u.draw();
  u.input(t, 'MRN matomas').props.onChange({ target: { checked: false } }); t = u.draw();
  assert.deepEqual(columns, before); assert.equal(u.included.length, 0);
  u.button(t, 'Nutraukti').props.onClick(); assert.equal(u.closed, 1);
  u.nodes(t, 'dialog')[0].props.onCancel({ preventDefault() {} }); assert.equal(u.closed, 2); assert.equal(u.included.length, 0);
  u.unmount(); assert.equal(u.modal.open, false); assert.equal(u.restored, 1);
});
test('include preserves stable ID order, widths, wrap and hidden settings; zero selection cannot apply', () => {
  const columns = defaultColumns().map(c => ({ ...c, visible: c.id === 'lrn', width: c.id === 'mrn' ? 333 : c.width, wrap: c.id === 'mrn' }));
  const u = mount(columns); let t = u.draw();
  u.input(t, 'Numeris (LRN) matomas').props.onChange({ target: { checked: false } }); t = u.draw();
  assert.equal(u.button(t, 'Įtraukti').props.disabled, true); u.submit(t); assert.equal(u.included.length, 0);
  u.input(t, 'MRN matomas').props.onChange({ target: { checked: true } }); t = u.draw(); u.submit(t);
  const result = plain(u.included[0]);
  assert.deepEqual(result.map(c => c.id), columns.map(c => c.id));
  assert.deepEqual(result.find(c => c.id === 'mrn'), { ...columns.find(c => c.id === 'mrn'), visible: true });
  assert.equal(columns.find(c => c.id === 'mrn').visible, false);
});
test('no search results and legacy 13-ID input never invent new IDs', () => {
  const u = mount(defaultColumns().filter(c => c.id !== 'carrier')); let t = u.draw();
  assert.equal(u.input(t, 'Vežėjas matomas').props.disabled, true);
  u.nodes(t, 'input').find(n => n.props.type === 'search').props.onChange({ target: { value: 'not-a-column' } }); t = u.draw();
  assert.match(u.text(t), /Stulpelių nerasta/); u.submit(t); assert.equal(u.included[0].length, 13);
});
