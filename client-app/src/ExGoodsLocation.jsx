import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import {paperField,paperPaths} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {goodsLocationState,planGoodsLocationAuthorization,applyGoodsLocationAuthorization} from './exGoodsLocation';

// The input commits each ordinary edit immediately. A conflicting edit belongs
// to the modal draft; the underlying declaration stays unchanged until Apply.
export default function ExGoodsLocation({ctx}){
 const [pending,setPending]=useState(null),[error,setError]=useState('');
 const path=paperPaths(ctx.spec).consignment+'/LocationOfGoods[1]';
 let state,stateError='';
 try{state=goodsLocationState(ctx.spec,ctx.tree)}catch(e){stateError=e.message;state={authorization:paperField(ctx.spec,ctx.tree,path+'/authorisationNumber[1]').value}}
 const change=value=>{
  if(ctx.readOnly)return;
  try{
   setError('');const plan=planGoodsLocationAuthorization(ctx.spec,ctx.tree,value);
   if(plan.requiresConfirmation)setPending({initial:ctx.tree,value});
   else if(plan.next!==ctx.tree)ctx.onChange(plan.next);
  }catch(e){setError(e.message)}
 };
 let proposal=null,proposalError='';
 if(pending)try{proposal=planGoodsLocationAuthorization(ctx.spec,pending.initial,pending.value)}catch(e){proposalError=e.message}
 const stale=Boolean(pending&&pending.initial!==ctx.tree);
 const apply=()=>{
  if(!pending||ctx.readOnly)return;
  try{
   const next=applyGoodsLocationAuthorization(ctx.spec,pending.initial,pending.value,{confirmSwitch:true});
   const committed=commitSupplementDraft(pending.initial,ctx.tree,next);
   if(committed!==ctx.tree)ctx.onChange(committed);
   setPending(null);setError('');
  }catch(e){setError(e.message)}
 };
 const close=()=>{setPending(null);setError('')};
 return <>
  <div className={'sad-field'+(stateError?' sad-field-error':'')} style={{display:'flex',height:'100%',width:'100%'}}>
   <input aria-label="30 · Prekių buvimo vieta" title={stateError||'30 · Prekių buvimo vietos leidimo numeris; kiti vietos duomenys – mygtuku …'} aria-invalid={Boolean(stateError)} maxLength={35} value={state.authorization} readOnly={ctx.readOnly} onChange={e=>change(e.target.value)} style={{width:'calc(100% - 28px)',flex:'1 1 auto'}}/>
   <button type="button" aria-label="30 · Visi prekių buvimo vietos duomenys" title="30 · Visi prekių buvimo vietos duomenys" onClick={()=>ctx.open(path)} style={{width:28,flex:'0 0 28px'}}>…</button>
  </div>
  {pending&&<FieldDialog portal className="ex-paper-list" title="30 · Prekių buvimo vietos pakeitimas" onClose={close} footer={<><button type="button" disabled={ctx.readOnly||stale||!proposal} onClick={apply}>Pritaikyti pakeitimus</button><button type="button" onClick={close}>Nutraukti</button></>}>
   <p>Pasirinkus kitą vietos nustatymo būdą kai kurie dabartiniai duomenys nebegalės būti naudojami. Patikrinkite jų pakeitimus.</p>
   <label>Prekių buvimo vietos leidimo numeris <input autoFocus aria-label="30 · Naujas vietos leidimo numeris" value={pending.value} readOnly={ctx.readOnly||stale} maxLength={35} onChange={e=>{setPending(current=>({...current,value:e.target.value}));setError('')}} style={{width:'100%',boxSizing:'border-box'}}/></label>
   {proposal&&<p>{proposal.mode==='authorization'?'Vietos tipas C; nustatymo būdas Y – leidimo numeris.':'Vietos tipas A; nustatymo būdas V – pateikimo muitinės įstaiga: '+(proposal.presentationOffice||'neužpildyta')+'.'}</p>}
   {proposal?.incomplete&&<p role="status">Pateikimo muitinės įstaiga neužpildyta. Juodraštyje ji liks tuščia; užpildykite ją MDAS B. arba šiame vietos duomenų lange.</p>}
   {proposal?.conflicts.length>0&&<div style={{maxHeight:'40vh',overflow:'auto'}}><table aria-label="30 laukelio keičiami duomenys"><thead><tr><th>Laukas</th><th>Dabar</th><th>Po pakeitimo</th></tr></thead><tbody>{proposal.conflicts.map((c,i)=><tr key={c.path+i}><td title={c.path}>{c.label}</td><td>{c.before}</td><td>{c.after||'Išvaloma'}</td></tr>)}</tbody></table></div>}
   {stale&&<p role="alert">Deklaracija pasikeitė. Uždarykite šį langą ir pakartokite pakeitimą su dabartiniais duomenimis.</p>}
   {(proposalError||error)&&<p role="alert">{proposalError||error}</p>}
  </FieldDialog>}
  {!pending&&error&&<FieldDialog portal title="30 · Nepavyko pakeisti prekių buvimo vietos" onClose={()=>setError('')}><p role="alert">{error}</p><p>Įrašyti vietos duomenys liko nepakeisti.</p></FieldDialog>}
 </>;
}
