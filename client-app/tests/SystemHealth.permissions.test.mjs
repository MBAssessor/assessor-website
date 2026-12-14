import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';

const require = createRequire(new URL('../package.json', import.meta.url));
const compile = name => require('esbuild').transformSync(
  readFileSync(new URL(`../src/${name}`, import.meta.url), 'utf8'),
  { loader: 'jsx', format: 'cjs' },
).code;
const healthCode = compile('SystemHealth.jsx');
const tick = async () => { for (let i = 0; i < 3; i++) await new Promise(setImmediate); };

function mount(actor) {
  const hooks = [], pending = [], calls = [], timers = new Map();
  let cursor = 0, timerId = 0, me = actor;
  const same = (a, b) => a && b.every((value, i) => Object.is(value, a[i]));
  const memo = (factory, deps) => {
    const i = cursor++;
    if (!hooks[i] || !same(hooks[i].deps, deps)) hooks[i] = { deps, value: factory() };
    return hooks[i].value;
  };
  const React = {
    createElement: (type, props, ...children) => ({ type, props: { ...props, children } }),
    useState(initial) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = initial;
      return [hooks[i], value => { hooks[i] = value; }];
    },
    useMemo: memo,
    useCallback: (fn, deps) => memo(() => fn, deps),
    useEffect(fn, deps) {
      const i = cursor++;
      if (hooks[i] && same(hooks[i].deps, deps)) return;
      hooks[i]?.cleanup?.();
      pending.push(() => { hooks[i] = { deps, cleanup: fn() }; });
    },
  };
  const mod = { exports: {} };
  vm.runInNewContext(healthCode, {
    module: mod, exports: mod.exports,
    require: name => name === 'react' ? React : name === './auth' ? { useAuth: () => ({ me }) }
      : name === './api' ? { apiGet: async url => { calls.push(url); return {}; } } : assert.fail(name),
    setInterval: (fn, ms) => { const id = ++timerId; timers.set(id, { fn, ms }); return id; },
    clearInterval: id => timers.delete(id),
  });
  return {
    calls, timers,
    draw(next = me) {
      me = next; cursor = 0;
      const tree = mod.exports.default();
      while (pending.length) pending.shift()();
      return tree;
    },
    unmount: () => hooks.forEach(h => h?.cleanup?.()),
  };
}

for (const role of ['manager', 'operator', 'representative', 'client', 'unknown', null]) {
  test(`direct System Health access denies ${role ?? 'anonymous'} without API or polling`, () => {
    const ui = mount(role === null ? null : { role_name: role });
    const tree = ui.draw();
    assert.match(JSON.stringify(tree), /Access denied/);
    assert.doesNotMatch(JSON.stringify(tree), /Refresh/);
    assert.equal(ui.calls.length, 0);
    assert.equal(ui.timers.size, 0);
  });
}

test('admin loads only both existing metric GETs and clears polling on unmount', async () => {
  const ui = mount({ role_name: 'admin' });
  ui.draw(); await tick();
  assert.deepEqual(ui.calls, ['/api/admin/metrics/submissions', '/api/admin/metrics/lrn']);
  assert.equal(ui.timers.size, 1);
  const timer = [...ui.timers.values()][0];
  assert.equal(timer.ms, 30000);
  timer.fn(); await tick();
  assert.equal(ui.calls.length, 4);
  assert.match(JSON.stringify(ui.draw()), /Refresh/);
  ui.unmount();
  assert.equal(ui.timers.size, 0);
});

test('admin becoming manager removes polling, denies content and makes no further GET', async () => {
  const ui = mount({ role_name: 'admin' });
  ui.draw(); await tick();
  assert.match(JSON.stringify(ui.draw({ role_name: 'manager' })), /Access denied/);
  await tick();
  assert.equal(ui.timers.size, 0);
  assert.equal(ui.calls.length, 2);
});

test('both System Health menu entries are admin-only while other staff entries retain manager', () => {
  const mod = { exports: {} };
  const React = { createElement() {} };
  vm.runInNewContext(compile('DesktopShell.jsx'), {
    module: mod, exports: mod.exports,
    require: name => name === 'react' ? React : name.endsWith('.css') ? {}
      : name === './exBlankActions' ? { EX_COPY_ACTIONS: [] } : {},
  });
  const items = mod.exports.desktopMenus.flatMap(menu => menu.items);
  const health = items.filter(item => item[1] === '/admin/system-health');
  assert.equal(health.length, 2);
  for (const item of health) assert.deepEqual(Array.from(item[2]), ['admin']);
  for (const path of ['/clients', '/admin/imap-mailboxes', '/declaration-parameters']) {
    assert.deepEqual(Array.from(items.find(item => item[1] === path)[2]), ['admin', 'manager']);
  }
});
