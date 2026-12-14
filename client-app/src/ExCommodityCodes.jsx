import React,{useEffect,useRef,useState} from 'react';
import {apiGet} from './api';
import FieldDialog from './FieldDialog';
import {paperField} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {applyExCommodityCode,exCommoditySelectionPreview} from './exCommodityCodes';
import './ExCommodityCodes.css';

export default function ExCommodityCodes({ctx,onClose,onGoods,onSelect,initialCode='',readOnly=false}){
 const selectionOnly=typeof onSelect==='function',locked=selectionOnly?readOnly:ctx.readOnly;
 const [initial]=useState(ctx?.tree),[path]=useState(ctx?.projection.p.goods);
 const [query,setQuery]=useState(()=>selectionOnly?initialCode:paperField(ctx.spec,ctx.tree,path+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]').value+paperField(ctx.spec,ctx.tree,path+'/CommodityCode[1]/combinedNomenclatureCode[1]').value);
 const [request,setRequest]=useState(()=>({q:query,parent:'',offset:0,expanded:false}));
 const [result,setResult]=useState(null),[selected,setSelected]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [updateUnit,setUpdateUnit]=useState(false),[clearQuantity,setClearQuantity]=useState(false),[showPreview,setShowPreview]=useState(true);
 const [previewTab,setPreviewTab]=useState('description'),[notes,setNotes]=useState(null),[notesBusy,setNotesBusy]=useState(false),[notesError,setNotesError]=useState('');
 const searchInput=useRef(null),grid=useRef(null),continueAfterPage=useRef(false);
 const [searchNotice,setSearchNotice]=useState('');
 useEffect(()=>{
  const controller=new AbortController();setBusy(true);setError('');setResult(null);setSelected(null);setUpdateUnit(false);setClearQuantity(false);
  const params=new URLSearchParams({q:request.q,parent:request.parent,offset:String(request.offset),limit:'50',expanded:String(request.expanded)});
  apiGet('/api/reference-data/ex-commodity-codes?'+params,{signal:controller.signal}).then(data=>{if(!controller.signal.aborted){setResult(data);setBusy(false)}}).catch(e=>{if(!controller.signal.aborted){setError(e.message);setBusy(false)}});
  return()=>controller.abort();
 },[request]);
 useEffect(()=>{
  setNotes(null);setNotesError('');
  if(!selected?.id){setNotesBusy(false);return}
  const controller=new AbortController();setNotesBusy(true);
  apiGet('/api/reference-data/ex-commodity-codes?'+new URLSearchParams({record_id:String(selected.id)}),{signal:controller.signal}).then(data=>{
   if(!controller.signal.aborted){setNotes({recordId:selected.id,...data.notes});setNotesBusy(false)}
  }).catch(e=>{if(!controller.signal.aborted){setNotesError(e.message);setNotesBusy(false)}});
  return()=>controller.abort();
 },[selected?.id]);
 useEffect(()=>{if(continueAfterPage.current&&result?.items?.length){continueAfterPage.current=false;grid.current?.querySelector('tbody tr')?.focus()}},[result]);
 function continueSearch(){
  if(busy)return;
  if(!request.q){searchInput.current?.focus();return}
  const index=(result?.items||[]).findIndex(row=>row.id===selected?.id),next=index+1;
  if(result?.items?.[next]){setSearchNotice('');grid.current?.querySelectorAll('tbody tr')[next]?.focus()}
  else if(result?.next_offset!=null){continueAfterPage.current=true;setRequest(r=>({...r,offset:result.next_offset}))}
  else setSearchNotice('Daugiau paieškos rezultatų nėra.');
 }
 function pick(row){setSelected(row);setUpdateUnit(false);setClearQuantity(false);setError('')}
 function navigate(parent){setSearchNotice('');continueAfterPage.current=false;setQuery('');setRequest({q:'',parent,offset:0,expanded:false})}
 function up(){if(request.parent)navigate(result?.breadcrumb?.at(-2)?.path||'')}
 function search(e){e?.preventDefault();setSearchNotice('');continueAfterPage.current=false;setRequest({q:query,parent:'',offset:0,expanded:false})}
 function apply(row=selected,options={updateUnit,clearQuantity}){
  if(locked||!row?.selectable)return;
  if(selectionOnly){
   if(!Number.isSafeInteger(row.id)||row.id<1||!/^\d{8}$/.test(row.code)){setError('Pasirinkite pilną KN kodą.');return;}
   onSelect(row);onClose();return;
  }
  try{ctx.onChange(commitSupplementDraft(initial,ctx.tree,applyExCommodityCode(ctx.spec,initial,path,row,options)));onClose()}catch(e){setError(e.message)}
 }
 let preview=null,previewError='';
 if(selected?.selectable&&!selectionOnly){try{preview=exCommoditySelectionPreview(ctx.spec,initial,path,selected,{updateUnit,clearQuantity})}catch(e){previewError=e.message}}
 const keyboard=e=>{
  if(e.key==='Escape'&&request.parent){e.preventDefault();e.stopPropagation();up();return}
  if(e.ctrlKey&&e.key.toLowerCase()==='g'){e.preventDefault();continueSearch();return}
  if(e.ctrlKey&&e.key.toLowerCase()==='f'){e.preventDefault();searchInput.current?.focus()}
  if(e.ctrlKey&&e.key==='ArrowRight'){e.preventDefault();setRequest(r=>({...r,offset:0,expanded:!r.expanded}))}
 };
 const rowKey=(e,row)=>{
  if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();const rows=[...e.currentTarget.parentElement.children],i=rows.indexOf(e.currentTarget),target=rows[i+(e.key==='ArrowDown'?1:-1)];target?.focus()}
  if(e.key==='Enter'){e.preventDefault();if(row.selectable){pick(row);setShowPreview(true)}else navigate(row.path)}
  if(e.key==='ArrowRight'&&!e.ctrlKey&&row.has_children){e.preventDefault();navigate(row.path)}
  if(e.key==='ArrowLeft'&&request.parent){e.preventDefault();up()}
 };
 return <FieldDialog portal className="ex-kn-dialog" title="Prekių nomenklatūra · KN" onClose={onClose} footer={<><span>Rasta: {result?.total??0}</span><button type="button" disabled={busy||!selected?.selectable||locked||Boolean(previewError)} onClick={()=>apply()}>Pasirinkti kodą</button><button type="button" onClick={onClose}>Nutraukti</button></>}>
  <section className="ex-kn-body" onKeyDown={keyboard}>
   <div className="ex-kn-toolbar"><div><button type="button" disabled={!selected?.has_children||busy} onClick={()=>navigate(selected.path)}>↓ Gilyn</button><button type="button" disabled={!request.parent||busy} onClick={up}>↑ Aukštyn</button><button type="button" aria-pressed={request.expanded} disabled={busy} onClick={()=>setRequest(r=>({...r,offset:0,expanded:!r.expanded}))}>Išskleisti</button><small>Hierarchija</small></div>
    <form onSubmit={search}><label>Paieška <input ref={searchInput} aria-label="KN kodas arba pavadinimas" value={query} maxLength={100} onChange={e=>setQuery(e.target.value)}/></label><button type="submit" disabled={busy}>Ieškoti</button></form>
    {onGoods&&<button type="button" onClick={onGoods}>Mano prekės…</button>}
   </div>
   <nav className="ex-kn-breadcrumb" aria-label="KN hierarchija"><button type="button" onClick={()=>navigate('')}>Visi skyriai</button>{result?.breadcrumb?.map(crumb=><button type="button" key={crumb.id} title={crumb.description} onClick={()=>navigate(crumb.path)}>{crumb.display_code||crumb.description.slice(0,55)}</button>)}</nav>
   {result?.source&&<p className="ex-kn-source">{result.source.label} · atnaujinta {String(result.source.updated_at).slice(0,10)}. {result.source.notice}</p>}
   {busy&&<p role="status">Skaitomas KN klasifikatorius…</p>}{(error||previewError)&&<p role="alert">{error||previewError}</p>}
   <div ref={grid} className="ex-kn-grid"><table aria-label="KN kodų sąrašas"><colgroup><col style={{width:80}}/><col/><col style={{width:50}}/></colgroup><thead><tr><th>Kodas</th><th>Pavadinimas</th><th>Mt.vnt.</th></tr></thead><tbody>{result?.items?.map(row=><tr key={row.id} tabIndex={0} aria-selected={selected?.id===row.id} onFocus={()=>pick(row)} onClick={()=>pick(row)} onDoubleClick={()=>row.selectable?apply(row,{updateUnit:false,clearQuantity:false}):navigate(row.path)} onKeyDown={e=>rowKey(e,row)}><td>{row.display_code||'↳'}</td><td><span className={row.selectable?'':'ex-kn-heading'}>{row.description}</span>{row.has_children&&<button type="button" className="ex-kn-drill" aria-label={'Atverti '+(row.display_code||row.description)} onClick={e=>{e.stopPropagation();navigate(row.path)}}>›</button>}</td><td>{row.unit}</td></tr>)}</tbody></table>{result&&!result.items.length&&<p>Įrašų nerasta. Patikslinkite kodą arba pavadinimą.</p>}</div>
   {searchNotice&&<p role="status" className="ex-kn-source">{searchNotice}</p>}
   <div className="ex-kn-pagination"><button type="button" disabled={busy||!request.offset} onClick={()=>setRequest(r=>({...r,offset:Math.max(0,r.offset-50)}))}>Ankstesni</button><span>{result?.total?`${result.offset+1}–${result.offset+result.items.length} iš ${result.total}`:'0'}</span><button type="button" disabled={busy||result?.next_offset==null} onClick={()=>setRequest(r=>({...r,offset:result.next_offset}))}>Kiti</button><button type="button" aria-expanded={showPreview} onClick={()=>setShowPreview(v=>!v)}>Išsamus aprašymas</button></div>
   {selected&&showPreview&&<div className="ex-kn-preview"><div className="ex-kn-preview-tabs" role="tablist" aria-label="KN išsamūs duomenys">{[['description','Išsamus aprašymas'],['section','Skyriaus pastabos'],['chapter','Skirsnio pastabos']].map(([key,label])=><button type="button" role="tab" key={key} id={'ex-kn-tab-'+key} aria-controls={'ex-kn-panel-'+key} aria-selected={previewTab===key} onClick={()=>setPreviewTab(key)}>{label}</button>)}</div>
    <div role="tabpanel" id={'ex-kn-panel-'+previewTab} aria-labelledby={'ex-kn-tab-'+previewTab} className="ex-kn-preview-panel">
     {previewTab==='description'?<div className="ex-kn-full-description">{selected.ancestors.map(a=><p key={a.id}>{a.display_code} {a.description}</p>)}<p><strong>{selected.display_code} {selected.description}</strong></p>{selected.hierarchy_incomplete&&<p>Šio įrašo aukštesnės pakopos nuoroda šaltinyje nerasta.</p>}{selected.additional_units?.length>0&&<p>Kiti šaltinio vienetai: {selected.additional_units.join(', ')}</p>}</div>:<>
      {notesBusy&&<p role="status">Skaitomos klasifikatoriaus pastabos…</p>}{notesError&&<p role="alert">{notesError}</p>}
      {!notesBusy&&!notesError&&notes?.recordId===selected.id&&(notes[previewTab]?<><p className="ex-kn-notes-source">Šaltinis: {notes[previewTab].table}, kodas {notes[previewTab].key}. Šaltinio datos: {notes[previewTab].source_valid_from.slice(0,10)}–{notes[previewTab].source_valid_to.slice(0,10)}. Teisinis aktualumas nepatvirtintas.</p><div className="ex-kn-note-text">{notes[previewTab].text||'Šaltinyje pastabų teksto nėra.'}</div></>:<p>Šiam įrašui pastabų šaltinyje nerasta.</p>)}
     </>}
    </div>
    {preview&&<div className="ex-kn-changes"><p>33 kodas: <strong>{preview.codeBefore||'tuščia'} → {preview.codeAfter}</strong>. Prekės aprašymas išsaugomas.</p><label><input type="checkbox" checked={updateUnit} disabled={locked} onChange={e=>{setUpdateUnit(e.target.checked);if(!e.target.checked)setClearQuantity(false)}}/> Taikyti 41 laukelio vienetą: {preview.unitBefore||'tuščia'} → {preview.unitHint||'tuščia (KGM)'}</label>{updateUnit&&preview.quantityBefore&&<label><input type="checkbox" checked={clearQuantity} disabled={locked} onChange={e=>setClearQuantity(e.target.checked)}/> Išvalyti esamą kiekį {preview.quantityBefore}</label>}<p>Po pasirinkimo: vienetas „{preview.unitAfter||'tuščia'}“, kiekis „{preview.quantityAfter||'tuščia'}“.</p></div>}
   </div>}
  </section>
 </FieldDialog>;
}
