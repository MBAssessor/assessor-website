import EoriCheck from './EoriCheck';
import {useWorkWindowGuard} from './WorkWindowContext';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import React,{useEffect,useRef,useState} from 'react';
import {apiGet,apiPost} from './api';
import './PartyRegistry.css';
import PartyCardChoices from './PartyCardChoices.jsx';
import FieldDialog from './FieldDialog';
import PartyDocuments from './PartyDocuments';
import {changePartyCardValue} from './partyCardChoices';
const core=['name','eori','country','city','street','postcode'];
export const registryNames={lt:'Lietuvos ūkio subjektai',foreign:'Užsienio ūkio subjektai',representative:'Muitinės tarpininkų atstovai',unclassified:'Nepriskirti įrašai'};
const limits={company_code:35,legal_status:35,vat_number:35,tir_holder_id:35,aeo_type:35,aeo_number:70,name2:200,contact_name:200,phone:50,email:256,manager:200,manager_phone:50,bank_account:70,bank_code:35,bank_name:200,bank_name2:200,representative_name:200,representative_position:100,personal_code:35,passport_number:35,certificate_number:70,pm_user_code:35,representative_phone:50,representative_email:256};
const noop=()=>{};
export function PartyGuarantees({rows,onChange,onClose,disabled=false}){
 const [selected,setSelected]=useState(rows.length?0:-1);
 const change=(index,key,value)=>{if(!disabled)onChange(rows.map((r,i)=>i===index?{...r,[key]:value}:r))};
 return <FieldDialog portal title="Garantijos" className="registry-guarantees-dialog" onClose={onClose} footer={<></>}>
  <div className="registry-guarantees-toolbar"><button type="button" aria-label="Pridėti garantiją" title="Nauja garantija" disabled={disabled||rows.length>=100} onClick={()=>{onChange([...rows,{code:'',declaration_type:'TR',number:'',policy_number:'',access_code:'',note:''}]);setSelected(rows.length)}}>＋</button><button type="button" aria-label="Pašalinti pasirinktą garantiją" title="Pašalinti pasirinktą garantiją" disabled={disabled||selected<0||selected>=rows.length} onClick={()=>{onChange(rows.filter((_,i)=>i!==selected));setSelected(rows.length>1?Math.max(0,selected-1):-1)}}>×</button></div>
  <div className="registry-guarantees-grid"><table aria-label="Registro garantijos"><colgroup><col className="guarantee-marker"/><col className="guarantee-type"/><col className="guarantee-declaration"/><col/><col/><col className="guarantee-code"/></colgroup><thead><tr><th/><th>Tipas</th><th title="Deklaracijos rūšis">Dekla…</th><th>Garantijos registracijos nr. (GRN)</th><th>Poliso-vienk. garantijos nr.</th><th title="Prisijungimo kodas (PK)">Kodas</th></tr></thead><tbody>{rows.map((r,i)=><tr key={i} aria-selected={selected===i} onFocus={()=>setSelected(i)} onClick={()=>setSelected(i)}><td>{selected===i?'➜':''}</td><td><PartyCardChoices kind="guarantee" label={`Garantija ${i+1} · Kodas`} value={r.code||''} disabled={disabled} onChange={v=>change(i,'code',v)}/></td><td><select aria-label={`Garantija ${i+1} · Deklaracijos rūšis`} value={r.declaration_type||''} disabled={disabled} onChange={e=>change(i,'declaration_type',e.target.value)}>{['','IM','TR'].map(v=><option key={v} value={v}>{v}</option>)}</select></td>{[['number','GRN / numeris',200],['policy_number','Poliso / garantijos numeris',200],['access_code','Prisijungimo kodas (PK)',100]].map(([k,label,limit])=><td key={k}><input aria-label={`Garantija ${i+1} · ${label}`} title={label} value={r[k]||''} maxLength={limit} autoComplete={k==='access_code'?'off':undefined} readOnly={disabled} onChange={e=>change(i,k,e.target.value)}/></td>)}</tr>)}</tbody></table></div>
  {selected>=0&&rows[selected]&&<label className="registry-guarantees-note">Pastaba<input aria-label={`Garantija ${selected+1} · Pastaba`} value={rows[selected].note||''} maxLength={500} readOnly={disabled} onChange={e=>change(selected,'note',e.target.value)}/></label>}
 </FieldDialog>;
}
export default function PartyCard({initialValues={},onSaved,onCancel,onGuard=noop,beforeSave,saveRequest,saveLabel,localOnly=false,readOnly=false}){
 const [initial]=useState(()=>({name:'',eori:'',country:initialValues.registry_kind==='lt'?'LT':'',city:'',street:'',postcode:'',role:'both',active:true,version:0,...initialValues,details:{...(initialValues.details||{})}}));
 const [draft,setDraft]=useState(initial),[busy,setBusy]=useState(false),[error,setError]=useState(''),[linked,setLinked]=useState([]),[companyQuery,setCompanyQuery]=useState(''),[list,setList]=useState('');const saving=useRef(false);
 const dirty=JSON.stringify(draft)!==JSON.stringify(initial),rep=draft.registry_kind==='representative';
 useWorkWindowGuard({dirty:!readOnly&&dirty,busy,label:'Archyvo rekvizitai'});
 useEffect(()=>{onGuard({dirty,busy});return()=>onGuard({dirty:false,busy:false})},[dirty,busy,onGuard]);
 useEffect(()=>{if(!dirty&&!busy)return;const warn=e=>{e.preventDefault();e.returnValue=''};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn)},[dirty,busy]);
 useEffect(()=>{if(!rep||localOnly||readOnly)return;let alive=true;const t=setTimeout(()=>apiGet('/api/reference-data/parties?'+new URLSearchParams({q:companyQuery})).then(r=>{if(alive)setLinked(r.items.filter(p=>['lt','foreign'].includes(p.registry_kind)))}).catch(e=>{if(alive)setError(e.message)}),200);return()=>{alive=false;clearTimeout(t)}},[rep,companyQuery,localOnly,readOnly]);
 function value(k){return core.includes(k)?draft[k]:draft.details[k]??''}
 function change(k,v){if(readOnly||busy)return;setDraft(d=>changePartyCardValue(d,k,v))}
 const input=(k,label,props={})=>['legal_status','aeo_type','country'].includes(k)?<PartyCardChoices kind={k==='legal_status'?'status':k==='aeo_type'?'aeo':'country'} label={label} value={value(k)} disabled={busy||readOnly} onChange={v=>change(k,v)}/>:<input aria-label={label} value={value(k)} maxLength={limits[k]||({name:200,eori:35,city:100,street:200,postcode:35}[k])} onChange={e=>change(k,e.target.value)} {...props}/>;
 const row=(k,label)=><label className="registry-card-row">{label}{input(k,label)}</label>;
 const heading=text=><h4>{text}</h4>;
 function selectCompany(id){if(readOnly||busy)return;const c=linked.find(p=>p.id===id);if(!c)return;setDraft(d=>({...d,...Object.fromEntries(core.map(k=>[k,c[k]])),organization_id:c.id,details:{...d.details,...Object.fromEntries(['company_code','tir_holder_id','aeo_type','aeo_number','name2','bank_account','bank_code','bank_name','bank_name2'].map(k=>[k,c.details?.[k]||'']))}}))}
 async function save(){if(readOnly||saving.current)return;saving.current=true;setBusy(true);setError('');try{
  const payload={...Object.fromEntries(core.map(k=>[k,draft[k].trim()])),role:draft.role,active:Boolean(draft.active),version:draft.version,registry_kind:draft.registry_kind,organization_id:rep?draft.organization_id||null:null,details:draft.details};
  if(beforeSave)await beforeSave(payload);
  const result=saveRequest?await saveRequest(payload):await apiPost('/api/reference-data/parties'+(draft.id?'/'+draft.id:''),payload);
  onSaved({...payload,...(draft.id?{id:draft.id}:{}),...result});
 }catch(e){setError(e.message)}finally{saving.current=false;setBusy(false)}}
 const {requestClose:cancel,confirmation}=useDiscardConfirmation({dirty,busy,onClose:onCancel});
 const contact=<>{heading('Atstovas')}{row('representative_name','Vardas, pavardė:')}{row('representative_position','Pareigos:')}{row('personal_code','Asm. kod.:')}{row('passport_number','Paso nr.:')}{row('certificate_number','Pažym. Nr.:')}{rep&&row('pm_user_code','PM vart. kod.:')}{row('representative_phone','Atstovo telef.:')}{row('representative_email','Atstovo el. paštas:')}</>;
 const representative=<section className="party-representative-header" aria-label="Atstovo duomenys">{heading('Atstovas')}<div className="party-representative-certificate">{row('certificate_number','Pažym. Nr.:')}{row('pm_user_code','PM vart. kod.:')}</div>{row('representative_name','Vardas, pavardė:')}{row('representative_position','Pareigos:')}{row('representative_phone','Telefonas:')}{row('representative_email','El. paštas:')}</section>;
 return <section className={'registry-card'+(rep?' party-card-representative':'')} aria-label={rep?'Atstovo kortelė':'Organizacijos kortelė'}>
 {confirmation}<p className="registry-card-notice">{localOnly?'Deklaracijos rekvizitai':draft.id?'Registro įrašo redagavimas':'Naujas registro įrašas'} · {registryNames[draft.registry_kind]||'Bendras registras'}. {localOnly?'Pritaikoma tik šiam blankui.':'Deklaracijos rekvizitai pritaikomi atskirai.'}</p>
 {error&&<p role="alert">{error}</p>}
 {readOnly&&<div className="registry-card-actions"><button type="button" disabled={busy} onClick={()=>setList('documents')}>Peržiūrėti dokumentus ({draft.details.documents?.length||0})</button><button type="button" disabled={busy} onClick={()=>setList('guarantees')}>Peržiūrėti garantijas ({draft.details.guarantees?.length||0})</button></div>}
 <EoriCheck party={draft} dirty={dirty||busy}/>
 <fieldset disabled={busy||readOnly}>{!rep&&!localOnly&&<label className="registry-card-row">Registras<select value={draft.registry_kind||'unclassified'} onChange={e=>setDraft({...draft,registry_kind:e.target.value,country:e.target.value==='lt'?'LT':draft.country})}>{['lt','foreign','unclassified'].map(k=><option key={k} value={k}>{registryNames[k]}</option>)}</select></label>}<div className="registry-card-columns"><div>
 {rep&&<>{representative}{heading('Įmonė')}</>}
 {rep&&!localOnly&&<details className="party-company-link" open={!draft.organization_id||undefined}><summary>Susieta įmonė{draft.organization_id?' · '+draft.name:''}</summary><label className="registry-card-row">Rasti įmonę<input aria-label="Rasti susietą įmonę" value={companyQuery} onChange={e=>setCompanyQuery(e.target.value)} placeholder="Pavadinimas arba EORI"/></label><label className="registry-card-row">Susieta įmonė<select value={draft.organization_id||''} onChange={e=>selectCompany(e.target.value)}><option value="">Pasirinkite įmonę</option>{draft.organization_id&&!linked.some(c=>c.id===draft.organization_id)&&<option value={draft.organization_id}>{draft.name} (susieta)</option>}{linked.map(c=><option key={c.id} value={c.id}>{c.name} · {c.eori}</option>)}</select></label></details>}
 <div className="registry-card-identities">{row('company_code','Įmonės kodas:')}{row('eori','EORI kodas:')}{!rep&&row('legal_status','Statusas:')}{!rep&&row('vat_number','PVM mok. kod.:')}{row('tir_holder_id','TIR kn. turėt. ID:')}{row('aeo_type','AEO:')}{row('aeo_number','AEO pažymėjimas:')}</div>
 <label className="registry-check"><input type="checkbox" checked={!!draft.details.trusted} onChange={e=>change('trusted',e.target.checked)}/>Patikimas</label>
 {heading('Pavadinimas')}{input('name','Pavadinimas *',{className:'registry-wide',required:true})}{input('name2','Pavadinimas, antra eilutė',{className:'registry-wide'})}
 {heading('Adresas')}{input('street','Gatvė ir numeris',{className:'registry-wide'})}<div className="registry-address">{input('country','Šalis')}{input('postcode','Pašto kodas')}{input('city','Miestas')}</div>
 {!rep&&<>{heading('Kontaktai')}<div className="registry-card-identities">{row('contact_name','Kontaktinis asmuo:')}{row('phone','Telefonas:')}{row('email','El. paštas:')}{row('manager','Vadovas:')}{row('manager_phone','Vadovo tel.:')}</div></>}
 {heading('Bankas')}<div className="registry-card-identities">{row('bank_account','Sąskaita:')}{row('bank_code','Banko kodas:')}</div>{input('bank_name','Bankas',{className:'registry-wide'})}{input('bank_name2','Bankas, antra eilutė',{className:'registry-wide'})}
 </div><div><div className="registry-card-actions"><button type="button" onClick={()=>setList(list==='documents'?'':'documents')}>Dokumentai ({draft.details.documents?.length||0})</button><button type="button" onClick={()=>setList(list==='guarantees'?'':'guarantees')}>Garantijos ({draft.details.guarantees?.length||0})</button></div>
 {!rep&&contact}{heading('Pastabos')}<textarea aria-label="Pastabos" value={value('notes')} maxLength={10000} onChange={e=>change('notes',e.target.value)}/>{heading('Pastaba loginei kontrolei')}<textarea className="registry-control-note" aria-label="Pastaba loginei kontrolei" value={value('control_note')} maxLength={4000} onChange={e=>change('control_note',e.target.value)}/>
 {rep&&<details className="party-representative-extra"><summary>Papildomi atstovo rekvizitai</summary>{row('personal_code','Asm. kod.:')}{row('passport_number','Paso nr.:')}</details>}
 {!localOnly&&<label className="registry-check"><input type="checkbox" checked={!!draft.active} onChange={e=>setDraft({...draft,active:e.target.checked})}/>Aktyvus registro įrašas</label>}
 </div></div></fieldset><div className="registry-card-footer"><button type="button" disabled={readOnly||busy||(!localOnly&&(!draft.name.trim()||(rep&&(!draft.organization_id||!draft.details.representative_name?.trim()))))} onClick={save}>{busy?'Išsaugoma…':saveLabel||'Išsaugoti'}</button><button type="button" disabled={busy} onClick={cancel}>Nutraukti</button></div>
 {list==='documents'&&<PartyDocuments rows={draft.details.documents||[]} onChange={rows=>change('documents',rows)} onClose={()=>setList('')} disabled={readOnly||busy}/>}
 {list==='guarantees'&&<PartyGuarantees rows={draft.details.guarantees||[]} onChange={rows=>change('guarantees',rows)} onClose={()=>setList('')} disabled={readOnly||busy}/>}
 {readOnly&&['documents','guarantees'].map(k=><section key={k}><h4>{k==='documents'?'Dokumentai':'Garantijos'}</h4>{draft.details[k]?.map((r,i)=><p key={i}>{r.code} · {r.number} · {k==='documents'&&(r.date||'Data nenurodyta')} · {r.note}</p>)}</section>)}
 </section>;
}
