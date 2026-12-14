import React,{useEffect,useState} from 'react';
import {apiGet} from './api';
import CustomsForm from './CustomsForm';

export default function CustomsMessages({recordId,onSaved}){
 const [data,setData]=useState(null),[catalog,setCatalog]=useState([]),[chosen,setChosen]=useState(''),[opened,setOpened]=useState(''),[error,setError]=useState(''),[selected,setSelected]=useState(null);
 useEffect(()=>{let alive=true;setData(null);setOpened('');setSelected(null);setError('');Promise.all([apiGet(`/api/record-templates/${recordId}/messages`),apiGet('/api/record-templates/forms/catalog')]).then(([d,c])=>{if(alive){setData(d);setCatalog(c.items)}}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[recordId]);
 if(!data)return error?<p role="alert">{error}</p>:null;
 const list=catalog.filter(p=>p.mode==='related_message'&&p.direction==='outgoing'&&(!p.record_type||p.record_type===data.record_type||p.record_type==='TR'&&data.record_type==='TIR'));
 return <details style={{border:'1px solid #475569',padding:16,marginTop:16}}><summary>Susijusių muitinės pranešimų juodraščiai ({data.items.length})</summary>
 <p>Susieta deklaracija: LRN <strong>{data.lrn}</strong> · MRN <strong>{data.mrn||'Dar nesuteiktas'}</strong>. Naujas LRN pranešimui neskiriamas.</p>
 {data.can_prepare&&data.dataset_id&&!opened&&<><label>Pranešimo tipas<select value={chosen} onChange={e=>setChosen(e.target.value)} style={{maxWidth:'100%'}}><option value="">Pasirinkite</option>{list.map(p=><option key={p.id} value={p.id}>{p.message} · {p.label}</option>)}</select></label><button disabled={!chosen} onClick={()=>{setSelected(null);setOpened(chosen)}}>Pildyti pranešimą</button></>}
 {!data.dataset_id&&<p>Pirmiausia išsaugokite deklaracijos duomenų versiją.</p>}
 {opened&&<CustomsForm key={opened+data.dataset_id} profileId={opened} recordId={recordId} baseDatasetId={data.dataset_id} messageMode onCancel={()=>setOpened('')} onSaved={async d=>{setData(d);setOpened('');await onSaved?.()}}/>}
 {data.items.map(item=><p key={item.request_id}><button onClick={()=>{setSelected(item);setOpened('')}}>{item.message} · {new Date(item.created_at).toLocaleString('lt-LT')} · Juodraštis</button></p>)}
 {selected&&<CustomsForm key={selected.request_id} profileId={selected.profile_id} initialTree={selected.declaration} readOnly/>}
 <p>Čia rengiami juodraščiai. Pranešimo leidžiamumas konkrečioje muitinės proceso būsenoje ir siuntimas dar netikrinami.</p>
 </details>;
}
