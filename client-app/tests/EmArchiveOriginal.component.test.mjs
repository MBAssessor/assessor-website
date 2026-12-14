import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {createHash, webcrypto} from 'node:crypto';
import vm from 'node:vm';

const require = createRequire(import.meta.url);
const source = readFileSync(new URL('../src/EmArchiveOriginal.jsx', import.meta.url), 'utf8');
const code = require('esbuild').transformSync(source, {loader: 'jsx', format: 'cjs'}).code;
const session = {id: 7, client_id: 2};
function reply(bytes = Buffer.from('%PDF-1.7\nsynthetic original'), media_type = 'application/pdf') {
  return {record_id: 10, message_id: 50, actor_user_id: 7, client_id: 2,
    sha256: createHash('sha256').update(bytes).digest('hex'), size_bytes: bytes.length,
    media_type, content_base64: bytes.toString('base64')};
}
const defaultReply = reply();
const defaults = {recordId: 10, messageId: 50, session, expectedHash: defaultReply.sha256};
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7l8AAAAASUVORK5CYII=', 'base64');
const pageReply = (page_number = 1, page_count = 2, sha256 = defaultReply.sha256, bytes = png) => ({
  record_id: 10, message_id: 50, actor_user_id: 7, client_id: 2, sha256, page_number, page_count,
  size_bytes: defaultReply.size_bytes, media_type: 'image/png', image_size_bytes: bytes.length,
  image_sha256: createHash('sha256').update(bytes).digest('hex'), image_base64: bytes.toString('base64'),
});
async function until(condition) {
  for (let i = 0; i < 1000 && !condition(); i++) await new Promise(resolve => setImmediate(resolve));
  assert.ok(condition(), 'expected async operation to finish or dispatch a page request');
}

function mount(initial = defaults, digest = (...args) => webcrypto.subtle.digest(...args)) {
  const hooks = [], effects = [], calls = [], created = [], revoked = [];
  let cursor = 0, props = initial;
  const React = {
    createElement: (type, props, ...children) => ({type, props: {...props, children}}),
    useState(initial) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = initial;
      return [hooks[i], value => { hooks[i] = value; }];
    },
    useRef(initial) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = {current: initial};
      return hooks[i];
    },
    useEffect(effect, deps) {
      const i = cursor++, previous = hooks[i];
      if (previous && deps.every((value, index) => Object.is(value, previous.deps[index]))) return;
      const next = {deps, cleanup: undefined};
      hooks[i] = next;
      effects.push(() => { previous?.cleanup?.(); next.cleanup = effect(); });
    },
  };
  const api = (path, options) => new Promise((resolve, reject) => calls.push({path, options, resolve, reject}));
  const mod = {exports: {}};
  vm.runInNewContext(code, {module: mod, exports: mod.exports, AbortController, Blob,
    TextDecoder, Uint8Array, atob, btoa, crypto: {subtle: {digest}},
    URL: {createObjectURL(blob) { const url = 'blob:test-' + (created.length + 1); created.push({url, blob}); return url; },
      revokeObjectURL(url) { revoked.push(url); }},
    require: name => name === 'react' ? React : name === './api' ? {api} : assert.fail(name)});
  const flush = () => { while (effects.length) effects.shift()(); };
  const draw = (next = props, runEffects = true) => {
    props = next; cursor = 0;
    const tree = mod.exports.default(props);
    if (runEffects) flush();
    return tree;
  };
  const nodes = (tree, type) => {
    const result = [];
    const walk = value => {
      if (Array.isArray(value)) return value.forEach(walk);
      if (!value || typeof value !== 'object') return;
      if (value.type === type) result.push(value);
      walk(value.props?.children);
    };
    walk(tree); return result;
  };
  const text = value => Array.isArray(value) ? value.map(text).join('') : value && typeof value === 'object' ? text(value.props?.children) : value == null ? '' : String(value);
  const unmount = () => hooks.forEach(value => value?.cleanup?.());
  const open = () => nodes(draw(), 'button')[0].props.onClick();
  const close = () => nodes(draw(), 'button').find(button => text(button) === 'Užverti originalą').props.onClick();
  const button = label => nodes(draw(), 'button').find(node => text(node) === label);
  return {draw, flush, nodes, text, calls, created, revoked, unmount, open, close, button};
}

