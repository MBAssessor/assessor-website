import React from 'react';

export function validMassFreshness(value) {
  const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  return object(value) && value.contract_version === 1 && value.scope === 'mass_history_sources_and_structural_correspondence' &&
    typeof value.state === 'string' && ['not_applicable','current','stale','unavailable'].includes(value.state) &&
    value.business_rules_checked === false && value.ready_for_submission === false && value.handoff_available === false &&
    Number.isInteger(value.applies) && value.applies >= 0 && value.applies <= 101 &&
    Array.isArray(value.reasons) && value.reasons.every(r => typeof r === 'string') &&
    Array.isArray(value.items) && value.items.length <= 2020 && value.items.every(item => object(item) &&
      Number.isInteger(item.goods_item_number) && item.goods_item_number > 0 && item.goods_item_number <= 99999 &&
      typeof item.field === 'string' && ['net_weight','gross_weight'].includes(item.field) &&
      Number.isInteger(item.document_id) && item.document_id > 0 &&
      typeof item.source_literal === 'string' && typeof item.saved_literal === 'string' &&
      ['current','stale'].includes(item.state) && Array.isArray(item.reasons) && item.reasons.every(r => typeof r === 'string')) &&
    (value.state !== 'not_applicable' || (value.items.length === 0 && value.applies === 0));
}

export default function PreparationMassFreshness({value}) {
  if (value === undefined) return null;
  if (!validMassFreshness(value)) return <p role="alert">Masių kilmės patikros atsakymas nepatikrintas. Atnaujinkite patikrą.</p>;
  return <section aria-label="Išsaugotų masių kilmės aktualumas" style={{maxWidth:900,overflowWrap:'anywhere'}}>
    <h5>Išsaugotų masių kilmės aktualumas</h5>
    <p>{value.state === 'current' ? 'Masių šaltiniai ir išsaugotas istorinis susiejimas sutampa.' :
      value.state === 'stale' ? 'Masių šaltiniai arba istorinis prekės susiejimas pasikeitė. Reikia naujos peržiūros.' :
      value.state === 'unavailable' ? 'Masių kilmės įrodymų patikrinti nepavyko. Ši spraga blokuoja patvirtinimą.' :
      'Automatinio masių perkėlimo įrodymų nėra. Ranka įrašytų masių ši patikra nepatvirtina.'}</p>
    {value.items.length ? <table style={{width:760,maxWidth:'100%',tableLayout:'fixed'}}><thead><tr>
      <th>Prekė</th><th>Masė</th><th>Originalas</th><th>Išsaugota</th><th>Šaltinis</th><th>Aktualumas</th>
    </tr></thead><tbody>{value.items.map((item,index) => <tr key={`${item.goods_item_number}:${item.field}:${index}`}>
      <td>{item.goods_item_number}</td><td>{item.field === 'net_weight' ? 'Neto' : 'Bruto'}</td>
      <td>{item.source_literal}</td><td>{item.saved_literal}</td><td>Dokumentas {item.document_id}</td>
      <td>{item.state === 'current' ? 'Sutampa' : 'Reikia peržiūros'}</td></tr>)}</tbody></table> : null}
    <p>Šaltinio ir istorijos sutapimas nepatvirtina vieneto, pakuočių, prekės atitikties ar visos deklaracijos teisingumo.</p>
  </section>;
}
