import React,{useEffect,useRef,useState} from 'react';
import {useWorkWindow} from './WorkWindowContext';
import {paperField} from './paperBlankModel';
import './PartyRegistry.css';
import PartyCard from './PartyCard';
import FieldDialog from './FieldDialog';
import {applyParty,partyEditValues,partyUsesIdentification} from './partyApplication';
import {replacePaperNode,blankNode} from './paperBlankModel';
export default function PartyInlineDetails({ctx,path,title,onClose,renderField}){
 const workWindow=useWorkWindow(),windowActiveRef=useRef(workWindow.active);windowActiveRef.current=workWindow.active;
 const [editing,setEditing]=useState(false),[guard,setGuard]=useState({dirty:false,busy:false});
 const ref=useRef(null),node=paperField(ctx.spec,ctx.tree,path).node,snapshot=node?.registry_snapshot,d=snapshot?.details||{};
 useEffect(()=>{if(!workWindow.active)return;ref.current?.querySelector('textarea,input,button')?.focus();const outside=e=>{if(!windowActiveRef.current)return;const root=workWindow.rootRef.current;if(root&&!root.contains(e.target))return;if(!editing&&ref.current&&!ref.current.contains(e.target))onClose()};document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside)},[editing,workWindow.active,workWindow.rootRef]);
 function editValues(){
  return partyEditValues(paperField(ctx.spec,ctx.tree,path).schema,node);
 }
 function closeEdit(){if(!guard.busy&&(!guard.dirty||window.confirm('Yra nepritaikytų rekvizitų. Atmesti?')))setEditing(false)}
 const identityOnly=partyUsesIdentification(paperField(ctx.spec,ctx.tree,path).schema,node?.children?.find(c=>c.tag==='identificationNumber')?.text);
 const changedIdentity=snapshot&&(snapshot.eori||'')!==(node?.children?.find(c=>c.tag==='identificationNumber')?.text||'');
 const f=(suffix,label,multiline=false)=>{const p=path+'/'+suffix;if(!paperField(ctx.spec,ctx.tree,p).available||(identityOnly&&(suffix==='name[1]'||suffix.startsWith('Address['))))return null;return <label key={p}>{label}{renderField({...ctx,idPrefix:'party-expanded-'},p,label,multiline)}</label>};
 return <div ref={ref} className="party-inline-details" role="region" aria-label={title+' · išsamūs rekvizitai'} onKeyDown={e=>{if(!windowActiveRef.current)return;if(e.key==='Escape'){e.stopPropagation();if(editing)closeEdit();else onClose()}}}>
 <header><strong>{title}</strong><button type="button" onClick={onClose} aria-label="Suskleisti rekvizitus">×</button></header>
 {!ctx.readOnly&&<button type="button" onClick={()=>setEditing(true)}>Pildyti visus rekvizitus…</button>}
 {identityOnly&&<p>Pavadinimas ir adresas saugomi kortelės kopijoje; šiame pranešime teikiamas EORI. Juos keiskite pilnų rekvizitų lange.</p>}
 {changedIdentity&&<p role="status">EORI pakeistas. Žemiau rodoma ankstesnės kortelės kopija; pasirinkite naują organizaciją arba užpildykite jos rekvizitus.</p>}
 {editing&&<FieldDialog portal title={title+' – pilni rekvizitai'} className="customs-party-dialog" onClose={closeEdit}><PartyCard localOnly initialValues={editValues()} onGuard={setGuard} onCancel={()=>setEditing(false)} saveLabel="Pritaikyti blanke" saveRequest={async()=>({})} onSaved={p=>{const field=paperField(ctx.spec,ctx.tree,path);const result=applyParty(field.schema,field.node||blankNode(field.schema),p,{clearEmpty:true});ctx.onChange(replacePaperNode(ctx.spec,ctx.tree,path,result.next));setEditing(false)}}/></FieldDialog>}
 {f('name[1]','Pavadinimas',true)}{f('Address[1]/streetAndNumber[1]','Gatvė ir numeris',true)}{f('Address[1]/street[1]','Gatvė',true)}{f('Address[1]/number[1]','Namo numeris')}{f('Address[1]/country[1]','Šalis')}{f('Address[1]/postcode[1]','Pašto kodas')}{f('Address[1]/city[1]','Miestas')}
 {f('ContactPerson[1]/name[1]','Kontaktinis asmuo')}{f('ContactPerson[1]/phoneNumber[1]','Telefonas')}{f('ContactPerson[1]/eMailAddress[1]','El. paštas')}
 {snapshot&&<section aria-label="Pasirinktos registro kortelės kopija"><h4>Pasirinktos kortelės kopija</h4><p>{snapshot.name} {d.name2}</p><p>{snapshot.street} · {snapshot.country} {snapshot.postcode} {snapshot.city}</p><p>{d.representative_name||d.contact_name}</p><p>{d.representative_phone||d.phone} {d.representative_email||d.email}</p><details><summary>Visi registro rekvizitai</summary><dl>{Object.entries({company_code:'Įmonės kodas',vat_number:'PVM kodas',legal_status:'Statusas',tir_holder_id:'TIR turėtojo ID',aeo_type:'AEO',aeo_number:'AEO pažymėjimas',certificate_number:'Atstovo pažymėjimas',pm_user_code:'PM vartotojo kodas',representative_position:'Pareigos',personal_code:'Asmens kodas',passport_number:'Paso numeris',manager:'Vadovas',manager_phone:'Vadovo telefonas',bank_account:'Sąskaita',bank_code:'Banko kodas',bank_name:'Bankas',bank_name2:'Bankas (2)',notes:'Pastabos',control_note:'Pastaba loginei kontrolei'}).filter(([k])=>d[k]).map(([k,label])=><React.Fragment key={k}><dt>{label}</dt><dd>{d[k]}</dd></React.Fragment>)}</dl>{['documents','guarantees'].map(k=><div key={k}>{d[k]?.length>0&&<><strong>{k==='documents'?'Dokumentai':'Garantijos'}</strong>{d[k].map((r,i)=><p key={i}>{r.code} {r.number} {r.note}</p>)}</>}</div>)}</details><p>Kortelės kopija nekinta pakeitus bendrą registrą. Muitinės laukus redaguojate aukščiau.</p></section>}
 {!snapshot&&<p>Registro kortelė nepasirinkta. Papildomus schemos duomenis atverkite mygtuku „…“.</p>}
 </div>;
}
