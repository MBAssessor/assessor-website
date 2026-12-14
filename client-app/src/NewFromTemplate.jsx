import CustomsForm from './CustomsForm';
import ExXmlPreview from './ExXmlPreview';
import Ie515Export from './Ie515Export';
import React, {useEffect,useState,useRef} from 'react';
import {useAuth} from './auth';
import {useDeclarationPresentation} from './useDeclarationPresentation';
import {apiGet,apiPost} from './api';

export function TemplateTree({node}) {
  if (!node) return null;
  if (!node.children?.length) return <div style={{padding:'4px 0',overflowWrap:'anywhere'}}><strong>{fieldNames[node.tag]||node.tag}: </strong>{node.text||'—'}</div>;
  return <details style={{marginLeft:12,marginTop:8}}><summary>{fieldNames[node.tag]||node.tag}</summary>{node.text&&<p>{node.text}</p>}{node.children.map((child,i)=><TemplateTree key={i} node={child}/>)}</details>;
}

export default function NewFromTemplate({source,onCreated}) {
  const [draft,setDraft]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const isIe515Import=source.message_type==='IE515'&&!source.record_id;
  const presentation=useDeclarationPresentation({recordType:source.record_type,storedId:source.customs_form_id,tree:draft&&!isIe515Import?source.template:null,contextKey:JSON.stringify(['copy-preview',source.record_id,source.dataset_id,draft?.key])});
  async function begin() {
    setBusy(true);setError('');
    try{const n=await apiGet('/api/record-templates/next-lrn');setDraft({key:crypto.randomUUID(),lrn:n.lrn})}
    catch(e){setError(e.message)}finally{setBusy(false)}
  }
  async function save() {
    setBusy(true);setError('');
    try{
      const result=source.record_id
        ?await apiPost(`/api/record-templates/${source.record_id}/copy`,{request_id:draft.key,source_dataset_id:source.dataset_id})
        :await apiPost('/api/record-templates',{request_id:draft.key,record_type:source.record_type,declaration:source.template,source_name:source.source});
      setDraft(null);onCreated(result);
    }catch(e){setError(e.message)}finally{setBusy(false)}
  }
  if(isIe515Import)return <section style={{borderTop:'1px solid #475569',paddingTop:16}}>
    {error&&<p role="alert" style={{color:'#991b1b'}}>{error}</p>}
    {!draft?<button onClick={()=>setDraft({key:crypto.randomUUID()})}>Naujas pagal einamąjį (IE515)</button>:<>
      <p>Peržiūrėkite ir taisykite importuotus laukus. Išsaugant bus atlikta struktūros patikra; neužpildytą juodraštį galėsite tęsti vėliau.</p>
      <CustomsForm profileId="ex-ie515-3.10" initialTree={source.template} importSource={{name:source.source,sha256:source.sha256,omitted_paths:source.omitted_paths}} onSaved={async result=>{setDraft(null);await onCreated?.(result)}} onCancel={()=>setDraft(null)}/>
    </>}
  </section>;
  return <section style={{borderTop:'1px solid #475569',paddingTop:16}}>
    {error&&<p role="alert" style={{color:'#991b1b'}}>{error}</p>}
    {!draft?<button disabled={busy} onClick={begin}>{busy?'Tikrinamas LRN…':source.message_type==='IE513'?'Kurti naują juodraštį iš IE513 duomenų':'Naujas pagal einamąjį'}</button>:<>
      <h3>{source.message_type==='IE513'?'Naujas juodraštis iš IE513 duomenų':'Nauja deklaracija pagal pavyzdį'}</h3>{source.message_type==='IE513'&&<p role="status">Kuriamas naujas juodraštis. Originalus IE513 taisymo pranešimas ir jo muitinės būsena nesaugomi; pasirinktas blankas yra tik duomenų pateikimas, ne šaltinio pranešimo tipo pakeitimas.</p>}
      {source.record_id&&<p>Šaltinis: archyvo įrašas #{source.record_id}, versija {source.version_no}. Naujas dokumentas priklausys klientui <strong>{source.client_name||source.client_id}</strong>.</p>}
      <p>Preliminarus vidinis LRN: <strong>{draft.lrn}</strong>. Numeris dar nepanaudotas; išsaugant gali pasikeisti, jei jį panaudos kitas darbuotojas.</p>
      <p>MRN: <strong>nesuteiktas</strong>. Pavyzdžio LRN, MRN, XML skaitmeninis parašas ir failų priedai nekopijuojami. {source.record_id?'Sukuriamas atskiras juodraštis pasirinkto dokumento kliento archyve.':'Sukuriamas juodraštis jūsų paskyros kliento archyve.'}</p>
      <details open><summary>Peržiūrėti kopijuojamus duomenis</summary>{presentation.status==='resolved'?<CustomsForm profileId={presentation.id} initialTree={source.template} recordId={source.record_id} baseDatasetId={source.dataset_id} savedLrn={source.lrn||''} registryClientId={source.client_id} readOnly/>:<p role="status">{presentation.reason||'Įkeliamas kopijuojamo dokumento blankas…'}</p>}</details>
      <div style={{display:'flex',gap:12,marginTop:12}}><button disabled={busy||presentation.status!=='resolved'} onClick={save}>{busy?'Išsaugoma…':'Išsaugoti naują deklaraciją'}</button><button disabled={busy} onClick={()=>{setDraft(null);setError('')}}>Atšaukti</button></div>
    </>}
  </section>;
}

const fieldNames={
  Declaration:'Deklaracija',Declarant:'Deklarantas',Representative:'Atstovas',Exporter:'Eksportuotojas',Importer:'Importuotojas',
  Consignor:'Siuntėjas',Consignee:'Gavėjas',GoodsShipment:'Prekių siunta',Consignment:'Krovinys',GoodsItem:'Prekė',
  Commodity:'Prekės duomenys',CommodityCode:'Prekės kodas',GoodsMeasure:'Kiekiai ir svoriai',Packaging:'Pakuotė',
  Address:'Adresas',name:'Pavadinimas',identificationNumber:'Identifikavimo numeris / EORI',descriptionOfGoods:'Prekės aprašymas',
  statisticalValue:'Statistinė vertė',grossMass:'Bruto svoris',netMass:'Neto svoris',numberOfPackages:'Pakuočių skaičius',typeOfPackages:'Pakuotės rūšis',
  shippingMarks:'Ženklai ir numeriai',country:'Šalis',city:'Miestas',streetAndNumber:'Gatvė ir namo numeris',postcode:'Pašto kodas',
  declarationType:'Deklaracijos tipas',additionalDeclarationType:'Papildomas deklaracijos tipas',
  invoiceCurrency:'Sąskaitos valiuta',totalAmountInvoiced:'Bendra sąskaitos suma',itemAmountInvoiced:'Prekės sąskaitos suma',
  sequenceNumber:'Eilės numeris',goodsItemNumber:'Prekės eilės numeris',declarationGoodsItemNumber:'Deklaracijos prekės numeris',
  referenceNumber:'Nuorodos numeris',status:'Statuso kodas',requestedProcedure:'Prašoma procedūra',previousProcedure:'Ankstesnė procedūra',
  harmonizedSystemSubHeadingCode:'HS kodas',combinedNomenclatureCode:'KN kodas',taricCode:'TARIC kodas',
};
function leaves(node,path=[],names=[]){
  const label=fieldNames[node.tag]||node.tag;
  if(!node.children?.length)return [{path,key:path.join('.'),value:node.text||'',tag:node.tag,label,group:names.join(' → ')}];
  return node.children.flatMap((child,i)=>leaves(child,[...path,i],[...names,label]));
}
function goodsRows(node,path=[]){
  return (node.children||[]).flatMap((child,i)=>{
    const p=[...path,i];
    if(node.tag==='GoodsShipment'&&child.tag==='GoodsItem'){
      const fields=leaves(child);
      return [{path:p,key:p.join('.'),group:path.join('.'),description:fields.find(f=>f.tag==='descriptionOfGoods')?.value||'Prekė be aprašymo'}];
    }
    return goodsRows(child,p);
  });
}
export function SavedTemplate({recordId,onSaved,onCreated,loadPath,onEditingChange,preparationMode=false}) {
 const {me,loading}=useAuth();
 const scope=JSON.stringify([recordId,loadPath,preparationMode,me?.id,me?.client_id,me?.role_name,loading]);
 const current=useRef(scope);current.current=scope;
 const [loadedScope,setLoadedScope]=useState(null),[data,setData]=useState(null),[error,setError]=useState('');
 const [fieldNavigation,setFieldNavigation]=useState(null),[editing,setEditing]=useState(false),[message,setMessage]=useState('');
 useEffect(()=>{
  let active=true;const controller=new AbortController();
  setLoadedScope(null);setData(null);setError('');setEditing(false);setMessage('');setFieldNavigation(null);
  if(!loading&&me?.id)apiGet(loadPath||`/api/record-templates/${recordId}/draft`,{signal:controller.signal})
   .then(value=>{if(active){setData(value);setLoadedScope(scope)}})
   .catch(e=>{if(active&&e.name!=='AbortError'){setError(e.message);setLoadedScope(scope)}});
  return()=>{active=false;controller.abort()};
 },[scope]);
 useEffect(()=>{onEditingChange?.(editing)},[editing,onEditingChange]);
 const visible=loadedScope===scope?data:null;
 const presentation=useDeclarationPresentation({recordType:visible?.record_type,storedId:visible?.customs_form_id,tree:visible?.declaration,contextKey:JSON.stringify([scope,visible?.dataset_id,visible?.version_no])});
 if(loadedScope!==scope)return <p role="status">Įkeliami šio įrašo juodraščio duomenys…</p>;
 const acceptSaved=async next=>{
  if(current.current!==scope)return;
  // Autosave archive returns a receipt, not the declaration tree. Reload the
  // canonical form before leaving the editor; never render a receipt as a form.
  const saved=next?.declaration?next:await apiGet(loadPath||`/api/record-templates/${recordId}/draft`);
  if(current.current!==scope)return;
  setData(saved);setEditing(false);setMessage('Juodraštis išsaugotas. Galite uždaryti kortelę ir tęsti vėliau.');
  await onSaved?.();
 };
 if(!data?.declaration)return error?<p role="alert">Nepavyko įkelti duomenų: {error}</p>:data?.can_start_form?<StartRecordForm key={scope} data={data} recordId={recordId} onSaved={acceptSaved}/>:<p>{data?.read_only_reason||'Ši kortelė neturi deklaracijos laukų.'}</p>;
 if(presentation.status==='loading')return <p role="status">Įkeliamas šio dokumento blankas…</p>;
 if(presentation.status!=='resolved')return <section aria-label="Išsaugoto dokumento laukai">
  <p role="status">{presentation.reason}</p>
  <details><summary>Visi duomenų elementai · tik peržiūra</summary><TemplateTree node={data.declaration}/></details>
 </section>;
 return <section aria-label="Išsaugotas juodraštis">
  {message&&<p role="status">{message}</p>}
  {presentation.notice&&<p role="status">{presentation.notice}</p>}
  {!editing&&data.can_edit?<><button onClick={()=>{setFieldNavigation(null);setEditing(true)}}>Tęsti pildymą</button><p>Juodraštis išsaugotas serveryje. Galite pildyti dalimis ir išsaugoti bet kuriuo metu.</p></>:!editing?<p>{data.read_only_reason}</p>:null}
  <p>Duomenų versija {data.version_no} · LRN {data.lrn}</p>{data.xml_artifact&&<p role="status">XML: {data.xml_artifact.download_filename||'dar neparengtas'}. {data.xml_artifact.reason||(data.xml_artifact.ready_for_test_transport?'Išsaugotas, XSD patikra atlikta. Verslo taisyklių ir muitinės priėmimas nepatvirtinti.':data.xml_artifact.status)}</p>}
  {/* An inferred view does not authorize an IE515 export or relabel the source schema. */}
  {!editing&&!preparationMode&&data.customs_form_id==='ex-ie515-3.10'&&<><ExXmlPreview recordId={recordId} datasetId={data.dataset_id} version={data.version_no} declaration={data.declaration} onNavigate={path=>setFieldNavigation({recordId,datasetId:data.dataset_id,path})}/><Ie515Export key={`${recordId}-${data.dataset_id}`} recordId={recordId} datasetId={data.dataset_id} versionNo={data.version_no} declaration={data.declaration}/></>}
  {data.import_source&&<details><summary>XML importo kilmė</summary><p>Failas: {data.import_source.name}</p><p>SHA-256: {data.import_source.sha256}</p><p>Originalus XML serveriui nebuvo perduotas; išsaugotas naujas juodraštis su savo LRN.</p><ul>{data.import_source.omitted_paths.map(path=><li key={path}>{path}</li>)}</ul></details>}
  <CustomsForm key={scope+'-'+data.dataset_id+'-'+editing} savedLrn={data.lrn} registryClientId={data.client_id} profileId={presentation.id} initialTree={data.declaration} initialEditorMetadata={data} initialXmlSenderRole={data.xml_sender_role||data.xml_artifact?.sender_role} recordId={recordId} baseDatasetId={data.dataset_id} navigationRequest={!editing?fieldNavigation:null} readOnly={!editing} onRequestEdit={!editing&&data.can_edit?()=>{setFieldNavigation(null);setEditing(true)}:null} onCancel={()=>setEditing(false)} onSaved={acceptSaved}/>
  {!editing&&data.can_copy&&onCreated&&<NewFromTemplate source={{...data,record_id:recordId,template:data.declaration}} onCreated={onCreated}/>}
 </section>;
}

function StartRecordForm({data,recordId,onSaved}){
 const [items,setItems]=useState([]),[chosen,setChosen]=useState(''),[opened,setOpened]=useState(''),[error,setError]=useState('');
 useEffect(()=>{let alive=true;apiGet('/api/record-templates/forms/catalog').then(c=>{if(alive){const rows=c.items.filter(p=>p.mode==='new_declaration'&&p.record_type===data.record_type);setItems(rows);setChosen(rows.length===1?rows[0].id:'')}}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[data.record_type]);
 return <section><h3>Pradėti pildyti kortelę</h3><p>Esamas LRN: {data.lrn}. Išsaugant numeris nesikeis.</p>{error&&<p role="alert">{error}</p>}
 {opened?<CustomsForm profileId={opened} recordId={recordId} savedLrn={data.lrn} registryClientId={data.client_id} startMode onSaved={onSaved} onCancel={()=>setOpened('')}/>:<><label>Muitinės forma<select value={chosen} onChange={e=>setChosen(e.target.value)}><option value="">Pasirinkite muitinės formą</option>{items.map(p=><option key={p.id} value={p.id}>{p.label} · {p.message}</option>)}</select></label><button disabled={!chosen} onClick={()=>setOpened(chosen)}>Pradėti pildymą</button></>}
 </section>;
}
