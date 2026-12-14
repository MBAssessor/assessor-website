import React,{useEffect,useRef,useState} from 'react';
import {apiGet} from './api';
const labels={Declaration:'Deklaracija',GoodsShipment:'Siunta',GoodsItem:'Prekė',Consignment:'Krovinys',Declarant:'Deklarantas',Representative:'Atstovas',
 grossMass:'Bruto svoris',netMass:'Neto svoris',descriptionOfGoods:'Prekės aprašymas',statisticalValue:'Statistinė vertė',
 totalAmountInvoiced:'Bendra sąskaitos suma',itemAmountInvoiced:'Prekės sąskaitos suma',invoiceCurrency:'Valiuta',name:'Pavadinimas',identificationNumber:'EORI / identifikavimo numeris',
 Packaging:'Pakuotė',numberOfPackages:'Pakuočių skaičius',CommodityCode:'Prekės kodas',goodsItemNumber:'Prekės numeris'};
const display=value=>value===null||value===undefined||value===''?'Nenurodyta':String(value);
export default function TemplateHistory({recordId,revision}){
 const [items,setItems]=useState([]),[next,setNext]=useState(null),[busy,setBusy]=useState(true),[error,setError]=useState('');
 const generation=useRef(0);
 async function load(cursor=null,token=generation.current){
  setBusy(true);setError('');
  try{const out=await apiGet(`/api/record-templates/${recordId}/history?limit=20${cursor?`&before_id=${cursor}`:''}`);
   if(token!==generation.current)return;
   setItems(old=>cursor?[...old,...out.items]:out.items);setNext(out.next_before_id);
  }catch(e){if(token===generation.current)setError(e.message)}finally{if(token===generation.current)setBusy(false)}
 }
 useEffect(()=>{const token=++generation.current;setItems([]);setNext(null);load(null,token);return()=>{generation.current++}},[recordId,revision]);
 return <section aria-label="Juodraščio pakeitimų istorija" style={{border:'1px solid #64748b',padding:14,borderRadius:8,marginBottom:20}}>
  <h3>Juodraščio pakeitimų istorija</h3><p>Rodomi XML pavyzdžio kopijos sukūrimo ir redaktoriuje išsaugoti pakeitimai. Kitais būdais sukurtos duomenų versijos pateikiamos žemiau esančiame versijų sąraše.</p>
  <button disabled={busy} onClick={()=>load()}>Atnaujinti istoriją</button>
  {error&&<p role="alert">Nepavyko gauti istorijos: {error}</p>}{busy&&<p role="status">Įkeliama istorija…</p>}
  {!busy&&!error&&!items.length&&<p>Šio juodraščio redaktoriaus pakeitimų istorijos dar nėra.</p>}
  {items.map(item=><article key={item.id} style={{borderTop:'1px solid #475569',padding:'16px 0',marginTop:12}}>
    <h4 style={{margin:'0 0 8px'}}>Versija {item.version_no??'—'} · {item.event==='record.created_from_template'?'Sukurta pagal pavyzdį':'Išsaugoti pakeitimai'}</h4>
    <p>{new Date(item.created_at).toLocaleString('lt-LT')} · {item.user_email||`Naudotojas #${item.user_id??'nežinomas'}`}</p>
    {item.reason&&<p><strong>Priežastis:</strong> {item.reason}</p>}{item.source_name&&<p><strong>Pavyzdys:</strong> {item.source_name}</p>}
    {item.goods_operations.length>0&&<ul>{item.goods_operations.map((op,i)=><li key={i}>{op.action==='copy'?'Nukopijuota':'Pašalinta'} prekės eilutė {op.number||''}{op.description?`: ${op.description}`:''}. {op.action==='copy'?'Kopija pridėta siuntos prekių sąrašo pabaigoje.':'Ankstesnė versija išsaugota.'}</li>)}</ul>}
    {item.changes.length>0&&<details><summary>Laukų pakeitimai ({item.changes.length})</summary><div style={{overflow:'auto',maxHeight:420}}>
      <table style={{width:'100%',borderCollapse:'collapse'}}><thead><tr><th>Laukas</th><th>Buvo</th><th>Tapo</th></tr></thead><tbody>
       {item.changes.map((c,i)=><tr key={i}><th scope="row" style={{padding:8,textAlign:'left',verticalAlign:'top'}}>{(c.field||'Laukas').split('/').map(x=>labels[x]||x).join(' → ')}<small style={{display:'block',fontWeight:400}}>Lauko vieta ankstesnėje versijoje: {(c.path||[]).map(x=>x+1).join(' / ')}</small></th>
        <td style={{padding:8,whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{display(c.before)}</td><td style={{padding:8,whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{display(c.after)}</td></tr>)}
      </tbody></table></div></details>}
  </article>)}
  {next&&<button disabled={busy} onClick={()=>load(next)}>Rodyti ankstesnius pakeitimus</button>}
 </section>;
}
