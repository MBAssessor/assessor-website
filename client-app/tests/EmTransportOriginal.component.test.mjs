import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';

const require = createRequire(import.meta.url);
const source = readFileSync(new URL('../src/EmTransportOriginal.jsx', import.meta.url), 'utf8');
const code = require('esbuild').transformSync(source, {loader: 'jsx', format: 'cjs'}).code;
const session = {id: 7, client_id: 2};
const defaults = {recordId: 15, submissionId: 30, messageId: 40, direction: 'inbound', session};
const receipt = changes => ({record_id: 15, submission_id: 30, source_message_id: 40, archive_message_id: 90,
  sha256: 'a'.repeat(64), environment: 'TEST', provenance: 'server_bound_transport_copy', ...changes});
const tick = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
const httpError = status => Object.assign(new Error('PRIVATE_ERROR_DETAIL'), {status});

function mount(initial = defaults) {
  const hooks = [], effects = [], calls = [];
  let cursor = 0, props = initial;
  const React = {
    createElement: (type, props, ...children) => ({type, props: {...props, children}}),
    useState(initial) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = initial;
      return [hooks[i], value => { hooks[i] = typeof value === 'function' ? value(hooks[i]) : value; }];
    },
    useRef(initial) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = {current: initial};
      return hooks[i];
    },
    useEffect(effect, deps) {
      const i = cursor++, previous = hooks[i];
      if (previous && deps.every((value, index) => Object.is(value, previous.deps[index]))) return;
      const next = {deps}; hooks[i] = next;
      effects.push(() => { previous?.cleanup?.(); next.cleanup = effect(); });
    },
  };
  const api = (path, options) => new Promise((resolve, reject) => calls.push({path, options, resolve, reject}));
  const mod = {exports: {}};
  vm.runInNewContext(code, {module: mod, exports: mod.exports, AbortController,
    require: name => name === 'react' ? React : name === './api' ? {api}
      : name === './EmArchiveOriginal' ? 'EmArchiveOriginal' : assert.fail(name)});
  const flush = () => { while (effects.length) effects.shift()(); };
  const draw = (next = props, runEffects = true) => {
    props = next; cursor = 0;
    const tree = mod.exports.default(props);
    if (runEffects) flush();
    return tree;
  };
  const nodes = (tree, type) => {
    const found = [];
    const visit = node => {
      if (Array.isArray(node)) return node.forEach(visit);
      if (!node || typeof node !== 'object') return;
      if (node.type === type) found.push(node);
      visit(node.props?.children);
    };
    visit(tree); return found;
  };
  const text = node => Array.isArray(node) ? node.map(text).join('') : node && typeof node === 'object' ? text(node.props?.children) : node == null ? '' : String(node);
  return {draw, flush, nodes, text, calls, button: () => nodes(draw(), 'button')[0],
    unmount: () => hooks.forEach(hook => hook?.cleanup?.())};
}

async function missing(props = defaults) {
  const u = mount(props); u.draw(); u.calls[0].reject(httpError(404)); await tick(); return u;
}
async function linked(props = defaults) {
  const u = mount(props); u.draw(); u.calls[0].resolve(receipt()); await tick(); return u;
}

test('mount only GETs; 404 permits one explicit POST and a TEST archive reader after verified success', async () => {
  const confirmed = [], u = await missing({...defaults, onLinked: value => confirmed.push(value)});
  const path = '/api/v1/admin/em_journal/15/submissions/30/messages/40/archive_original';
  assert.equal(u.calls[0].path, path); assert.deepEqual(Object.keys(u.calls[0].options), ['signal']);
  assert.equal(u.calls.length, 1); assert.equal(u.nodes(u.draw(), 'EmArchiveOriginal').length, 0);
  const button = u.button(); assert.equal(u.text(button), 'Patikrinti ir susieti originalą');
  const posting = button.props.onClick(); await button.props.onClick();
  assert.equal(u.calls.length, 2); assert.equal(u.calls[1].path, path);
  assert.deepEqual(Object.keys(u.calls[1].options).sort(), ['method', 'signal']);
  assert.equal(u.calls[1].options.method, 'POST');
  u.calls[1].resolve(receipt()); await posting;
  const tree = u.draw(), reader = u.nodes(tree, 'EmArchiveOriginal')[0];
  assert.match(u.text(tree), /Patikrinta archyvo kopija · TEST/);
  assert.match(u.text(tree), /To paties transporto atsakymo archyvo kopija/);
  assert.equal(reader.props.recordId, 15); assert.equal(reader.props.messageId, 90);
  assert.equal(reader.props.session, session); assert.equal(reader.props.expectedHash, 'a'.repeat(64));
  assert.equal(confirmed.length, 1); assert.equal(confirmed[0].client_id, 2); assert.equal(confirmed[0].actor_user_id, 7);
  assert.equal(u.calls.length, 2); assert.equal(u.nodes(tree, 'button').length, 0);
});

test('existing verified lookup renders the archive reader with no POST or implicit raw-file request', async () => {
  const u = await linked();
  assert.equal(u.calls.length, 1); assert.equal(u.calls[0].options.method, undefined);
  assert.equal(u.nodes(u.draw(), 'EmArchiveOriginal').length, 1);
  assert.doesNotMatch(u.text(u.draw()), /PROD|Priimta|accepted/);
  assert.doesNotMatch(source, /localStorage|sessionStorage|window\.open|profiles|\/reading/);
});