async function completeOpen(u, opening, value = defaultReply, page = {...pageReply(1, 2, value.sha256), size_bytes: value.size_bytes}) {
  const index = u.calls.length - 1;
  let finished = false;
  const done = opening.then(() => { finished = true; });
  u.calls[index].resolve(value);
  await until(() => finished || u.calls.length > index + 1);
  if (!finished) u.calls[index + 1].resolve(page);
  await done;
}
async function loaded(value = defaultReply, initial = {...defaults, expectedHash: value.sha256}) {
  const u = mount(initial), opening = u.open();
  await completeOpen(u, opening, value);
  return u;
}
function rejected(u, pattern = /Failas nerodomas|viršija/) {
  const tree = u.draw();
  assert.match(u.text(tree), pattern);
  assert.equal(u.nodes(tree, 'iframe').length, 0);
  assert.equal(u.nodes(tree, 'img').length, 0);
  assert.equal(u.nodes(tree, 'pre').length, 0);
  assert.equal(u.nodes(tree, 'a').length, 0);
  assert.equal(u.created.length, 0);
}

test('explicit original GET followed by verified page 1 PNG, original download and both URLs released on close', async () => {
  const u = mount(); u.draw(); assert.equal(u.calls.length, 0);
  const opening = u.open();
  assert.equal(u.calls[0].path, '/api/v1/admin/em_journal/10/archive_messages/50/original');
  assert.deepEqual(Object.keys(u.calls[0].options), ['signal']);
  assert.equal(u.nodes(u.draw(), 'button')[0].props.disabled, true);
  await completeOpen(u, opening);
  assert.equal(u.calls[1].path, '/api/v1/admin/em_journal/10/archive_messages/50/original/pages/1');
  assert.deepEqual(Object.keys(u.calls[1].options), ['signal']);
  const tree = u.draw(), image = u.nodes(tree, 'img')[0], link = u.nodes(tree, 'a')[0];
  assert.equal(u.nodes(tree, 'iframe').length, 0);
  assert.equal(image.props.alt, 'Originalaus PDF puslapis 1 iš 2');
  assert.equal(image.props.src, 'blob:test-2'); assert.equal(link.props.href, 'blob:test-1');
  assert.equal(link.props.download, 'archyvo-pranesimas-50.pdf');
  assert.equal(u.created[0].blob.type, 'application/pdf');
  assert.equal(u.created[1].blob.type, 'image/png');
  assert.deepEqual(Buffer.from(await u.created[1].blob.arrayBuffer()), png);
  assert.deepEqual(Buffer.from(await u.created[0].blob.arrayBuffer()), Buffer.from(defaultReply.content_base64, 'base64'));
  u.close(); assert.deepEqual(u.revoked, ['blob:test-1', 'blob:test-2']);
  assert.equal(u.nodes(u.draw(), 'img').length, 0);
  u.unmount(); assert.equal(u.revoked.length, 2);
});

test('XML is fatal UTF8-decoded inert text including DTD and script-like content', async () => {
  const xml = '<?xml version="1.0"?><!DOCTYPE x SYSTEM "https://invalid.example/secret"><x><script>alert(1)</script></x>';
  for (const media of ['application/xml', 'text/xml']) {
    const u = await loaded(reply(Buffer.from(xml), media)), tree = u.draw(), pre = u.nodes(tree, 'pre')[0];
    assert.equal(pre.props.children[0], xml); assert.equal(pre.props.dangerouslySetInnerHTML, undefined);
    assert.equal(u.nodes(tree, 'iframe').length, 0); assert.equal(u.nodes(tree, 'script').length, 0);
    assert.equal(u.created.length, 0); assert.equal(u.calls.length, 1);
  }
  assert.doesNotMatch(source, /DOMParser|dangerouslySetInnerHTML|window\.open|localStorage|sessionStorage/);
});

test('each response scope ID must match exactly, without string coercion', async () => {
  for (const key of ['client_id', 'actor_user_id', 'record_id', 'message_id']) {
    for (const value of [defaultReply[key] + 1, String(defaultReply[key]), null]) {
      rejected(await loaded({...defaultReply, [key]: value}));
    }
  }
});

test('invalid input IDs and missing or malformed expected SHA disable requests', async () => {
  for (const changes of [{recordId: '10'}, {messageId: 0}, {messageId: 1n}, {session: null},
    {session: {...session, id: null}}, {session: {...session, client_id: -1}},
    {expectedHash: null}, {expectedHash: 'a'.repeat(63)}, {expectedHash: 'A'.repeat(64)}]) {
    const u = mount({...defaults, ...changes}), tree = u.draw();
    assert.equal(u.nodes(tree, 'button')[0].props.disabled, true);
    await u.open(); assert.equal(u.calls.length, 0);
  }
});

