// Existing Order original endpoint; no alternate route or authentication store.
const MAX_ORIGINAL_BYTES = 26 * 1024 * 1024;
const images = new Set(['image/png']);
export function orderOriginalUrl(doc, expectedOrderId) {
  if (!Number.isSafeInteger(expectedOrderId) || expectedOrderId <= 0
      || !Number.isSafeInteger(doc?.id) || doc.id <= 0 || doc.order_id !== expectedOrderId) return null;
  return `/api/documents/${doc.id}/download`;
}
export function orderOriginalPreviewMime(doc) {
  const mime = typeof doc?.mime === 'string' ? doc.mime.toLowerCase().split(';')[0].trim() : '';
  if (mime === 'application/pdf' || (mime === 'application/octet-stream' && /\.pdf$/i.test(doc?.filename_original || ''))) return 'application/pdf';
  return images.has(mime) ? mime : null;
}
export function originalErrorMessage(error) {
  const messages = {
    access: 'Neturite teisės peržiūrėti šio originalo arba seansas baigėsi.',
    missing: 'Šis originalas nepasiekiamas. Atnaujinkite užsakymo dokumentų sąrašą.',
    blocked: 'Originalo patikra neleidžia jo parodyti.',
    source: 'Originalo dydis arba SHA-256 nebeatitinka pasirinkto dokumento.',
    unsupported: 'Šio tipo originalui naudokite atsisiuntimo nuorodą.',
    network: 'Originalo nepavyko gauti. Atsisiuntimo baigtis nepatvirtinta.',
  };
  return Object.hasOwn(messages, error?.code) ? messages[error.code] : messages.network;
}
function fail(code) { const error = new Error('ORDER_ORIGINAL_READ_FAILED'); error.code = code; throw error; }
export async function loadOrderOriginal(doc, expectedOrderId, { signal, fetchImpl = fetch, cryptoImpl = globalThis.crypto } = {}) {
  const url = orderOriginalUrl(doc, expectedOrderId), mime = orderOriginalPreviewMime(doc);
  if (!url || !Number.isSafeInteger(doc?.size) || doc.size <= 0 || doc.size > MAX_ORIGINAL_BYTES
      || typeof doc.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(doc.sha256)) fail('source');
  if (!mime) fail('unsupported');
  const response = await fetchImpl(url, { method: 'GET', credentials: 'include', cache: 'no-store', redirect: 'error', signal });
  async function rejectResponse(code) { try { await response.body?.cancel(); } catch { /* no raw response echo */ } fail(code); }
  if (!response.ok || response.status !== 200) await rejectResponse(response.status === 401 || response.status === 403 ? 'access' : response.status === 404 ? 'missing' : response.status === 423 ? 'blocked' : 'network');
  const declared = response.headers.get('Content-Length');
  if (declared !== null && (!/^[0-9]+$/.test(declared) || Number(declared) !== doc.size)) await rejectResponse('source');
  if (!response.body?.getReader || !cryptoImpl?.subtle) await rejectResponse('unsupported');
  const reader = response.body.getReader(), chunks = []; let size = 0, complete = false;
  try {
    while (true) {
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      const item = await reader.read();
      if (item.done) { complete = true; break; }
      if (!(item.value instanceof Uint8Array)) fail('source');
      size += item.value.byteLength; if (size > doc.size || size > MAX_ORIGINAL_BYTES) fail('source');
      chunks.push(item.value);
    }
  } finally {
    if (!complete) { try { await reader.cancel(); } catch { /* no raw error echo */ } }
    reader.releaseLock();
  }
  if (size !== doc.size) fail('source');
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  const blob = new Blob(chunks, { type: mime });
  if (mime === 'application/pdf' && !new TextDecoder('ascii').decode(await blob.slice(0, 1024).arrayBuffer()).includes('%PDF-')) fail('unsupported');
  const digest = await cryptoImpl.subtle.digest('SHA-256', await blob.arrayBuffer());
  const sha256 = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('');
  if (sha256 !== doc.sha256) fail('source');
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  return { blob, mime, size, sha256 };
}