test('only inbound and valid exact numeric IDs/session can request or offer a write', () => {
  for (const changes of [{direction: 'outbound'}, {direction: 'incoming'}, {direction: null},
    {recordId: '15'}, {messageId: 0}, {submissionId: -1}, {session: null},
    {session: {...session, id: null}}, {session: {...session, client_id: '2'}}]) {
    const u = mount({...defaults, ...changes}); assert.equal(u.draw(), null); assert.equal(u.calls.length, 0);
  }
});

test('all scope IDs, archive ID, hash, TEST environment and provenance are mandatory', async () => {
  for (const changes of [{record_id: 16}, {submission_id: 31}, {source_message_id: 41},
    {record_id: '15'}, {archive_message_id: 0}, {archive_message_id: '90'}, {sha256: 'A'.repeat(64)},
    {sha256: null}, {environment: 'PROD'}, {environment: null}, {provenance: 'operator_supplied'},
    {provenance: null}, {client_id: 3}, {actor_user_id: 8}]) {
    const u = mount(); u.draw(); u.calls[0].resolve(receipt(changes)); await tick();
    assert.equal(u.nodes(u.draw(), 'EmArchiveOriginal').length, 0);
    assert.equal(u.text(u.button()), 'Patikrinti susiejimo būseną');
    assert.equal(u.calls.length, 1);
  }
});

test('malformed POST success does not publish a reader or notify the parent', async () => {
  const notified = [], u = await missing({...defaults, onLinked: r => notified.push(r)});
  const posting = u.button().props.onClick(); u.calls[1].resolve(receipt({source_message_id: 99})); await posting;
  assert.equal(notified.length, 0); assert.equal(u.nodes(u.draw(), 'EmArchiveOriginal').length, 0);
  assert.match(u.text(u.draw()), /Susiejimo baigtis nepatvirtinta/);
});

test('uncertain POST outcome retries through GET first and finds a committed idempotent copy', async () => {
  const u = await missing(), posting = u.button().props.onClick();
  u.calls[1].reject(new Error('PRIVATE_NETWORK_DETAIL')); await posting;
  assert.match(u.text(u.draw()), /Susiejimo baigtis nepatvirtinta/);
  assert.doesNotMatch(u.text(u.draw()), /PRIVATE_NETWORK_DETAIL/);
  const lookup = u.button().props.onClick();
  assert.equal(u.calls[2].options.method, undefined);
  u.calls[2].resolve(receipt()); await lookup;
  assert.equal(u.nodes(u.draw(), 'EmArchiveOriginal').length, 1);
  assert.equal(u.calls.filter(call => call.options.method === 'POST').length, 1);
});

test('GET 404 after uncertain POST enables another explicit idempotent attempt, never automatic POST', async () => {
  const u = await missing(), posting = u.button().props.onClick();
  u.calls[1].reject(httpError(503)); await posting;
  const lookup = u.button().props.onClick(); u.calls[2].reject(httpError(404)); await lookup;
  assert.equal(u.calls.length, 3); assert.equal(u.text(u.button()), 'Patikrinti ir susieti originalą');
  const retry = u.button().props.onClick(); u.calls[3].resolve(receipt()); await retry;
  assert.equal(u.calls[3].path, u.calls[1].path); assert.equal(u.calls[3].options.method, 'POST');
});

test('non-404 lookup errors offer only a GET retry and never reveal server detail', async () => {
  for (const status of [401, 403, 409, 423, 500, 503]) {
    const u = mount(); u.draw(); u.calls[0].reject(httpError(status)); await tick();
    assert.equal(u.text(u.button()), 'Patikrinti susiejimo būseną');
    assert.doesNotMatch(u.text(u.draw()), /PRIVATE_ERROR_DETAIL/);
    const retry = u.button().props.onClick(); assert.equal(u.calls[1].options.method, undefined);
    u.calls[1].reject(httpError(status)); await retry;
  }
});

test('selection, actor and tenant changes hide linked reader before effect cleanup', async () => {
  for (const changes of [{recordId: 16}, {submissionId: 31}, {messageId: 41},
    {session: {...session, id: 8}}, {session: {...session, client_id: 3}}, {direction: 'outbound'}]) {
    const u = await linked(), tree = u.draw({...defaults, ...changes}, false);
    assert.equal(u.nodes(tree, 'EmArchiveOriginal').length, 0);
    assert.doesNotMatch(u.text(tree), /Patikrinta archyvo kopija/);
    u.flush(); assert.equal(u.calls[0].options.signal.aborted, true);
  }
});

test('late lookup and POST success never publish or notify a changed selection', async () => {
  for (const write of [false, true]) {
    const notified = [], props = {...defaults, onLinked: r => notified.push(r)};
    const u = write ? await missing(props) : mount(props);
    if (!write) u.draw();
    const pending = write ? u.button().props.onClick() : null;
    const call = u.calls.at(-1);
    u.draw({...props, messageId: 41}, false);
    call.resolve(receipt()); if (pending) await pending; else await tick();
    assert.equal(notified.length, 0); assert.equal(u.nodes(u.draw(undefined, false), 'EmArchiveOriginal').length, 0);
    u.flush(); assert.equal(call.options.signal.aborted, true);
    u.unmount();
  }
});

test('unmount aborts pending POST and its late completion cannot notify or publish', async () => {
  const notified = [], u = await missing({...defaults, onLinked: r => notified.push(r)});
  const posting = u.button().props.onClick(), pending = u.calls[1]; u.unmount();
  assert.equal(pending.options.signal.aborted, true);
  pending.resolve(receipt()); await posting;
  assert.equal(notified.length, 0); assert.equal(u.nodes(u.draw(), 'EmArchiveOriginal').length, 0);
});
