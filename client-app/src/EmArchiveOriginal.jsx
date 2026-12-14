import React, {useEffect, useRef, useState} from 'react';
import {api} from './api';

const MAX_BYTES = 8 * 1024 * 1024;
const MAX_XML_BYTES = 2 * 1024 * 1024;
const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
const positiveId = value => Number.isSafeInteger(value) && value > 0;
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const fail = (code = 'INVALID_ORIGINAL') => { throw new Error(code); };

function verifyBinding(value, binding) {
  if (!value || typeof value !== 'object' || Array.isArray(value)
    || value.record_id !== binding.recordId || value.message_id !== binding.messageId
    || value.client_id !== binding.clientId || value.actor_user_id !== binding.actorId) fail();
  if (!hash(value.sha256) || value.sha256 !== binding.expectedHash) fail('HASH_MISMATCH');
}

function decodeBase64(encoded, limit) {
  if (typeof encoded !== 'string' || !encoded.length || encoded.length % 4 !== 0
    || encoded.length > 4 * Math.ceil(limit / 3) || /[^A-Za-z0-9+/=]/.test(encoded)) fail();
  const padding = encoded.indexOf('=');
  if (padding !== -1 && (padding < encoded.length - 2 || !/^={1,2}$/.test(encoded.slice(padding)))) fail();
  let binary;
  try { binary = atob(encoded); } catch { fail(); }
  if (!binary.length || binary.length > limit || btoa(binary) !== encoded) fail();
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

async function verifyHash(bytes, expected) {
  if (!hash(expected)) fail('HASH_MISMATCH');
  const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  const actualHash = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
  if (actualHash !== expected) fail('HASH_MISMATCH');
}

async function verifiedOriginal(value, binding) {
  verifyBinding(value, binding);
  const xml = value.media_type === 'application/xml' || value.media_type === 'text/xml';
  if (!xml && value.media_type !== 'application/pdf') fail();
  const limit = xml ? MAX_XML_BYTES : MAX_BYTES;
  if (!positiveId(value.size_bytes) || value.size_bytes > limit) fail('SIZE_LIMIT');
  const bytes = decodeBase64(value.content_base64, limit);
  if (bytes.length !== value.size_bytes) fail();
  await verifyHash(bytes, binding.expectedHash);
  if (xml) {
    let content;
    try { content = new TextDecoder('utf-8', {fatal: true}).decode(bytes); } catch { fail(); }
    return {kind: 'xml', content};
  }
  if (String.fromCharCode(...bytes.slice(0, 5)) !== '%PDF-') fail();
  return {kind: 'pdf', bytes};
}

async function verifiedPage(value, binding, requestedPage, knownCount, originalSize) {
  verifyBinding(value, binding);
  if (value.page_number !== requestedPage || !positiveId(value.page_count) || value.page_count > 200
    || requestedPage > value.page_count || (knownCount !== null && value.page_count !== knownCount)) fail();
  if (value.media_type !== 'image/png' || value.size_bytes !== originalSize
    || !positiveId(value.image_size_bytes) || value.image_size_bytes > MAX_IMAGE_BYTES) fail();
  const bytes = decodeBase64(value.image_base64, MAX_IMAGE_BYTES);
  if (bytes.length !== value.image_size_bytes) fail();
  if (bytes.length < 33 || ![137, 80, 78, 71, 13, 10, 26, 10].every((byte, index) => bytes[index] === byte)) fail();
  const uint32 = offset => bytes[offset] * 16777216 + bytes[offset + 1] * 65536 + bytes[offset + 2] * 256 + bytes[offset + 3];
  if (uint32(8) !== 13 || String.fromCharCode(...bytes.slice(12, 16)) !== 'IHDR') fail();
  const width = uint32(16), height = uint32(20);
  if (!width || !height || width * height > 8000000) fail();
  await verifyHash(bytes, value.image_sha256);
  return {bytes, pageCount: value.page_count};
}

function errorText(error) {
  if (error?.status === 404) return 'TODO: originalas nesusietas arba nepatvirtintas.';
  if (error?.status === 503 && ['original_storage_root_unavailable','original_scan_registry_unavailable'].includes(error.detail)) return 'TODO: šioje aplinkoje originalų saugykla arba failų patikros registras dar neprijungtas.';
  if (error?.status === 423) return 'Originalas dar nepatvirtintas saugumo patikra. Peržiūra neprieinama.';
  if (error?.status === 409 || error?.message === 'HASH_MISMATCH') return 'Originalo SHA256 nesutampa. Failas nerodomas.';
  if (error?.message === 'SIZE_LIMIT') return 'Originalas viršija peržiūros dydžio ribą (PDF 8 MiB, XML 2 MiB).';
  return 'Nepavyko patikimai patvirtinti originalo. Failas nerodomas.';
}

const buttonStyle = {background: '#eef4fa', color: '#17324f', border: '1px solid #b8c9db', borderRadius: 4, padding: '7px 12px', cursor: 'pointer'};

export default function EmArchiveOriginal({recordId, messageId, session, expectedHash}) {
  const clientId = session?.client_id, actorId = session?.id;
  const valid = [recordId, messageId, clientId, actorId].every(positiveId) && hash(expectedHash);
  const scope = valid ? JSON.stringify([recordId, messageId, clientId, actorId, expectedHash]) : 'invalid';
  const latestScope = useRef(scope);
  latestScope.current = scope;
  const resources = useRef({generation: 0, controller: null, url: null, imageUrl: null, pageController: null, pageGeneration: 0, pageBusy: false});
  const [state, setState] = useState(null);

  const release = () => {
    const current = resources.current;
    current.generation++;
    current.controller?.abort();
    current.controller = null;
    current.pageGeneration++;
    current.pageController?.abort();
    current.pageController = null;
    current.pageBusy = false;
    if (current.url) URL.revokeObjectURL(current.url);
    if (current.imageUrl) URL.revokeObjectURL(current.imageUrl);
    current.url = null;
    current.imageUrl = null;
  };
  useEffect(() => {
    setState(null);
    return release;
  }, [scope]);

  const close = () => { release(); setState(null); };
  const loadPage = async (pageNumber, pdf) => {
    const active = resources.current;
    if (!valid || latestScope.current !== scope || pdf.scope !== scope || active.url !== pdf.url || active.pageBusy
      || !positiveId(pageNumber) || pageNumber > (pdf.pageCount ?? 200)) return;
    active.pageController?.abort();
    if (active.imageUrl) URL.revokeObjectURL(active.imageUrl);
    active.imageUrl = null;
    active.pageBusy = true;
    const controller = new AbortController(), generation = active.generation, pageGeneration = ++active.pageGeneration;
    active.pageController = controller;
    const current = () => !controller.signal.aborted && resources.current.generation === generation
      && resources.current.pageGeneration === pageGeneration && latestScope.current === scope;
    const pending = {...pdf, imageUrl: null, pageNumber, pageStatus: 'loading', pageError: null};
    setState(pending);
    try {
      const response = await api('/api/v1/admin/em_journal/' + recordId + '/archive_messages/' + messageId + '/original/pages/' + pageNumber, {signal: controller.signal});
      if (!current()) return;
      const page = await verifiedPage(response, {recordId, messageId, clientId, actorId, expectedHash}, pageNumber, pdf.pageCount, pdf.originalSize);
      if (!current()) return;
      const imageUrl = URL.createObjectURL(new Blob([page.bytes], {type: 'image/png'}));
      active.imageUrl = imageUrl;
      setState({...pending, pageStatus: 'ready', pageCount: page.pageCount, imageUrl});
    } catch (error) {
      if (current()) setState({...pending, pageStatus: 'error', pageError: error?.status === 409 || error?.message === 'HASH_MISMATCH'
        ? 'Puslapio SHA256 nesutampa. Vaizdas nerodomas.' : 'TODO: puslapio peržiūra šiuo metu neprieinama. Galite atsisiųsti patikrintą PDF originalą.'});
    } finally {
      if (current()) active.pageBusy = false;
    }
  };
  const open = async () => {
    if (!valid || latestScope.current !== scope) return;
    release();
    const controller = new AbortController();
    const generation = resources.current.generation;
    resources.current.controller = controller;
    const current = () => !controller.signal.aborted && resources.current.generation === generation && latestScope.current === scope;
    setState({scope, status: 'loading'});
    try {
      const response = await api('/api/v1/admin/em_journal/' + recordId + '/archive_messages/' + messageId + '/original', {signal: controller.signal});
      if (!current()) return;
      const original = await verifiedOriginal(response, {recordId, messageId, clientId, actorId, expectedHash});
      if (!current()) return;
      if (original.kind === 'pdf') {
        const url = URL.createObjectURL(new Blob([original.bytes], {type: 'application/pdf'}));
        resources.current.url = url;
        const pdf = {scope, status: 'ready', kind: 'pdf', url, pageCount: null, originalSize: original.bytes.length};
        setState(pdf);
        await loadPage(1, pdf);
      } else {
        setState({scope, status: 'ready', kind: 'xml', content: original.content});
      }
    } catch (error) {
      if (current()) setState({scope, status: 'error', error: errorText(error)});
    }
  };

  // Scope gating hides the former actor's content even before effect cleanup runs.
  const shown = valid && state?.scope === scope ? state : null;
  return <section className="em-archive-original" aria-label="Archyvo originalas" style={{background: '#fff', color: '#172b43', marginTop: 12}}>
    <div style={{display: 'flex', gap: 8, flexWrap: 'wrap'}}>
      <button type="button" style={buttonStyle} disabled={!valid || shown?.status === 'loading'} onClick={open}>Atverti originalą</button>
      {shown && <button type="button" style={buttonStyle} onClick={close}>Užverti originalą</button>}
    </div>
    {!valid && <p>TODO: originalas nesusietas arba nepatvirtintas.</p>}
    {shown?.status === 'loading' && <p role="status">Tikrinamas originalas…</p>}
    {shown?.status === 'error' && <p role="alert">{shown.error}</p>}
    {shown?.status === 'ready' && shown.kind === 'xml' && <pre aria-label="Originalus XML" style={{whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxHeight: 560, overflow: 'auto', background: '#f5f8fb', padding: 12}}>{shown.content}</pre>}
    {shown?.status === 'ready' && shown.kind === 'pdf' && <div>
      <p><a href={shown.url} download={'archyvo-pranesimas-' + messageId + '.pdf'}>Atsisiųsti PDF originalą</a></p>
      <div role="group" aria-label="PDF puslapiai" style={{display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap'}}>
        <button type="button" style={buttonStyle} disabled={shown.pageStatus === 'loading' || !shown.pageCount || shown.pageNumber <= 1} onClick={() => loadPage(shown.pageNumber - 1, shown)}>Ankstesnis puslapis</button>
        <span>{shown.pageCount ? 'Puslapis ' + shown.pageNumber + ' iš ' + shown.pageCount : 'Puslapis 1'}</span>
        <button type="button" style={buttonStyle} disabled={shown.pageStatus === 'loading' || !shown.pageCount || shown.pageNumber >= shown.pageCount} onClick={() => loadPage(shown.pageNumber + 1, shown)}>Kitas puslapis</button>
      </div>
      {shown.pageStatus === 'loading' && <p role="status">Tikrinamas puslapio vaizdas…</p>}
      {shown.pageStatus === 'error' && <div><p role="alert">{shown.pageError}</p><button type="button" style={buttonStyle} onClick={() => loadPage(shown.pageNumber, shown)}>Kartoti puslapio peržiūrą</button></div>}
      {shown.pageStatus === 'ready' && <img src={shown.imageUrl} alt={'Originalaus PDF puslapis ' + shown.pageNumber + ' iš ' + shown.pageCount} style={{display: 'block', maxWidth: '100%', height: 'auto', border: '1px solid #ccd7e2', marginTop: 10}} />}
    </div>}
  </section>;
}
