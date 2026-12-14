import React,{useEffect,useRef,useState} from 'react';
import {apiGet,apiPost,api} from './api';
import {useAuth} from './auth';
import {completeProcedureKey,procedureKey} from './procedurePreferences';
import {referenceLabel} from './referenceLabel';
import PreparationCodePicker from './PreparationCodePicker.jsx';

const PROFILE='ex-ie515-3.10';
const STAFF=['admin','manager'];
const FLAG_LABELS={
  business_continuity:'Veiklos tęstinumo procedūra',
  cap_pre_notification:'BŽŪP išankstinis pranešimas',
  simplified_at_preferred_place:'Supaprastinta procedūra asmens pageidaujamoje vietoje',
  simplified:'Supaprastinta procedūra',
  eidr:'Apibendrintoji papildoma deklaracija (EIDR)',
  authorised_consignee_register:'Įtraukti į įgalioto gavėjo apskaitos registrą',
};
const EMPTY_FLAGS=Object.fromEntries(Object.keys(FLAG_LABELS).map(key=>[key,null]));
const KEY_FIELDS=[
  ['declaration_type','Deklaracijos tipas'],
  ['additional_declaration_type','Papildomas deklaracijos tipas'],
  ['requested_procedure','Prašoma procedūra (L37 pirmas kodas)'],
  ['previous_procedure','Ankstesnė procedūra (L37 antras kodas)'],
];
const PREVIOUS={additional_declaration_type:['declaration_type'],requested_procedure:['declaration_type','additional_declaration_type'],previous_procedure:['declaration_type','additional_declaration_type','requested_procedure']};
const CONTEXT={declaration_type:'declaration_type',additional_declaration_type:'additional_declaration_type',requested_procedure:'requested_procedure',previous_procedure:'previous_procedure'};

function specPaths(spec){
  const child=(node,tag)=>(node?.children||[]).find(c=>c.tag===tag);
  const root=spec?.tree, item=child(child(root,'GoodsShipment'),'GoodsItem'), procedure=child(item,'Procedure');
  const fields={
    declaration_type:child(root,'declarationType'),
    additional_declaration_type:child(root,'additionalDeclarationType'),
    requested_procedure:child(procedure,'requestedProcedure'),
    previous_procedure:child(procedure,'previousProcedure'),
  };
  if(spec?.id!==PROFILE||spec?.mode!=='new_declaration'||Object.values(fields).some(f=>!f?.path||!f.codelist))
    throw new Error('EX IE515 v3.10 laukų žinynų ryšio nepavyko patvirtinti.');
  return Object.fromEntries(Object.entries(fields).map(([key,value])=>[key,value.path]));
}

function validPreferences(data){
  if(!data||!Number.isInteger(data.version)||data.version<0||!data.settings||!Array.isArray(data.settings.entries)||
     ![null,true,false].includes(data.settings.ask_bd_type)) throw new Error('Gautas netinkamas nuostatų atsakymas.');
  return {version:data.version,settings:data.settings};
}

