import React,{useEffect,useState} from 'react';
import {api} from './api';
import TemplateVersionView from './TemplateVersionView';

const positive=value=>Number.isSafeInteger(value)&&value>0;
const statuses={draft:'Juodraštis',validated:'Patikrinta',frozen:'Užfiksuota',submitted:'Pateikta',accepted:'Priimta',rejected:'Atmesta',closed:'Uždaryta'};
const panel={border:'1px solid #a8b4bf',background:'#fff',color:'#17222c',padding:12,borderRadius:2,minWidth:0};
const grid={display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,250px),1fr))',gap:12};
const date=value=>value&&Number.isFinite(Date.parse(value))?new Date(value).toLocaleString('lt-LT'):'Nenurodyta';
const shown=value=>value===null||value===undefined||value===''?'Nenurodyta':String(value);
const partyNames={name:'Pavadinimas',company_name:'Pavadinimas',eori:'EORI',identification_number:'Identifikavimo numeris',
 identificationNumber:'Identifikavimo numeris',code:'Kodas',country:'Šalis',country_code:'Šalies kodas',city:'Miestas',
 street:'Gatvė',streetAndNumber:'Gatvė ir namo numeris',address:'Adresas',postal_code:'Pašto kodas',postcode:'Pašto kodas',email:'El. paštas',phone:'Telefonas'};

export function readDeclarationPreview(detail,versions,record,session){
 if(!detail||detail.id!==record.id||detail.client_id!==session.client_id||detail.client_id!==record.client_id||detail.record_type!==record.record_type||!Array.isArray(versions))throw new Error('scope');
 for(const key of ['status','lrn','mrn','reference_no','customs_office_code','procedure_code','created_at','updated_at']){
  if(detail[key]!==undefined&&detail[key]!==null&&typeof detail[key]!=='string')throw new Error('detail');
 }
 for(const key of ['consignor_snapshot_json','consignee_snapshot_json','declarant_snapshot_json','carrier_snapshot_json']){
  const value=detail[key];if(value!==null&&value!==undefined&&(typeof value!=='object'||Array.isArray(value)))throw new Error('snapshot');
 }
 const ids=new Set(),numbers=new Set();
 for(const item of versions){
  if(!item||!positive(item.id)||!positive(item.version_no)||ids.has(item.id)||numbers.has(item.version_no)||typeof item.status!=='string'||
   (item.record_id!==undefined&&item.record_id!==record.id)||(item.client_id!==undefined&&item.client_id!==session.client_id))throw new Error('version');
  ids.add(item.id);numbers.add(item.version_no);
 }
 return {detail,versions:[...versions].sort((a,b)=>b.version_no-a.version_no)};
}

function SnapshotFields({value}){
 if(value===null||value===undefined||value==='')return <span>Nenurodyta</span>;
 if(typeof value!=='object')return <span>{shown(value)}</span>;
 const entries=Array.isArray(value)?value.map((v,i)=>[String(i+1),v]):Object.entries(value);
 if(!entries.length)return <span>Duomenys neišsaugoti</span>;
 return <dl style={{display:'grid',gridTemplateColumns:'minmax(90px,40%) minmax(0,1fr)',gap:'5px 10px',margin:'6px 0',overflowWrap:'anywhere'}}>
  {entries.map(([key,item])=><React.Fragment key={key}><dt style={{color:'#465565'}}>{partyNames[key]||key}</dt><dd style={{margin:0}}><SnapshotFields value={item}/></dd></React.Fragment>)}
 </dl>;
}

