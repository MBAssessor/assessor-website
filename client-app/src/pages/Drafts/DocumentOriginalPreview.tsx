import React, { useEffect, useRef, useState } from 'react';

// Rendered authorized original, independent of a native browser PDF plug-in.
export default function DocumentOriginalPreview({ documentId, sha256, start, end }) {
  const [page, setPage] = useState(start), [rotation, setRotation] = useState(0), [zoom, setZoom] = useState(1);
  const [failed, setFailed] = useState(false), [loaded, setLoaded] = useState(false), [attempt, setAttempt] = useState(0);
  const [size, setSize] = useState({ width: 0, height: 0 }), [width, setWidth] = useState(400);
  const surface = useRef<HTMLDivElement>(null);
  const src = `/api/admin/draft_documents/${documentId}/register_original/page/${page}?expected_sha256=${sha256}&attempt=${attempt}`;
  useEffect(() => { setLoaded(false); setFailed(false); }, [src]);
  useEffect(() => {
    const observer = new ResizeObserver(entries => setWidth(Math.max(1, entries[0].contentRect.width)));
    if (surface.current) observer.observe(surface.current);
    return () => observer.disconnect();
  }, []);
  const odd = rotation % 180 !== 0;
  const scale = size.width && size.height ? Math.min(width / (odd ? size.height : size.width), 600 / (odd ? size.width : size.height)) * zoom : 1;
  const imageWidth = size.width * scale, imageHeight = size.height * scale;
  const boundsWidth = odd ? imageHeight : imageWidth, boundsHeight = odd ? imageWidth : imageHeight;
  return <section aria-label="PDF originalo puslapio peržiūra">
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', margin: '12px 0' }}>
      <button type="button" disabled={page <= start} onClick={() => setPage(value => value - 1)}>Ankstesnis puslapis</button>
      <strong aria-live="polite">Originalo {page} puslapis · dokumentas {start}–{end}</strong>
      <button type="button" disabled={page >= end} onClick={() => setPage(value => value + 1)}>Kitas puslapis</button>
      <button type="button" onClick={() => setRotation(value => (value + 90) % 360)}>Pasukti 90°</button>
      <label>Mastelis <select value={zoom} onChange={event => setZoom(Number(event.target.value))}>
        <option value={1}>Talpinti</option><option value={1.5}>150 %</option><option value={2}>200 %</option><option value={3}>300 %</option>
      </select></label>
    </div>
    {!loaded && !failed && <p role="status">Įkeliamas originalo puslapis…</p>}
    {failed && <div role="alert"><p>Originalo puslapio parodyti nepavyko. Patikrinkite seansą ir originalo aktualumą; OCR jo nepakeičia.</p>
      <button type="button" onClick={() => setAttempt(value => value + 1)}>Kartoti puslapio įkėlimą</button></div>}
    <div ref={surface} style={{ overflow: 'auto', maxHeight: '65vh', border: '1px solid var(--wa-border, #9aa8b1)', background: '#fff' }}>
      <div style={{ position: 'relative', width: Math.max(width, boundsWidth), height: Math.max(loaded ? 1 : 100, boundsHeight) }}>
        <img key={src} src={src} alt={`PDF originalas, ${page} puslapis`} onLoad={event => { setSize({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight }); setLoaded(true); setFailed(false); }}
          onError={() => { setFailed(true); setLoaded(false); }}
          style={{ visibility: loaded && !failed ? 'visible' : 'hidden', position: 'absolute', left: '50%', top: '50%', width: imageWidth || '100%', height: imageHeight || 'auto', maxWidth: 'none', transform: `translate(-50%, -50%) rotate(${rotation}deg)` }} />
      </div>
    </div>
  </section>;
}
