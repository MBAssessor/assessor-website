// Durable working-copy writes are separate from explicit archive creation.
// send receives frozen JSON; adapters must not rebuild it from live React state.
const BASE = '/api/record-templates/working-copies';
const bodyKeys = ['expected_actor_id', 'profile_id', 'mode', 'record_id', 'base_dataset_id', 'content', 'editor_state'];
function bodyText(body) {
  if (!body || typeof body !== 'object') throw new Error('Darbo kopijos turinys neparuoštas.');
  const selected = {};
  for (const key of bodyKeys) if (body[key] !== undefined) selected[key] = body[key];
  return JSON.stringify(selected);
}
const uncertainError = error => !error?.status || error.status === 408 || error.status >= 500;

export function createWorkingCopyController({
  current, send, changed = () => {}, onArchived = () => {}, debounceMs = 1500,
  uuid = () => globalThis.crypto.randomUUID(), schedule = setTimeout, cancelSchedule = clearTimeout,
}) {
  let owner = current()?.owner, mounted = false, epoch = 0, id = uuid(), revision = 0;
  let payloadSha256 = null, savedAt = null, latest = null, acknowledged = null, generation = 0;
  let phase = 'idle', error = null, timer = null, inFlight = null, frozen = null;
  let archiveIntent = false, archivePromise = null, closed = false;
  const dirty = () => latest !== null && latest !== acknowledged;
  const eligible = () => mounted && current()?.owner === owner && current()?.ready && current()?.enabled && !closed;
  const isCurrent = op => mounted && op.epoch === epoch && op.owner === owner && current()?.owner === owner;
  const clearTimer = () => { if (timer !== null) cancelSchedule(timer); timer = null; };
  function state() {
    const uncertain = Boolean(frozen?.uncertain);
    return { phase, id, revision, payloadSha256, savedAt, dirty: dirty(), busy: Boolean(inFlight),
      pending: Boolean(inFlight || uncertain || archiveIntent), uncertain, archivePending: archiveIntent || frozen?.kind === 'archive',
      closed, error, canRetry: Boolean(frozen && !inFlight && phase !== 'conflict' && phase !== 'invalid' && !closed) };
  }
  const notify = () => { if (mounted && current()?.owner === owner) changed(state()); };
  function reset(nextOwner) {
    clearTimer(); epoch += 1; owner = nextOwner; id = uuid(); revision = 0;
    payloadSha256 = null; savedAt = null; latest = null; acknowledged = null; generation = 0;
    phase = 'idle'; error = null; inFlight = null; frozen = null; archiveIntent = false; archivePromise = null; closed = false;
  }
  function syncOwner() { if (current()?.owner !== owner) reset(current()?.owner); }
  function capture() {
    const next = bodyText(current()?.body);
    if (next !== latest) { latest = next; generation += 1; }
    return next;
  }
  function enqueue() {
    clearTimer();
    if (!eligible() || !dirty() || frozen || inFlight || archiveIntent || error) return;
    phase = 'scheduled';
    timer = schedule(() => { timer = null; void autoSave(); }, debounceMs);
  }
  function change() {
    syncOwner();
    if (!eligible()) return { status: 'blocked' };
    if (frozen?.kind === 'archive' || closed) return { status: 'blocked', reason: 'archive' };
    capture();
    if (!frozen && !inFlight) { error = null; phase = dirty() ? 'dirty' : 'saved'; enqueue(); }
    notify(); return { status: dirty() ? 'dirty' : 'unchanged' };
  }
  function operation(kind) {
    const snapshot = latest;
    const body = kind === 'archive'
      ? { request_id: uuid(), expected_revision: revision, expected_payload_sha256: payloadSha256, expected_actor_id: JSON.parse(snapshot).expected_actor_id }
      : { ...JSON.parse(snapshot), request_id: uuid(), expected_revision: revision };
    return { kind, owner, epoch, id, snapshot, generation, expectedRevision: revision, uncertain: false,
      method: kind === 'archive' ? 'POST' : 'PUT', path: `${BASE}/${encodeURIComponent(id)}${kind === 'archive' ? '/save' : ''}`, bodyText: JSON.stringify(body) };
  }
  async function autoSave() {
    syncOwner();
    if (!eligible() || frozen || inFlight || archiveIntent) return { status: 'blocked' };
    capture();
    if (!dirty()) return { status: 'unchanged' };
    // Timer writes one snapshot. Continued typing waits for another debounce;
    // only explicit flush/archive drains through newer generations immediately.
    return execute(operation('working-copy'));
  }
  async function execute(op) {
    frozen = op; phase = op.kind === 'archive' ? 'archiving' : 'saving'; error = null;
    // Publish the in-flight lock before calling an adapter that can re-enter.
    let resolveFlight;
    const flight = new Promise(resolve => { resolveFlight = resolve; });
    inFlight = flight; notify();
    let result;
    try {
      const response = await send({ method: op.method, path: op.path, bodyText: op.bodyText, kind: op.kind });
      if (!isCurrent(op)) return result = { status: 'stale' };
      if (response?.id !== op.id || !Number.isSafeInteger(response?.revision) || response.revision < 1
          || (op.kind === 'working-copy' && (response.revision < op.expectedRevision || typeof response.payload_sha256 !== 'string' || !/^[a-f0-9]{64}$/i.test(response.payload_sha256)))
          || (op.kind === 'archive' && (response.status !== 'closed' || !response.record_id))) {
        throw new Error('Serverio išsaugojimo patvirtinimas neatitinka užklausos.');
      }
      frozen = null; error = null; revision = response.revision; savedAt = response.saved_at || savedAt;
      if (op.kind === 'archive') {
        closed = true; archiveIntent = false; phase = 'archived';
        capture();
        if (latest !== op.snapshot) {
          error = new Error('Archyve išsaugota ankstesnė būsena. Naujesnė įvestis liko šiame lange.');
          return result = { status: 'archived-with-newer-edits', result: response };
        }
        // A callback/navigation failure must never repeat an acknowledged POST.
        try { await onArchived(response); }
        catch (callbackError) { if (isCurrent(op)) { error = callbackError; phase = 'archived'; } return result = { status: 'archived-callback-error', result: response }; }
        return result = { status: 'archived', result: response };
      }
      payloadSha256 = response.payload_sha256; acknowledged = op.snapshot;
      // Observe edits that occurred during the request even if React's effect
      // calling change() has not run yet.
      capture(); phase = dirty() ? 'dirty' : 'saved';
      return result = { status: 'saved', result: response };
    } catch (caught) {
      if (!isCurrent(op)) return result = { status: 'stale' };
      error = caught;
      op.uncertain = op.uncertain || uncertainError(caught);
      phase = op.uncertain ? 'uncertain' : caught.status === 409 ? 'conflict' : [401, 403].includes(caught.status) ? 'unauthorized' : 'invalid';
      // 409 is never bypassed, including after an uncertain earlier attempt.
      if (caught.status === 409) phase = 'conflict';
      if (!op.uncertain) archiveIntent = false;
      if (phase === 'invalid') { frozen = null; archiveIntent = false; }
      return result = { status: phase, error: caught };
    } finally {
      if (inFlight === flight) {
        inFlight = null;
        if (isCurrent(op)) { if (!frozen && !closed && !archiveIntent) enqueue(); notify(); }
      }
      resolveFlight(result || { status: 'stale' });
    }
  }
  async function flush() {
    syncOwner(); clearTimer();
    const openedEpoch = epoch;
    if (!eligible()) return { status: 'blocked' };
    capture();
    while (eligible() && epoch === openedEpoch) {
      if (inFlight) { await inFlight; if (epoch !== openedEpoch || !eligible()) return { status: 'stale' }; }
      if (frozen) return { status: phase };
      capture();
      if (acknowledged !== null && !dirty()) { phase = 'saved'; notify(); return { status: 'unchanged' }; }
      const result = await execute(operation('working-copy'));
      if (result.status !== 'saved') return result;
      if (!dirty()) return result;
      // A newer local generation is written once after the acknowledged one.
      clearTimer();
    }
    return { status: 'stale' };
  }
  async function archive() {
    syncOwner();
    if (archivePromise) return archivePromise;
    if (archiveIntent) return { status: 'blocked' };
    if (!eligible() || (frozen && !(inFlight && frozen.kind === 'working-copy' && !frozen.uncertain)) || closed) return { status: 'blocked' };
    archiveIntent = true; clearTimer(); notify(); const openedEpoch = epoch;
    const job = (async () => {
      const result = await flush();
      if (epoch !== openedEpoch || !eligible()) return { status: 'stale' };
      if (!['saved', 'unchanged'].includes(result.status)) return result;
      // No await between this final comparison and freezing the archive POST.
      capture();
      if (dirty()) return { status: 'blocked', reason: 'newer-edits' };
      return execute(operation('archive'));
    })();
    archivePromise = job;
    try { return await job; }
    finally { if (archivePromise === job) { archivePromise = null; if (!frozen) archiveIntent = false; notify(); } }
  }
  async function retry() {
    syncOwner(); clearTimer();
    if (!eligible() || !state().canRetry) return { status: 'blocked' };
    const op = { ...frozen, epoch };
    const result = await execute(op);
    if (result.status === 'saved') {
      // An archive intent that failed while flushing needs another explicit
      // archive action; retry alone never silently promotes a working copy.
      archiveIntent = false; enqueue(); notify();
    }
    return result;
  }
  function restore(copy) {
    syncOwner();
    if (!eligible() || inFlight || frozen?.uncertain || archiveIntent) return { status: 'blocked' };
    if (copy?.status !== 'open' || copy.can_restore !== true || copy.source_current === false || !copy.id
        || !Number.isSafeInteger(copy.revision) || copy.revision < 1 || !/^[a-f0-9]{64}$/i.test(copy.payload_sha256 || '')) return { status: 'blocked', reason: 'restore' };
    const base = current().body || {};
    const restored = { ...base };
    // Actor binding comes from the current authenticated UI, never a stored
    // shared copy's creator or a field echoed by its GET representation.
    for (const key of bodyKeys) if (key !== 'expected_actor_id' && copy[key] !== undefined) restored[key] = copy[key];
    if (!copy.content || !copy.editor_state) return { status: 'blocked', reason: 'restore' };
    clearTimer(); epoch += 1; id = copy.id; revision = copy.revision; payloadSha256 = copy.payload_sha256; savedAt = copy.saved_at || null;
    latest = acknowledged = bodyText(restored); generation = 0; error = null; frozen = null; phase = 'saved'; closed = false;
    notify(); return { status: 'restored', body: JSON.parse(latest) };
  }
  function startNew() {
    syncOwner();
    if (inFlight || frozen?.uncertain || archiveIntent) return { status: 'blocked' };
    reset(owner); notify(); return { status: 'new', id };
  }
  return { change, flush, archive, retry, restore, startNew, state, pending: () => state().pending,
    setOwner(nextOwner) { if (nextOwner !== owner) { reset(nextOwner); notify(); } },
    setMounted(value) {
      if (mounted === value) return;
      mounted = value;
      if (!value) { clearTimer(); epoch += 1; if (frozen) { frozen.uncertain = true; phase = 'uncertain'; } }
      else { syncOwner(); if (frozen && !inFlight) frozen.epoch = epoch; notify(); }
    },
  };
}