test('response hash and actual byte SHA must both match selected message expectedHash', async () => {
  for (const value of [{...defaultReply, sha256: 'a'.repeat(64)}, {...defaultReply, sha256: null},
    {...defaultReply, content_base64: Buffer.from('%PDF-1.7\nsynthetic changed!').toString('base64')}]) {
    rejected(await loaded(value, defaults));
  }
  const changed = Buffer.from(defaultReply.content_base64, 'base64'); changed[changed.length - 1] ^= 1;
  rejected(await loaded({...defaultReply, content_base64: changed.toString('base64')}, defaults), /SHA256 nesutampa/);
});

test('base64 must be canonical and exactly sized; MIME and PDF signature are checked', async () => {
  const tiny = reply(Buffer.from('f'), 'application/xml');
  for (const encoded of ['Zh==', 'Zg=', 'Zg===', 'Zg==\n', 'Zg--', 'Z=g=', '', 'Zg']) {
    rejected(await loaded({...tiny, content_base64: encoded}));
  }
  for (const value of [{...defaultReply, size_bytes: defaultReply.size_bytes + 1},
    {...defaultReply, size_bytes: String(defaultReply.size_bytes)}, {...defaultReply, size_bytes: 0},
    {...defaultReply, media_type: 'text/html'}, {...defaultReply, media_type: 'application/pdf; charset=utf-8'},
    reply(Buffer.from('<html>fake pdf</html>')), reply(Buffer.from([0xc3, 0x28]), 'application/xml')]) {
    rejected(await loaded(value));
  }
});

test('8 MiB PDF and 2 MiB XML boundaries are enforced before allocating decoded bytes', async () => {
  const pdf = Buffer.alloc(8 * 1024 * 1024, 32); pdf.write('%PDF-1.7');
  const u = await loaded(reply(pdf)); assert.equal(u.nodes(u.draw(), 'img').length, 1); u.unmount();
  const xml = Buffer.alloc(2 * 1024 * 1024, 32); xml.write('<x/>');
  const x = await loaded(reply(xml, 'application/xml')); assert.equal(x.nodes(x.draw(), 'pre')[0].props.children[0].length, xml.length);
  rejected(await loaded({...defaultReply, size_bytes: pdf.length + 1}), /viršija/);
  rejected(await loaded({...reply(xml, 'application/xml'), size_bytes: xml.length + 1}), /viršija/);
  rejected(await loaded({...defaultReply, content_base64: 'A'.repeat(4 * Math.ceil(pdf.length / 3) + 4)}));
});

test('all selection, tenant, actor and expectedHash changes hide old content before effect cleanup', async () => {
  for (const changes of [{recordId: 11}, {messageId: 51}, {session: {...session, id: 8}},
    {session: {...session, client_id: 3}}, {expectedHash: 'a'.repeat(64)}, {session: null}]) {
    const u = await loaded();
    const tree = u.draw({...defaults, ...changes}, false);
    assert.equal(u.nodes(tree, 'img').length, 0); assert.equal(u.nodes(tree, 'a').length, 0);
    u.flush(); assert.deepEqual(u.revoked, ['blob:test-1', 'blob:test-2']);
    assert.equal(u.calls.length, 2);
  }
  const value = reply(Buffer.from('<private>OLD_ACTOR_XML</private>'), 'application/xml');
  const u = await loaded(value);
  assert.doesNotMatch(u.text(u.draw({...defaults, expectedHash: value.sha256, session: {...session, id: 8}}, false)), /OLD_ACTOR_XML/);
  u.flush();
});

test('late API responses are discarded after scope change, close or unmount', async () => {
  for (const cancel of [u => u.draw({...defaults, messageId: 51}), u => u.close(), u => u.unmount()]) {
    const u = mount(), opening = u.open(), pending = u.calls[0]; cancel(u);
    assert.equal(pending.options.signal.aborted, true);
    pending.resolve(defaultReply); await opening;
    assert.equal(u.created.length, 0); assert.equal(u.nodes(u.draw(), 'iframe').length, 0);
  }
});

test('late crypto completion cannot create a URL even before scope effect cleanup', async () => {
  let finish, entered;
  const started = new Promise(resolve => { entered = resolve; });
  const digest = (...args) => new Promise(resolve => { finish = async () => resolve(await webcrypto.subtle.digest(...args)); entered(); });
  const u = mount(defaults, digest), opening = u.open(); u.calls[0].resolve(defaultReply);
  await started;
  u.draw({...defaults, session: {...session, id: 8}}, false);
  await finish(); await opening;
  assert.equal(u.created.length, 0); u.flush();
  assert.equal(u.nodes(u.draw(), 'iframe').length, 0);
});

