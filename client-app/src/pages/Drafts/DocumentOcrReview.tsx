import React from 'react';
import { documentOcrReview } from '../../documentOcrReview.js';

export default function DocumentOcrReview({ document }) {
  const review = documentOcrReview(document);
  if (!review) return null;
  return <details style={{ marginTop: 10, minWidth: 240, maxWidth: 720,
    border: '1px solid #64748b', borderRadius: 6, background: '#fff', color: '#202a30' }}>
    <summary style={{ cursor: 'pointer', padding: '10px 12px', fontWeight: 700 }}>
      Rodyti nuskaitytą tekstą ({review.pages.length} psl.)
    </summary>
    <div style={{ padding: '0 12px 12px' }}>
      <p style={{ background: '#fef3c7', color: '#854d0e', padding: 10, borderRadius: 4 }}>
        Nepatvirtintas tekstas žmogaus peržiūrai. Jis neperkeltas į deklaraciją.
        Atpažinimo klaidas, numerius ir sumas patikrinkite pagal originalą.
      </p>
      {!review.complete ? <p style={{ fontWeight: 700, color: '#854d0e' }}>
        Nuskaitymas nepilnas: dalies teksto arba puslapių trūksta. Peržiūrėkite originalą.
      </p> : null}
      {review.pages.map(page => <section key={page.number} aria-label={`Nuskaitytas ${page.number} puslapis`}
        style={{ borderTop: '1px solid #c3ccd2', marginTop: 12, paddingTop: 10 }}>
        <h4 style={{ margin: '0 0 6px' }}>Puslapis {page.number}</h4>
        <p style={{ margin: '0 0 8px', color: '#26343c' }}>
          {page.method === 'pdf_text' ? 'Tekstas iš PDF' : 'Tekstas atpažintas iš vaizdo'}
          {page.confidence !== null ? ` · Vidutinis OCR įvertis: ${page.confidence}/100` : ''}
          {page.minimumConfidence !== null ? ` · Mažiausias: ${page.minimumConfidence}/100` : ''}
        </p>
        {page.uncertain ? <p style={{ color: '#854d0e', fontWeight: 700 }}>
          Atpažinimas nepatikimas — būtina patikrinti pagal originalą.
        </p> : null}
        {page.available ? <pre tabIndex={0} aria-label={`Nepatvirtintas ${page.number} puslapio tekstas`}
          style={{ margin: 0, padding: 10, maxHeight: 360, overflow: 'auto', whiteSpace: 'pre-wrap',
            overflowWrap: 'anywhere', fontFamily: 'inherit', fontSize: 14, lineHeight: 1.5,
            background: '#f2f5f7', color: '#202a30' }}>{page.text}</pre>
          : <p style={{ color: '#854d0e' }}>Šio puslapio tekstas neatpažintas. Skaitykite originalą.</p>}
      </section>)}
    </div>
  </details>;
}