export default function EmDeclarationPreview({record,session}){
 const valid=positive(record?.id)&&positive(record?.client_id)&&positive(session?.id)&&positive(session?.client_id)&&record.client_id===session.client_id&&typeof record.record_type==='string'&&!!record.record_type;
 const scope=valid?[session.id,session.client_id,record.id,record.record_type].join(':'):'invalid';
 const [result,setResult]=useState(null),[problem,setProblem]=useState(null),[attempt,setAttempt]=useState(0),[selection,setSelection]=useState(null);
 useEffect(()=>{
  const control=new AbortController();let live=true;setResult(null);setProblem(null);setSelection(null);
  if(valid)Promise.all([
   api(`/api/records/${record.id}`,{method:'GET',signal:control.signal}),
   api(`/api/records/${record.id}/dataset`,{method:'GET',signal:control.signal}),
  ]).then(([detail,versions])=>{
   const checked=readDeclarationPreview(detail,versions,record,session);
   if(live){setResult({...checked,scope});setSelection({scope,id:checked.versions[0]?.id??null});}
  }).catch(error=>{
   if(live){control.abort();setProblem({scope,text:error.status===401||error.status===403?'Seansas pasibaigė arba neturite teisės peržiūrėti deklaraciją.':'Nepavyko patikrinti ir įkelti šios deklaracijos duomenų.'});}
  });
  return()=>{live=false;control.abort();};
 },[scope,attempt,valid]);
 if(!valid)return <p role="alert">Deklaracijos peržiūrai būtinas tos pačios įmonės darbuotojo seansas.</p>;
 if(problem?.scope===scope)return <div role="alert"><p>{problem.text}</p><button type="button" onClick={()=>setAttempt(value=>value+1)}>Įkelti iš naujo</button></div>;
 if(result?.scope!==scope)return <p role="status">Įkeliama deklaracijos peržiūra…</p>;
 const {detail,versions}=result,latestId=versions[0]?.id??null;
 const selectedId=selection?.scope===scope&&versions.some(item=>item.id===selection.id)?selection.id:latestId;
 const summary=[['Įrašo numeris','#'+detail.id],['Deklaracijos tipas',detail.record_type],['LRN',detail.lrn],['MRN',detail.mrn],
  ['Proceso būsena',statuses[detail.status]||detail.status],['Nuorodos numeris',detail.reference_no],['Muitinės įstaiga',detail.customs_office_code],['Procedūra',detail.procedure_code],
  ['Sukurta',date(detail.created_at)],['Pakeista',date(detail.updated_at)]];
 return <section aria-label="Deklaracijos peržiūra EM darbo srityje" style={{...panel,marginTop:10}}>
  <h3 style={{marginTop:0}}>Deklaracija {detail.lrn||'#'+detail.id}</h3>
  <p style={{color:'#465565',fontSize:12}}>Išsaugotų deklaracijos duomenų peržiūra. Duomenys ir muitinės būsenos nekeičiami.</p>
  <dl style={{...grid,margin:'10px 0'}}>{summary.map(([label,value])=><div key={label}><dt style={{fontSize:12,color:'#465565'}}>{label}</dt><dd style={{margin:'3px 0',overflowWrap:'anywhere'}}>{shown(value)}</dd></div>)}</dl>
  <div style={grid}>{[['Siuntėjas','consignor'],['Gavėjas','consignee'],['Deklarantas','declarant'],['Vežėjas','carrier']].map(([label,key])=><section key={key} aria-label={label+' · išsaugoti duomenys'} style={panel}>
   <h4 style={{margin:'0 0 7px'}}>{label}</h4><SnapshotFields value={detail[key+'_snapshot_json']}/>
  </section>)}</div>
  <section aria-label="Išsaugotos deklaracijos versijos" style={{marginTop:16}}>
   {!versions.length?<p>Išsaugotų duomenų versijų nėra.</p>:<>
    <label style={{display:'flex',gap:6,flexDirection:'column',maxWidth:420,marginBottom:12}}>Duomenų versija<select aria-label="Deklaracijos duomenų versija" value={selectedId} style={{background:'#fff',color:'#17222c'}} onChange={event=>{
     const id=Number(event.target.value);if(versions.some(item=>item.id===id))setSelection({scope,id});
    }}>{versions.map(item=><option key={item.id} value={item.id}>Versija {item.version_no} · {statuses[item.status]||item.status}{item.id===latestId?' · naujausia':''}</option>)}</select></label>
    <TemplateVersionView key={scope+':'+selectedId} record={detail} datasetId={selectedId} latestId={latestId} canCopy={false}/>
   </>}
  </section>
 </section>;
}
