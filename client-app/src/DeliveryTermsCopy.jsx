import React,{useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {apiPost} from './api';
import {fieldContext} from './FieldCodeChoices';
import {prepareDeliveryTermsCopy} from './deliveryTermsCopy.js';

// Explicit L20 action on the existing EX draft group; the form owns the atomic tree update.
export default function DeliveryTermsCopy({tree,spec,context,readOnly,busy,onApply}){
 const [pending,setPending]=useState(null),[loading,setLoading]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const live=useRef(null);live.current={tree,spec,context,readOnly,busy};
 const active=useRef(true);
 React.useEffect(()=>{active.current=true;return()=>{active.current=false}},[]);
 const same=s=>active.current&&live.current.tree===s.tree&&live.current.spec===s.spec&&live.current.context===s.context&&!live.current.readOnly&&!live.current.busy;
 const shipment=tree?.children?.filter(n=>n.tag==='GoodsShipment');
 if(readOnly||spec?.id!=='ex-ie515-3.10'||spec?.mode!=='new_declaration'||shipment?.length!==1||shipment[0].children.filter(n=>n.tag==='DeliveryTerms').length!==1)return null;
 function apply(item){
  if(!same(item)){setError('Blankas pasikeitė. Pasirinkite kopijavimo šaltinį iš naujo.');setPending(null);return}
  const result=onApply(item.proposal,item.context,item.countryCodes);
  if(!result.ok){setError(result.error);setPending(null);return}
  setPending(null);setError('');setNotice(result.changed?'Vieta ir šalis nukopijuotos į neišsaugotą blanką.':'Vieta ir šalis jau sutampa.');
 }
 async function request(source){
  if(readOnly||busy||loading)return;
  setError('');setNotice('');
  const snapshot={tree,spec,context};
  const party=source==='exporter'?tree.children.find(n=>n.tag==='Exporter'):shipment[0].children.find(n=>n.tag==='Consignment')?.children.find(n=>n.tag==='Consignee');
  const country=party?.children?.find(n=>n.tag==='Address')?.children?.find(n=>n.tag==='country')?.text;
  const preliminary=prepareDeliveryTermsCopy(tree,spec,source,{readOnly,busy,countryCodes:typeof country==='string'?[country]:[]});
  if(!preliminary.ok){setError(preliminary.error);return}
  const countryField=spec.tree.children.find(n=>n.tag==='GoodsShipment')?.children.find(n=>n.tag==='DeliveryTerms')?.children.find(n=>n.tag==='country');
  setLoading(true);
  try{
   let offset=0,found=false;
   do{
    const choices=await apiPost('/api/reference-data/field-choices',{profile_id:spec.id,path:countryField.path,...fieldContext(tree,null),q:country,offset});
    if(!same(snapshot))throw Error('Blankas pasikeitė. Pasirinkite kopijavimo šaltinį iš naujo.');
    if(!choices.available||choices.list_id!=='419COM'||choices.field?.path!==countryField.path)throw Error('Šalies nepavyko patikrinti šio lauko žinyne.');
    found=choices.items.some(item=>item.code===country);
    if(found||!choices.has_more)break;
    offset+=50;
    if(offset>600000)throw Error('Šalies nepavyko patikrinti šio lauko žinyne.');
   }while(true);
   const countryCodes=found?[country]:[];
   const proposal=prepareDeliveryTermsCopy(tree,spec,source,{readOnly,busy,countryCodes});
   if(!proposal.ok)throw Error(proposal.error);
   const item={...snapshot,proposal,countryCodes};
   if(proposal.requiresConfirmation)setPending(item);else apply(item);
  }catch(e){if(active.current)setError(e.message)}finally{if(active.current)setLoading(false)}
 }
 return <div className="delivery-terms-copy" aria-label="Pristatymo vietos kopijavimas">
  <button type="button" disabled={busy||loading||Boolean(pending)} onClick={()=>request('exporter')}>Iš eksportuotojo</button>{' '}
  <button type="button" disabled={busy||loading||Boolean(pending)} onClick={()=>request('consignee')}>Iš gavėjo</button>
  {loading&&<p role="status">Tikrinama šalis…</p>}{notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
  {pending&&<FieldDialog title="Pakeisti pristatymo vietą ir šalį?" closeLabel="Atšaukti kopijavimą" onClose={()=>setPending(null)}>
   <p>Šaltinis: {pending.proposal.source==='exporter'?'Eksportuotojas':'Gavėjas'}. Bus pakeistos parodytos pristatymo reikšmės.</p>
   <table><thead><tr><th>Laukas</th><th>Dabar</th><th>Bus įrašyta</th></tr></thead><tbody>{[['location','Vieta'],['country','Šalis']].map(([key,label])=><tr key={key}><td>{label}</td><td>{pending.proposal.changes[key].from||'Neužpildyta'}</td><td>{pending.proposal.changes[key].to}</td></tr>)}</tbody></table>
   <p>INCOTERMS, UN/LOCODE ir kiti laukai nekeičiami. Juodraštį išsaugosite atskirai.</p>
   <button type="button" disabled={busy||loading} onClick={()=>apply(pending)}>Pakeisti vietą ir šalį</button>
  </FieldDialog>}
 </div>;
}
