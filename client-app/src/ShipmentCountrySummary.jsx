import React from 'react';
const labels={country_export:'15a · Eksporto šalis',country_destination:'17a · Paskirties šalis'};
const names={LT:'Lietuva',UZ:'Uzbekistanas'};
export default function ShipmentCountrySummary({report}){
 if(!report)return null;
 return <section aria-label="Automatiškai atrinktos siuntos šalys">
  <h4>Šalys iš transporto dokumento</h4>
  {report.status==='proposed'?<table><thead><tr><th>Laukas</th><th>Pasiūlyta reikšmė</th><th>Šaltinis</th></tr></thead><tbody>
   {report.fields.map(f=><tr key={f.field}><td>{labels[f.field]||'Šalis'}</td><td>{f.value}{names[f.value]?' — '+names[f.value]:''}</td><td>CMR · dokumentas #{f.source.document_id} · {f.source.page} psl.<details><summary>Rasta dokumente</summary><p style={{whiteSpace:'pre-wrap'}}>{f.source.quote}</p></details></td></tr>)}
  </tbody></table>:<p role="status">TODO — šalių ryšys su pakrovimo ar iškrovimo vieta nepatvirtintas. Patikrinkite šaltinį ir esamas reikšmes.</p>}
  {report.todo?.length>0&&<p>Dalies šalių atranka dar nepatvirtinta. Nežinomos reikšmės neįrašytos.</p>}
  <p>Siūlomos šalys susietos su CMR vietos laukais. Išsaugoma per bendrą deklaracijos pildymo ir šaltinių patikros grandinę.</p>
 </section>;
}