function CodeChoice({field,label,path,value,onSelect,keyValues,disabled}){
  const [query,setQuery]=useState(''),[offset,setOffset]=useState(0),[result,setResult]=useState(null),[error,setError]=useState('');
  const prereqs=PREVIOUS[field]||[];
  const ready=prereqs.every(k=>keyValues[k]);
  const context=Object.fromEntries(Object.entries(CONTEXT).map(([k,v])=>[v,keyValues[k]||'']));
  const signature=JSON.stringify([path,context,query,offset,ready]);
  useEffect(()=>{
    if(disabled||!ready||!path)return;
    let alive=true;
    const snapshot=signature;
    const [requestPath,requestContext,requestQuery,requestOffset]=JSON.parse(snapshot);
    const timer=setTimeout(()=>{
      setError('');
      apiPost('/api/reference-data/field-choices',{profile_id:PROFILE,path:requestPath,...requestContext,q:requestQuery,offset:requestOffset})
        .then(data=>{if(alive)setResult({data,snapshot})})
        .catch(e=>{if(alive)setError({snapshot,message:e.message})});
    },100);
    return()=>{alive=false;clearTimeout(timer)};
  },[signature,disabled,ready,path]);
  const data=result?.snapshot===signature?result.data:null;
  const currentError=error?.snapshot===signature?error.message:null;
  return <fieldset disabled={disabled||!ready} style={{margin:'10px 0',padding:12,border:'1px solid #64748b'}}>
    <legend>{label}</legend>
    {value?<p>Pasirinktas kodas: <strong>{value}</strong> <button type="button" onClick={()=>onSelect('')}>Išvalyti</button></p>:<p>Kodas dar nepasirinktas.</p>}
    {!ready?<p>Pirma pasirinkite {prereqs.map(k=>KEY_FIELDS.find(([field])=>field===k)?.[1]).join(' ir ')}.</p>:<>
      <label>Ieškoti oficialiame lauko žinyne <input value={query} onChange={e=>{setQuery(e.target.value);setOffset(0)}} placeholder="Kodas arba pavadinimas"/></label>
      {currentError&&<p role="alert">{currentError}</p>}
      {!currentError&&!data&&<p role="status">Įkeliami kodai…</p>}
      {data?.available===false&&<p role="alert">{data.notice||'Oficialus šio lauko sąrašas neprieinamas.'} Pasirinkimas nesaugomas.</p>}
      {data?.available&&<><p>{data.list_name||data.list_id} · {data.version||'versija nenurodyta'} · {data.on}</p>
        {data.notice&&<p>{data.notice}</p>}
        <div style={{maxHeight:190,overflow:'auto'}}><table><thead><tr><th>Kodas</th><th>Pavadinimas</th><th></th></tr></thead><tbody>
          {(data.items||[]).map(row=><tr key={row.code}><td>{row.code}</td><td>{referenceLabel(row.label)||'Aprašymo nėra'}</td><td><button type="button" onClick={()=>onSelect(row.code)}>Pasirinkti</button></td></tr>)}
        </tbody></table></div>
        {!data.items?.length&&<p>Šiam pasirinkimui kodų nerasta.</p>}
        {(offset>0||data.has_more)&&<p><button type="button" disabled={offset===0} onClick={()=>setOffset(Math.max(0,offset-50))}>Ankstesni</button> <button type="button" disabled={!data.has_more} onClick={()=>setOffset(offset+50)}>Kiti</button></p>}
      </>}
    </>}
  </fieldset>;
}