test('new opening revokes previous PDF and image; unmount releases both final URLs', async () => {
  const u = await loaded(), opening = u.open();
  assert.deepEqual(u.revoked, ['blob:test-1', 'blob:test-2']);
  assert.equal(u.nodes(u.draw(), 'img').length, 0);
  await completeOpen(u, opening);
  assert.equal(u.nodes(u.draw(), 'img')[0].props.src, 'blob:test-4');
  u.unmount(); assert.deepEqual(u.revoked, ['blob:test-1', 'blob:test-2', 'blob:test-3', 'blob:test-4']);
});

test('404, 423 and 409 distinguish unavailable original, scan and hash; server details remain hidden', async () => {
  for (const [status, expected] of [[404, /TODO: originalas nesusietas arba nepatvirtintas/],
    [423, /saugumo patikra/], [409, /SHA256 nesutampa/], [500, /Nepavyko patikimai/]]) {
    const u = mount(), opening = u.open();
    u.calls[0].reject(Object.assign(new Error('PRIVATE_STORAGE_SERVER_DETAIL'), {status})); await opening;
    assert.match(u.text(u.draw()), expected); assert.doesNotMatch(u.text(u.draw()), /PRIVATE_STORAGE_SERVER_DETAIL/);
    assert.equal(u.created.length, 0);
  }
});

test('page navigation respects bounds, blocks concurrent clicks and revokes the replaced image', async () => {
  const u = await loaded();
  assert.equal(u.button('Ankstesnis puslapis').props.disabled, true);
  await u.button('Ankstesnis puslapis').props.onClick(); assert.equal(u.calls.length, 2);
  const next = u.button('Kitas puslapis'), loading = next.props.onClick();
  assert.equal(u.calls[2].path.endsWith('/pages/2'), true);
  assert.equal(u.button('Kitas puslapis').props.disabled, true);
  assert.equal(u.button('Ankstesnis puslapis').props.disabled, true);
  await next.props.onClick(); assert.equal(u.calls.length, 3);
  assert.deepEqual(u.revoked, ['blob:test-2']);
  assert.equal(u.nodes(u.draw(), 'img').length, 0);
  assert.equal(u.nodes(u.draw(), 'a')[0].props.href, 'blob:test-1');
  u.calls[2].resolve(pageReply(2)); await loading;
  assert.match(u.text(u.draw()), /Puslapis 2 iš 2/);
  assert.equal(u.button('Kitas puslapis').props.disabled, true);
  await u.button('Kitas puslapis').props.onClick(); assert.equal(u.calls.length, 3);
  const previous = u.button('Ankstesnis puslapis').props.onClick();
  u.calls[3].resolve(pageReply(1)); await previous;
  assert.equal(u.nodes(u.draw(), 'img')[0].props.alt, 'Originalaus PDF puslapis 1 iš 2');
  u.unmount(); assert.deepEqual(u.revoked, ['blob:test-2', 'blob:test-3', 'blob:test-1', 'blob:test-4']);
});

test('renderer 503 keeps original download available and page retry can recover', async () => {
  const u = mount(), opening = u.open(); u.calls[0].resolve(defaultReply);
  await until(() => u.calls.length === 2);
  assert.equal(u.nodes(u.draw(), 'a')[0].props.href, 'blob:test-1');
  u.calls[1].reject(Object.assign(new Error('PRIVATE_RENDERER_PATH'), {status: 503})); await opening;
  assert.match(u.text(u.draw()), /TODO: puslapio peržiūra/);
  assert.doesNotMatch(u.text(u.draw()), /PRIVATE_RENDERER_PATH/);
  assert.equal(u.nodes(u.draw(), 'a').length, 1);
  const retry = u.button('Kartoti puslapio peržiūrą').props.onClick();
  assert.equal(u.calls[2].path.endsWith('/pages/1'), true);
  u.calls[2].resolve(pageReply()); await retry;
  assert.equal(u.nodes(u.draw(), 'img').length, 1);
  assert.equal(u.created.filter(item => item.blob.type === 'application/pdf').length, 1);
});

async function badPage(value) {
  const u = mount(), opening = u.open();
  await completeOpen(u, opening, defaultReply, value);
  assert.equal(u.nodes(u.draw(), 'img').length, 0);
  assert.equal(u.nodes(u.draw(), 'a')[0].props.href, 'blob:test-1');
  assert.equal(u.created.length, 1);
  assert.equal(u.nodes(u.draw(), 'p').filter(node => node.props.role === 'alert').length, 1);
  return u;
}

