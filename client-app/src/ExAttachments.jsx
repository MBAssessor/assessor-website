import React,{useEffect,useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import {attachmentBase,attachmentContentUrl,attachmentLimits,attachmentMetadata,attachmentRequest,validateAttachmentFile} from './exAttachments';
import './ExRecipients.css';
import './ExAttachments.css';

// The native Failai action is declaration-wide and appears on the first goods item.
export default function ExAttachments({recordId,readOnly=false,scale=1.25,onClose}){
 const [data,setData]=useState(null),[selected,setSelected]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[revision,setRevision]=useState(0);
 const [showDetached,setShowDetached]=useState(false),[editor,setEditor]=useState(null),[file,setFile]=useState(null);
 const saved=Number.isSafeInteger(Number(recordId))&&Number(recordId)>0;
 useEffect(()=>{if(!saved)return;let alive=true;setError('');setData(null);
  attachmentRequest(attachmentBase(recordId)+'?include_detached=true').then(next=>{if(alive)setData(next)}).catch(e=>{if(alive)setError(e.message)});
  return()=>{alive=false};
 },[recordId,saved,revision]);
 const rows=(data?.items||[]).filter(r=>showDetached||!r.is_detached),active=(data?.items||[]).filter(r=>!r.is_detached).length;
 const row=rows.find(r=>r.document_id===selected),locked=readOnly||!data?.can_edit;
 const close=()=>{if(!busy)onClose()};
 const edit=item=>{if(busy)return;setError('');setFile(null);setEditor(item?{...item}:{document_type_code:'',description:''})};
 const perform=async callback=>{setBusy(true);setError('');try{await callback();setEditor(null);setFile(null);setRevision(v=>v+1)}catch(e){setError(e.message)}finally{setBusy(false)}};
 const save=()=>perform(async()=>{
  if(locked)throw new Error('Šios deklaracijos failai skirti tik peržiūrėti.');
  // Native type763COM is shown only for Transit (BdKind 4) + IsIMdas,
  // never Export (2). Keep hidden legacy metadata in the PATCH: omission
  // would use the API's empty-string default and erase the stored code.
  const values=attachmentMetadata(editor.document_type_code,editor.description);
  if(editor.document_id)await attachmentRequest(`${attachmentBase(recordId)}/${editor.document_id}`,{method:'PATCH',body:{...values,version:editor.version}});
  else{validateAttachmentFile(file);const form=new FormData();form.append('file',file);Object.entries(values).forEach(([key,value])=>form.append(key,value));await attachmentRequest(attachmentBase(recordId),{method:'POST',body:form})}
 });
 const detach=restore=>{if(!row||locked||busy)return;perform(()=>attachmentRequest(`${attachmentBase(recordId)}/${row.document_id}/${restore?'restore':'detach'}`,{method:'POST',body:{version:row.version}}))};
 const key=(e,item)=>{if(e.target!==e.currentTarget||busy)return;
  if((e.key==='Enter'||e.key==='F2')&&!locked&&!item.is_detached){e.preventDefault();edit(item)}
  if(e.key==='Insert'&&!locked&&active<attachmentLimits.maxAttachments){e.preventDefault();edit(null)}
 };
 return <>
 <ExNativeDialog title="Failai" width={625} height={625} scale={scale} className="ex-recipients-native ex-attachments" onClose={close}>
  {!saved?<div className="ex-attachments-notice"><p>{readOnly?'Failus atverkite išsaugotos deklaracijos archyvo kortelėje.':'Pirmiausia išsaugokite deklaracijos juodraštį. Tada šiame lange galėsite įkelti ir tvarkyti visos deklaracijos failus.'}</p><button type="button" onClick={close}>Grįžti į blanką</button></div>:<>
   <div className="ex-attachments-tools"><button type="button" disabled={busy||locked||active>=attachmentLimits.maxAttachments} onClick={()=>edit(null)}>Naujas</button><button type="button" disabled={busy||locked||!row||row.is_detached} onClick={()=>edit(row)}>Redaguoti</button><button type="button" disabled={busy||locked||!row||row.is_detached} onClick={()=>detach(false)}>Atsieti</button><button type="button" disabled={busy||locked||!row?.is_detached||active>=attachmentLimits.maxAttachments} onClick={()=>detach(true)}>Atkurti</button><button type="button" disabled={busy} onClick={()=>setRevision(v=>v+1)}>Atnaujinti</button></div>
   {error&&!editor&&<p role="alert" className="ex-recipient-error">{error}</p>}
   {!data&&!error&&<p role="status" className="ex-attachments-notice">Įkeliami failai…</p>}
   <div className="ex-attachments-grid"><table aria-label="Deklaracijos failai"><colgroup><col style={{width:63}}/><col style={{width:125}}/><col/></colgroup><thead><tr><th>Tipas</th><th>Pavadinimas</th><th>Aprašymas</th></tr></thead><tbody>
    {rows.map(item=><tr key={item.document_id} tabIndex={0} aria-selected={selected===item.document_id} className={item.is_detached?'ex-attachment-detached':''} onFocus={()=>setSelected(item.document_id)} onClick={()=>setSelected(item.document_id)} onDoubleClick={()=>{if(!busy&&!locked&&!item.is_detached)edit(item)}} onKeyDown={e=>key(e,item)}>
     <td title={item.mime}>{item.mime==='application/pdf'?'PDF':'IMG'}</td><td><a href={attachmentContentUrl(recordId,item.document_id)} title="Atsisiųsti failą" onDoubleClick={e=>e.stopPropagation()}>{item.filename_original}</a>{Boolean(item.is_detached)&&<span> (atsietas)</span>}</td><td title={item.description}>{item.description}</td>
    </tr>)}
   </tbody></table></div>
   <div className="ex-attachments-bottom"><label><input type="checkbox" checked={showDetached} disabled={busy} onChange={e=>setShowDetached(e.target.checked)}/> Rodyti atsietus failus</label><span>{active} iš 9 · iki 3 000 000 baitų failui</span></div>
   <p className="ex-attachments-note">Failai saugomi prie šios deklaracijos. Atsietą failą galima atkurti. Įkėlimas failų muitinei nepateikia.</p>
  </>}
  <footer><button type="button" disabled={busy} onClick={close}>Uždaryti</button></footer>
 </ExNativeDialog>
 {editor&&<ExNativeDialog title={editor.document_id?'Dokumentas – '+editor.filename_original:'Naujas dokumentas'} width={625} height={390} scale={scale} className="ex-attachment-editor" onClose={()=>{if(!busy){setEditor(null);setFile(null);setError('')}}}>
  <div className="ex-attachment-fields"><strong>Pateikiamas priedas</strong>
   {!editor.document_id&&<label>Failas:<input type="file" aria-label="Pridedamas failas" accept={attachmentLimits.extensions.join(',')} disabled={busy} onChange={e=>{setFile(e.target.files?.[0]||null);setError('')}}/></label>}
   <label>Pavadinimas:<input aria-label="Failo pavadinimas" readOnly value={editor.filename_original||file?.name||''}/></label>
   <label>Aprašymas:<textarea aria-label="Failo aprašymas" maxLength={2000} value={editor.description} disabled={busy} onChange={e=>setEditor({...editor,description:e.target.value})}/></label>
   {error&&<p role="alert" className="ex-recipient-error">{error}</p>}
  </div><footer><button type="button" disabled={busy||locked||(!editor.document_id&&!file)} onClick={save}>{busy?'Saugoma…':'Išsaugoti'}</button><button type="button" disabled={busy} onClick={()=>{setEditor(null);setFile(null);setError('')}}>Nutraukti</button></footer>
 </ExNativeDialog>}
 </>;
}