export default function MainParameters(){
  const {me}=useAuth();
  const [version,setVersion]=useState(null),[settings,setSettings]=useState(null),[paths,setPaths]=useState(null);
  const [keyValues,setKeyValues]=useState({profile_id:PROFILE,declaration_type:'',additional_declaration_type:'',requested_procedure:'',previous_procedure:''});
  const [loading,setLoading]=useState(true),[saving,setSaving]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[conflict,setConflict]=useState(false);
  const request=useRef(0);
  const staff=STAFF.includes(me?.role_name);
  async function load(){
    const token=++request.current;
    setLoading(true);setError('');setMessage('');setConflict(false);
    try{
      const [prefs,spec]=await Promise.all([apiGet('/api/declaration-preferences/me'),apiGet(`/api/record-templates/forms/catalog/${encodeURIComponent(PROFILE)}`)]);
      const confirmed=validPreferences(prefs), confirmedPaths=specPaths(spec);
      if(token!==request.current)return;
      setVersion(confirmed.version);setSettings(confirmed.settings);setPaths(confirmedPaths);
    }catch(e){if(token===request.current){setVersion(null);setSettings(null);setPaths(null);setError(e.message)}}
    finally{if(token===request.current)setLoading(false)}
  }
  useEffect(()=>{if(!staff)return;const requestCounter=request;load();return()=>{requestCounter.current++}},[staff,me?.id,me?.client_id]);
  if(!staff)return <section><h1>Pagrindiniai parametrai</h1><p role="alert">Ši sritis skirta darbuotojams.</p></section>;
  const complete=completeProcedureKey(keyValues);
  const existing=!!settings?.entries.some(entry=>procedureKey(entry)===procedureKey(keyValues));
  function select(field,value){
    setKeyValues(current=>{
      const next={...current,[field]:value};
      const index=KEY_FIELDS.findIndex(([name])=>name===field);
      for(const [name] of KEY_FIELDS.slice(index+1))next[name]='';
      return next;
    });
  }
  function add(){
    if(!settings||!complete||existing||saving)return;
    const entry={key:{...keyValues},bd_collection:null,kind:null,flags:{...EMPTY_FLAGS}};
    setSettings({...settings,entries:[...settings.entries,entry]});setMessage('Įrašas įtrauktas tik į neišsaugotą sąrašą.');
  }
  function remove(index){setSettings(current=>({...current,entries:current.entries.filter((_,i)=>i!==index)}));setMessage('Įrašas pašalintas tik iš neišsaugoto sąrašo.')}
  async function save(){
    if(!settings||version===null||saving||loading||conflict)return;
    setSaving(true);setError('');setMessage('');
    try{
      const result=validPreferences(await api('/api/declaration-preferences/me',{method:'PUT',body:JSON.stringify({version,settings})}));
      setVersion(result.version);setSettings(result.settings);setMessage('Asmeninės nuostatos išsaugotos. Atvertas dokumentas nepakeistas.');
    }catch(e){if(e.status===409){setConflict(true);setError('Nuostatas pakeitė kitas seansas. Jūsų neišsaugoti pasirinkimai palikti ekrane. Peržiūrėkite juos prieš aiškų įkėlimą iš naujo.')}else setError(e.message)}
    finally{setSaving(false)}
  }
  return <section style={{maxWidth:1100,margin:'0 auto',padding:20}}>
    <h1>Pagrindiniai parametrai</h1>
    <p>Čia yra pagrindinis dokumentų šablonų ir pildymo funkcijų valdymo centras. Šiuo leidimu veikia tik žemiau nurodyti EX IE515 v3.10 procedūros pasirinkimai. Kitų dokumentų nuostatos bus prijungiamos pagal atskiras jų taisykles.</p>
    <p>Veikiančios nuostatos priklauso tik jūsų prisijungusio darbuotojo paskyrai ir klientui. Jų išsaugojimas nekeičia dabar atverto dokumento. Naujo EX dokumento lange jas galima pritaikyti atskiru veiksmu.</p>
    {loading&&<p role="status">Įkeliamos asmeninės nuostatos…</p>}
    {error&&<p role="alert">{error}</p>}
    {message&&<p role="status">{message}</p>}
    {conflict&&<button type="button" onClick={load}>Įkelti naujausią versiją ir atsisakyti vietinių pakeitimų</button>}
    {!loading&&settings&&paths&&<>
      <p>Nuostatų versija: {version}</p>
      <label>Kuriant naują BD, kiekvieną kartą klausti BD tipo <select value={settings.ask_bd_type===null?'unset':String(settings.ask_bd_type)} onChange={e=>setSettings({...settings,ask_bd_type:e.target.value==='unset'?null:e.target.value==='true'})} disabled={saving||conflict}>
        <option value="unset">Nenustatyta</option><option value="true">Taip</option><option value="false">Ne</option>
      </select></label>
      <p>„Nenustatyta“ nėra tas pats, kas „Ne“; pradinė reikšmė nelaikoma žinoma gamykline nuostata.</p>
      <fieldset disabled={saving||conflict}>
        <legend>Papildomo EX deklaracijos tipo numatytoji reikšmė</legend>
        <PreparationCodePicker bindingKey="additional_declaration_type" label="Numatytasis papildomas deklaracijos tipas"
          value={settings.additional_declaration_type_default||''} disabled={saving||conflict}
          onChange={value=>setSettings({...settings,additional_declaration_type_default:value||null})}/>
        <p>Taikoma tik naujam tuščiam laukui ir šio darbuotojo automatiniams pasiūlymams. Procedūrų ir muitinės įstaigų nenustato. Dabar atvertų dokumentų nekeičia.</p>
      </fieldset>
      <p>„Taip“ naujo EX blanko procedūros pasirinkimo skiltį atveria iš karto; „Ne“ palieka ją atverti jums. „Nenustatyta“ taip pat pateikia aiškų pasirinkimą. Nei viena reikšmė savaime netaiko laukų: visada peržiūrite ir patvirtinate konkretų procedūros raktą.</p>
      <h2>EX IE515 v3.10 procedūros pasirinkimai</h2>
      <p>Raktą sudaro tikslus šablonas, deklaracijos tipas, papildomas tipas ir abu L37 kodai. Kodai parenkami iš šio profilio lauko žinynų su galiojančiais procedūros ryšiais.</p>
      {settings.entries.map((entry,index)=><div key={procedureKey(entry)} style={{border:'1px solid #64748b',padding:12,margin:'8px 0'}}>
        <strong>{entry.key.profile_id}</strong> · {entry.key.declaration_type} / {entry.key.additional_declaration_type} · L37 {entry.key.requested_procedure} / {entry.key.previous_procedure}
        <button type="button" disabled={saving||conflict} style={{marginLeft:12}} onClick={()=>remove(index)}>Pašalinti</button>
        <p>BD rinkinys: {entry.bd_collection??'nenustatytas'} · Rūšis: {entry.kind??'nenustatyta'}.</p>
        <details><summary>Papildomi požymiai</summary><ul>{Object.entries(FLAG_LABELS).map(([name,label])=><li key={name}>{label}: {entry.flags?.[name]===null?'nenustatyta':entry.flags?.[name]?'Taip':'Ne'}</li>)}</ul><p>Šių požymių susiejimas su EX XML nepatvirtintas; šiame puslapyje jie netaikomi.</p></details>
      </div>)}
      {!settings.entries.length&&<p>Išsaugotų procedūros pasirinkimų nėra.</p>}
      <h3>Pridėti tikslų procedūros pasirinkimą</h3>
      {KEY_FIELDS.map(([field,label])=><CodeChoice key={JSON.stringify([field,...(PREVIOUS[field]||[]).map(name=>keyValues[name])])} field={field} label={label} path={paths[field]} value={keyValues[field]} keyValues={keyValues} onSelect={value=>select(field,value)} disabled={saving||conflict}/>)}
      <button type="button" disabled={!complete||existing||saving||conflict} onClick={add}>Pridėti į neišsaugotą sąrašą</button>
      {existing&&<p>Toks tikslus procedūros raktas jau įtrauktas.</p>}
      <h3>BD rinkinio ir požymių aprėptis</h3>
      <p>BD rinkinys (pvz., EK), „Bis“, „Snd“ ir šeši atskiri požymiai yra skirtingi pasirinkimai. Jų leistinos kombinacijos ir XML atitiktys dar nepatvirtintos, todėl ši versija jų neįjungia ir nepriskiria numatytųjų reikšmių.</p>
      <h3>Kiti dokumentai ir funkcijos</h3>
      <p>IM, TR ir kitų dokumentų procedūros, šablonų kopijavimas bei masės rodymo parinktys dar neprijungtos. EX taisyklės jiems netaikomos.</p>
      <button type="button" disabled={saving||conflict} onClick={save}>{saving?'Išsaugoma…':'Išsaugoti kaip parametrus'}</button>
    </>}
  </section>;
}