test('page scope, source hash, requested page, counts and media metadata must agree', async () => {
  for (const change of [{record_id: 11}, {message_id: 51}, {actor_user_id: 8}, {client_id: 3},
    {client_id: '2'}, {sha256: 'b'.repeat(64)}, {page_number: 2}, {page_number: '1'},
    {page_count: 0}, {page_count: 201}, {page_count: 1.5}, {page_count: '2'},
    {size_bytes: defaultReply.size_bytes + 1}, {media_type: 'image/svg+xml'}, {image_size_bytes: png.length + 1}]) {
    await badPage({...pageReply(), ...change});
  }
  const u = await loaded(), loading = u.button('Kitas puslapis').props.onClick();
  u.calls[2].resolve(pageReply(2, 3)); await loading;
  assert.equal(u.nodes(u.draw(), 'img').length, 0);
  assert.equal(u.created.length, 2);
});

test('PNG byte hash, canonical base64, signature and IHDR dimensions are validated', async () => {
  for (const change of [{image_sha256: '0'.repeat(64)}, {image_sha256: null},
    {image_base64: png.toString('base64') + '\n'}, {image_base64: 'Zh=='}, {image_base64: 'Zg='}]) {
    await badPage({...pageReply(), ...change});
  }
  const badMagic = Buffer.from(png); badMagic[0] = 0;
  const bigPixels = Buffer.from(png); bigPixels.writeUInt32BE(4000, 16); bigPixels.writeUInt32BE(2001, 20);
  const zeroWidth = Buffer.from(png); zeroWidth.writeUInt32BE(0, 16);
  const missingHeader = Buffer.from(png); missingHeader.write('IDAT', 12);
  for (const bytes of [badMagic, bigPixels, zeroWidth, missingHeader, png.subarray(0, 20)]) {
    await badPage(pageReply(1, 2, defaultReply.sha256, bytes));
  }
});

test('PNG 4 MiB and 8 million pixels plus 200 pages boundaries are enforced', async () => {
  const bytes = Buffer.alloc(4 * 1024 * 1024); png.copy(bytes);
  bytes.writeUInt32BE(4000, 16); bytes.writeUInt32BE(2000, 20);
  const u = mount(), opening = u.open();
  await completeOpen(u, opening, defaultReply, pageReply(1, 200, defaultReply.sha256, bytes));
  assert.equal(u.nodes(u.draw(), 'img').length, 1);
  assert.match(u.text(u.draw()), /Puslapis 1 iš 200/); u.unmount();
  const tooLarge = Buffer.concat([bytes, Buffer.from([0])]);
  await badPage(pageReply(1, 2, defaultReply.sha256, tooLarge));
});

test('late page responses cannot restore images after scope change, close, unmount or a new opening', async () => {
  for (const cancel of [u => u.draw({...defaults, messageId: 51}),
    u => u.draw({...defaults, session: {...session, id: 8}}), u => u.close(), u => u.unmount()]) {
    const u = await loaded(), loading = u.button('Kitas puslapis').props.onClick(), pending = u.calls[2];
    cancel(u); assert.equal(pending.options.signal.aborted, true);
    pending.resolve(pageReply(2)); await loading;
    assert.equal(u.created.length, 2); assert.equal(u.nodes(u.draw(), 'img').length, 0);
    assert.deepEqual(u.revoked, ['blob:test-2', 'blob:test-1']);
  }
  const u = await loaded(), oldLoading = u.button('Kitas puslapis').props.onClick(), old = u.calls[2];
  const newOpening = u.open(); await completeOpen(u, newOpening);
  old.resolve(pageReply(2)); await oldLoading;
  assert.equal(u.nodes(u.draw(), 'img')[0].props.alt, 'Originalaus PDF puslapis 1 iš 2');
  assert.equal(u.created.length, 4);
});

test('late PNG crypto completion does not publish across a render-before-cleanup actor change', async () => {
  let finish, entered, digests = 0;
  const started = new Promise(resolve => { entered = resolve; });
  const digest = (...args) => ++digests === 1 ? webcrypto.subtle.digest(...args)
    : new Promise(resolve => { finish = async () => resolve(await webcrypto.subtle.digest(...args)); entered(); });
  const u = mount(defaults, digest), opening = u.open();
  u.calls[0].resolve(defaultReply); await until(() => u.calls.length === 2);
  u.calls[1].resolve(pageReply()); await started;
  const tree = u.draw({...defaults, session: {...session, id: 8}}, false);
  assert.equal(u.nodes(tree, 'img').length, 0); assert.equal(u.nodes(tree, 'a').length, 0);
  await finish(); await opening;
  assert.equal(u.created.length, 1); u.flush(); assert.deepEqual(u.revoked, ['blob:test-1']);
});
