import React from 'react';
import {calculateTemplateTotals} from './templateTotals.js';
const status={match:'Sutampa',different:'Nesutampa',incomplete:'Trūksta tinkamų reikšmių',no_total:'Bendras laukas nenurodytas',ambiguous:'Keli bendri laukai — reikia peržiūros',invalid_total:'Bendra reikšmė netinkama'};
export default function TemplateTotals({tree,values={},operations=[],onApply}){
  const t=calculateTemplateTotals(tree,values,operations);
  function row(label,s,unit='',apply=false){return <tr key={label}>
    <th scope="row" style={{textAlign:'left',padding:8}}>{label}</th><td style={{padding:8}}>{s.value??'Neskaičiuojama'} {s.value!==null?unit:''}</td>
    <td style={{padding:8}}>{s.declared??'—'}</td><td style={{padding:8}}>
      {s.state?status[s.state]:s.complete?'Suma iš prekių':'Trūksta tinkamų reikšmių'}
      {s.issues.length>0&&<details><summary>Patikros pastabos ({s.issues.length})</summary><ul>{s.issues.map((v,i)=><li key={i}>{v}</li>)}</ul></details>}
      {apply&&onApply&&s.complete&&s.targetPath&&s.state!=='match'&&<button onClick={()=>onApply(s.targetPath,s.value)}>Įrašyti apskaičiuotą bruto svorį</button>}
    </td></tr>;}
  return <section aria-label="Sumų ir svorių patikra" style={{border:'1px solid #64748b',padding:12,margin:'16px 0'}}>
    <h4>Sumų ir svorių patikra</h4><p>Prekių eilučių po planuojamų pakeitimų: <strong>{t.count}</strong>. Skaičiuojama iš šio juodraščio reikšmių, įskaitant kopijas ir pašalinimus.</p>
    <div style={{overflowX:'auto'}}><table style={{width:'100%',borderCollapse:'collapse'}}><thead><tr><th>Rodiklis</th><th>Prekių suma</th><th>Įrašyta bendra reikšmė</th><th>Patikra</th></tr></thead><tbody>
      {t.shipments.flatMap(s=>[row(`Siunta ${s.number}: bruto`,s.gross,'kg',true),row(`Siunta ${s.number}: neto`,s.net,'kg'),row(`Siunta ${s.number}: statistinė vertė`,s.statistical)])}
      {row('Sąskaitos suma',t.invoice,t.currency||'')}
    </tbody></table></div>
    <p>Statistinė vertė nėra sąskaitos suma. Pakuotės ir skirtingų matavimo vienetų kiekiai nesumuojami. Tai aritmetinė patikra; muitinės taisyklių atitiktis dar nepatvirtinta.</p>
    {onApply&&<p>Mygtukas pakeičia juodraščio lauką. Pakeitimas patvirtinamas tik paspaudus „Išsaugoti pakeitimus“.</p>}
  </section>;
}
