import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useWorkWindowActive } from './WorkWindowContext';
import { loadOrderOriginal, orderOriginalUrl, originalErrorMessage } from './orderOriginalFiles.js';

// Reuses the current Order authenticated GET and existing Inbox iframe/image
// preview pattern. No draft-only page endpoint or native storage access.
export default function OrderOriginalPreview({ doc, orderId, onClose }) {
  const [original, setOriginal] = useState(null), [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController(); let active = true, ownedURL = null;
    const timeout = setTimeout(() => controller.abort(), 30000);
    setOriginal(null); setError('');
    loadOrderOriginal(doc, orderId, { signal: controller.signal }).then(value => {
      if (!active || controller.signal.aborted) return;
      ownedURL = URL.createObjectURL(value.blob);
      setOriginal({ ...value, url: ownedURL });
    }).catch(reason => { if (active) setError(originalErrorMessage(reason)); })
      .finally(() => clearTimeout(timeout));
    return () => { active = false; clearTimeout(timeout); controller.abort(); if (ownedURL) URL.revokeObjectURL(ownedURL); };
  }, [doc.id, doc.order_id, doc.sha256, doc.size, doc.mime, doc.filename_original, orderId]);
  const url = orderOriginalUrl(doc, orderId);
  const active = useWorkWindowActive();
  if (!active) return null;
  return createPortal(<div role="dialog" aria-modal="true" aria-label={`4.3. Originalo peržiūra — dokumentas ${doc.id}`}
    onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onClose(); } }}
    style={{ position: 'fixed', inset: 0, zIndex: 1100, background: 'rgba(2,6,23,.7)', display: 'grid', placeItems: 'center', padding: 16, boxSizing: 'border-box' }}>
    <section style={{ width: 'min(1150px,100%)', height: '90vh', maxHeight: 'calc(100dvh - 32px)', minHeight: 0, overflow: 'hidden', boxSizing: 'border-box', background: '#fff', color: '#202a30', borderRadius: 8, display: 'flex', flexDirection: 'column', padding: 12 }}>
      <header style={{ display: 'flex', justifyContent: 'space-between', gap: 16, alignItems: 'center', flexShrink: 0 }}>
        <strong style={{ minWidth: 0, overflowWrap: 'anywhere' }}>4.3. Originalo peržiūra — dokumentas {doc.id}: {doc.filename_original}</strong>
        <button type="button" autoFocus onClick={onClose} style={{ flexShrink: 0 }}>Uždaryti originalo peržiūrą</button>
      </header>
      <div style={{ flex: 1, minHeight: 0, overflow: 'auto', display: 'flex', flexDirection: 'column' }}>
      {!original && !error && <p role="status">Gaunamas ir tikrinamas pasirinktas originalas…</p>}
      {error && <p role="alert">{error}</p>}
      {original && <>
        <p role="status" style={{ overflowWrap: 'anywhere' }}>Originalo baitai gauti: {original.size} B. SHA-256 sutampa: {original.sha256}. Tai ne failo išsaugojimo kompiuteryje patvirtinimas.</p>
        <div style={{ flex: 1, minHeight: 0, overflow: 'auto' }}>
          {original.mime === 'application/pdf'
            ? <iframe title={`Dokumento ${doc.id} PDF originalas`} src={original.url} referrerPolicy="no-referrer" style={{ width: '100%', height: '100%', border: '1px solid #aeb8bf' }} onError={() => setError('Naršyklė PDF originalo neparodė. Naudokite atsisiuntimo nuorodą.')} />
            : <img src={original.url} alt={`Dokumento ${doc.id} originalas`} style={{ maxWidth: '100%', height: 'auto' }} onError={() => setError('Naršyklė originalo neparodė. Naudokite atsisiuntimo nuorodą.')} />}
        </div>
      </>}
      </div>
      {url && <p style={{ flexShrink: 0, margin: '8px 0 0' }}><a href={url} download={doc.filename_original}>4.2. Atsisiųsti originalą — dokumentas {doc.id}</a></p>}
    </section>
  </div>, document.body);
}
