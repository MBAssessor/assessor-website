import CustomsInstructions from './CustomsInstructions.jsx';
import SchemaTemporalField from './SchemaTemporalField';
import './ExBlankScreenLayout.css';
import Ex1CollectionReport from './Ex1CollectionReport.jsx';
import {mifOutputMetadata,editInvoiceInput} from './exMifBridge.js';
import {ex1RecipientPostcodeNotice} from './ex1EntryPolicy.js';
import {projectExporterDocuments,exporterDocumentProblemLabel} from './exporterDocuments.js';
import {useWorkingCopyAutosave,WorkingCopyPanel} from './WorkingCopyAutosave';
import {useWorkWindowGuard} from './WorkWindowContext';
import {prepareOperatorSource} from './operatorDefaults.js';
import OperatorDefaults from './OperatorDefaults.jsx';
import {initializeExMetadata,reconcileExMetadata,rebaseExInvoiceInputs} from './exEditorMetadata.js';
import {createCustomsSaveController} from './customsSaveController';
import {exSheetNavigationBlocker} from './exSheetNavigation';
import {readBrowserBdPreferences,conditionalFieldState} from './bdTypeModel';
import {initializeNewFormTree} from './newCustomsFormTree';
import {reconcileExContainerModes} from './exContainerMode';
import {ExDateDraftContext} from './ExDateField';
import useAutoFieldConditions from './useAutoFieldConditions';
import {useAuth} from './auth';
import {exportHeaderLayout,replaceExportParent} from './exportHeaderLayout';
import {layoutFields,headerAreas,headerArea} from './declarationLayout';
import InactiveDeclarationField from './InactiveDeclarationField';
import ExportGeneralWindow from './ExportGeneralWindow';
import DeclarationBlank from './DeclarationBlank';
import ValidationReport from './ValidationReport';
import {focusCustomsField} from './focusCustomsField';
import {copyGoodsItem} from './copyGoodsItem';
import {documentCodelist} from './documentCodelists';
import DocumentGroupWindow from './DocumentGroupWindow';
import {documentWindowTags,documentColumns,documentCellEditable} from './documentSummary';
import {goodsItemLayout} from './goodsItemLayout';
import {importHeaderLayout,replaceHeaderParent} from './importHeaderLayout';
import {presentationSpec,displayFields,goodsTags,traditionalBox} from './customsPresentation';
import './CustomsForm.css';
import FieldNavigator from './FieldNavigator';
import GoodsNavigator from './GoodsNavigator';
import GoodsOverview from './GoodsOverview';
import FieldCodeChoices from './FieldCodeChoices';
import PartyPicker from './PartyPicker';
import {ExporterArchiveGate} from './ExporterApproval.jsx';
import {partyFields} from './partyApplication';
import React,{useEffect,useState,useRef,useMemo} from 'react';
import {apiGet,apiPost} from './api';

import {emptyNode} from './customsTree';
import {moveSupportingDocument} from './moveSupportingDocument';
import {transferTargets,undoDocumentTransfer} from './transferDocument';
import DocumentTransferDialog from './DocumentTransferDialog';
import {editOptionalSupportingDate} from './optionalSupportingDate';
import FieldDialog from './FieldDialog';
import {fieldHelpHotkeyAllowed} from './fieldHelpHotkey';
import DeliveryTermsCopy from './DeliveryTermsCopy.jsx';
import {applyDeliveryTermsCopy} from './deliveryTermsCopy.js';
import ExchangeRateApply from './ExchangeRateApply.jsx';
import {setValuationFxContext} from './valuationFxContext.js';
import ExMifEditor,{ExMifContext} from './ExMifEditor.jsx';
import ExAdditionalCosts from './ExAdditionalCosts.jsx';
import {copyExDraft,setManualCosts,setMifInvoice} from './exEditorMetadata.js';
import ProcedurePreferenceApply from './ProcedurePreferenceApply.jsx';
export {emptyNode};
function catalogNode(s){return {tag:s.tag,text:'',children:s.children.map(catalogNode)}}
function BoxReference({spec,s,path}){
 const number=traditionalBox(spec,s,path);
 return number?<span className="customs-box-reference" title="Tradicinio BD langelio orientyras. Taikymo sąlygas nustato šio pranešimo DE ir taisyklės.">BD {number}</span>:null;
}
function FieldConditions({items}){
 const labels={required:'Privaloma pagal sąlygą',prohibited:'Negalima pildyti pagal sąlygą',optional:'Pasirenkama pagal šią taisyklę',alternative:'Vienas iš pildymo variantų',constraint:'Sąryšio patikra',pending:'Sąlygai nustatyti trūksta duomenų'};
 return items.map((item,i)=><div key={item.rules.join(',')+i} className={'customs-condition condition-'+item.status} data-condition={item.status}>
  <strong>{labels[item.status]||item.status}</strong><p>{item.reason}</p>
  <small>{item.rules.join(', ')} · iMDAS 3.10, III tomas, p. {item.source_pages.join(', ')}</small>
 </div>);
}
function Help({s,spec,readOnly=false}){
 const [open,setOpen]=useState(false);
 const ref=useRef(null), keyboardAllowed=!readOnly&&fieldHelpHotkeyAllowed(spec,s);
 useEffect(()=>{
  const field=ref.current?.closest('.customs-field');
  if(!keyboardAllowed||!field)return;
  let keyboardOpened=false;
  const close=()=>{if(!keyboardOpened)return;keyboardOpened=false;setOpen(false);if(ref.current)ref.current.open=false};
  const key=e=>{
   if(e.key==='Escape'&&keyboardOpened){e.preventDefault();e.stopPropagation();close();return}
   if(e.key!=='F2'||!e.target.matches('input,select,textarea')||e.target.disabled||e.target.readOnly)return;
   e.preventDefault();e.stopPropagation();keyboardOpened=true;ref.current.open=true;setOpen(true);
  };
  const focusout=e=>{if(!field.contains(e.relatedTarget))close()};
  const visibility=()=>{if(document.hidden)close()};
  field.addEventListener('keydown',key);field.addEventListener('focusout',focusout);
  window.addEventListener('blur',close);document.addEventListener('visibilitychange',visibility);
  return()=>{close();field.removeEventListener('keydown',key);field.removeEventListener('focusout',focusout);window.removeEventListener('blur',close);document.removeEventListener('visibilitychange',visibility)};
 },[keyboardAllowed]);
 return <details ref={ref} className="customs-field-help"><summary>Pildymo sąlygos</summary>{keyboardAllowed&&<small>F2 – šio lauko pagalba · Esc – užverti</small>}<small style={{display:'block',color:'#cbd5e1'}}>{s.de&&`DE ${s.de} · `}{s.min?'Privalomas naudojamoje grupėje':s.status==='D'?'Priklauso nuo sąlygų':'Pasirenkamas pagal struktūrą'}{s.codelist&&` · Sąrašas ${s.codelist}`}</small>
 {(s.rules.length>0||s.description||s.facets)&&<><button type="button" onClick={()=>setOpen(!open)} style={{padding:'3px 7px',fontSize:12}}>Lauko sąlygos ir formatas</button>{open&&<div style={{padding:10,border:'1px solid #64748b',margin:'8px 0',overflowWrap:'anywhere'}}>
 <p>{s.description||s.tag} {s.source_page&&`· specifikacijos p. ${s.source_page}`}</p>
 {s.facets&&<p>Formatas: {Object.entries(s.facets).map(([k,v])=>`${k}: ${Array.isArray(v)?v.join(', '):v}`).join(' · ')}</p>}
 {s.rules.map(r=><div key={r}><strong>{r}</strong>{spec.deferred_rules?.includes(r)&&<p>Šios versijos taisyklė taikoma nuo {spec.deferred_until}.</p>}<pre style={{whiteSpace:'pre-wrap',fontFamily:'inherit'}}>{spec.rules[r]||'Taisyklės paaiškinimą žr. nurodytoje muitinės specifikacijoje. Automatiškai nepatikrinta.'}</pre></div>)}
 </div>}</>}
 </details>;
}
export function FormFields({schema,node,onChange,spec,readOnly=false,busy=false,context=null,level=0,root=node,goods=null,issues=[],fieldConditions=[],path="Declaration",visibleTags=null,omitPaths=[],onTransfer,compact=false,inactiveLabels={}}){
 const mifEditor=React.useContext(ExMifContext);
 const [pendingRemoval,setPendingRemoval]=useState(null);
 const children=node.children||[];
 const informationRemoval=pendingRemoval?.kind==='information';
 const removalStale=informationRemoval&&(pendingRemoval.beforeRoot!==root||pendingRemoval.context!==context||children[pendingRemoval.index]!==pendingRemoval.node||JSON.stringify(pendingRemoval.node)!==pendingRemoval.signature);
 function confirmRemoval(){
  const selected=pendingRemoval;
  if(informationRemoval&&(readOnly||busy||removalStale))return;
  setPendingRemoval(null);
  if(!selected||readOnly||children[selected.index]!==selected.node||children.filter(n=>n.tag===selected.tag).length<=selected.min)return;
  onChange({...node,children:children.filter((_,i)=>i!==selected.index)});
 }
 const blocks=visibleTags===null?goodsItemLayout(spec,schema):[];
 if(blocks.length){
  const assigned=new Set(blocks.flatMap(b=>b.tags));
  const remaining=schema.children.filter(s=>!assigned.has(s.tag)).map(s=>s.tag);
  const shared={schema,node,onChange,spec,readOnly,busy,context,level,root,goods,issues,fieldConditions,path,omitPaths,onTransfer};
  return <div className="customs-goods-blank" aria-label={spec.id==='ex-ie515-3.10'?'Eksporto prekės kortelė':'Importo prekės kortelė'}>
   {spec.id==='ex-ie515-3.10'&&<ExMifEditor path={path}/>}
   <div className="customs-goods-layout">{blocks.map(b=><section key={b.area} className={'customs-goods-block goods-block-'+b.area} aria-label={b.title}><h4>{b.title}</h4><FormFields {...shared} visibleTags={b.slots} inactiveLabels={b.inactiveLabels}/></section>)}</div>
   {remaining.length>0&&<section className="customs-goods-other"><h4>Kiti prekės duomenys</h4><FormFields {...shared} visibleTags={remaining}/></section>}
  </div>;
 }
 function replace(index,value){const next=[...children];next[index]=value;onChange({...node,children:next})}
 const available=schema.children.filter(s=>(readOnly||!s.system)&&!omitPaths.includes(path+'/'+s.tag));
 const fields=visibleTags?layoutFields(available,visibleTags,inactiveLabels):displayFields({...schema,children:available},spec);
 return <><div className="customs-fields" data-parent={schema.tag}>{fields.map(s=>{
  if(s.inactive)return <InactiveDeclarationField key={s.tag} tag={s.tag} label={s.label} spec={spec}/>;
  const boundList=documentCodelist(spec.id,s.path);
  if(boundList)s={...s,codelist:boundList};
  const fieldPath=path+'/'+s.tag+'[1]';
  const fieldIssues=issues.filter(x=>x.path===fieldPath||x.path===path+'/'+s.tag);
  const conditions=fieldConditions.filter(x=>x.path===fieldPath||x.path===path+'/'+s.tag);
  const rows=children.map((n,i)=>({n,i})).filter(x=>x.n.tag===s.tag);
  function add(){let next=[...children];const order=schema.children.findIndex(c=>c.tag===s.tag);let idx=next.findIndex(n=>schema.children.findIndex(c=>c.tag===n.tag)>order);if(idx<0)idx=next.length;next.splice(idx,0,emptyNode(s));onChange({...node,children:next})}
  function copyItem(index){const copied=copyGoodsItem(rows[index].n,rows.map(r=>r.n),s);mifEditor?.noteGoodsCopy(rows[index].n,copied);const next=[...children];next.splice(rows.at(-1).i+1,0,copied);onChange({...node,children:next})}
  function moveDocument(index,direction){
   if(s.tag!=='SupportingDocument'||spec.id!=='ex-ie515-3.10'||spec.mode!=='new_declaration')return;
   const next=moveSupportingDocument(node,index,direction,{readOnly});
   if(next!==node)onChange(next);
  }
  if(!s.children.length){
   const row=rows[0],value=row?.n.text||'';
   const conditionState=conditionalFieldState(fieldConditions,fieldPath,value);
   function changeValue(value){
    if(readOnly||busy||conditionState.disabled)return;
    const optionalDate=s.tag==='dateOfValidity'?editOptionalSupportingDate(spec,schema,node,path,value):null;
    if(optionalDate){onChange(optionalDate);return}
    if(row)replace(row.i,{...row.n,text:value});
    else onChange({...node,children:[...children,{tag:s.tag,text:value,children:[]}]});
   }
   return <React.Fragment key={s.tag}>{s.sectionTitle&&<h4 className="customs-section-title">{s.sectionTitle}</h4>}<div id={'field-'+fieldPath} tabIndex={-1} className={'customs-field'+(compact?' customs-grid-field':'')} data-tag={s.tag}><label style={{display:'block',fontWeight:600}}><BoxReference spec={spec} s={s} path={path}/>{s.label}{s.min?' *':''}{s.system?' · valdo sistema':''}
    {readOnly?<div style={{fontWeight:400,padding:6}}>{value||(s.system?'Tvarko sistema; žr. kortelės duomenis':'Neužpildyta')}</div>:s.facets?.enumeration?<select disabled={busy||conditionState.disabled} value={value} onChange={e=>changeValue(e.target.value)}><option value="">Pasirinkite</option>{s.facets.enumeration.map(v=><option key={v}>{v}</option>)}</select>:['date','dateTime'].includes(s.facets?.base)?<SchemaTemporalField kind={s.facets.base} value={value} contextKey={spec.id+':'+fieldPath} inputProps={{'aria-label':s.label,disabled:busy||conditionState.disabled}} onChange={changeValue}/>:<input disabled={busy||conditionState.disabled} value={value} aria-keyshortcuts={fieldHelpHotkeyAllowed(spec,s)?'F2':undefined} style={{display:'block',width:'100%',boxSizing:'border-box',marginTop:4,padding:8}} onChange={e=>changeValue(e.target.value)}/>}</label>{fieldIssues.map((x,i)=><p key={i} role="alert" style={{color:'#fecaca'}}>{x.message}</p>)}{compact?<details className="customs-grid-help"><summary>Sąlygos ir pagalba</summary><FieldConditions items={conditions}/><Help s={s} spec={spec} readOnly={readOnly}/></details>:<><FieldConditions items={conditions}/><Help s={s} spec={spec} readOnly={readOnly}/></>}{!readOnly&&!conditionState.disabled&&s.codelist&&s.codelist!=='-'&&<FieldCodeChoices qualifier={children.find(c=>c.tag==='ccQualifier')?.text||''} schema={s} spec={spec} busy={busy} context={context} root={root} goods={goods} value={value} onChange={changeValue}/>}</div></React.Fragment>;
  }
  const documentGrid=['im-ie415-3.10','ex-ie515-3.10'].includes(spec.id)&&spec.mode==='new_declaration'&&documentWindowTags.includes(s.tag);
  const inlineTags=n=>documentGrid?documentColumns(s).filter(c=>documentCellEditable(s,n,c.tag,{readOnly})).map(c=>c.tag):[];
  const groupContent=<>
   <FieldConditions items={conditions}/><Help s={s} spec={spec} readOnly={readOnly}/>{fieldIssues.map((x,i)=><p key={i} role="alert">{x.message}</p>)}
   {!rows.length&&<p>Grupė dar nepridėta.{s.status==='D'||s.rules.length?' Patikrinkite jos taikymo sąlygas.':''}</p>}
   {React.createElement(goodsTags.includes(s.tag)?GoodsNavigator:React.Fragment,goodsTags.includes(s.tag)?{path,rows,tag:s.tag,onAdd:!readOnly?add:undefined,canAdd:rows.length<s.max,onCopy:!readOnly&&['im-ie415-3.10','ex-ie515-3.10'].includes(spec.id)&&s.tag==='GoodsItem'?copyItem:undefined}:null,rows.map(({n,i},j)=><section key={i} id={'field-'+path+'/'+s.tag+`[${j+1}]`} tabIndex={-1} style={{borderTop:j?'1px solid #64748b':undefined,padding:8}}>
    {s.max>1&&<h4>{s.label} #{j+1}</h4>}
    {partyFields.includes(s.tag)&&<PartyPicker readOnly={readOnly} schema={s} node={n} onChange={v=>replace(i,v)}/>}
    <FormFields schema={s} node={n} onChange={v=>replace(i,v)} spec={spec} readOnly={readOnly} busy={busy} context={context} level={level+1} root={root} goods={goodsTags.includes(s.tag)?n:goods} issues={issues} fieldConditions={fieldConditions} omitPaths={[...omitPaths,...inlineTags(n).map(tag=>path+'/'+s.tag+`[${j+1}]/`+tag)]} onTransfer={onTransfer} path={path+'/'+s.tag+`[${j+1}]`}/>
    {!readOnly&&rows.length>s.min&&<button type="button" onClick={()=>{
     if(s.tag==='AdditionalInformation'&&spec.id==='ex-ie515-3.10'&&spec.mode==='new_declaration'){
      if(!busy)setPendingRemoval({kind:'information',index:i,node:n,tag:s.tag,min:s.min,beforeRoot:root,context,signature:JSON.stringify(n)});
     }else if(s.tag==='GoodsItem')setPendingRemoval({index:i,node:n,tag:s.tag,min:s.min});
     else onChange({...node,children:children.filter((_,k)=>k!==i)});
    }}>Pašalinti šią grupę</button>}
   </section>))}
   {!readOnly&&rows.length<s.max&&<button type="button" disabled={conditions.some(c=>c.status==='prohibited')} onClick={add}>Pridėti: {s.label}</button>}
  </>;
  const heading=<><BoxReference spec={spec} s={s} path={path}/>{s.label}{s.min?' *':''} · {rows.length} {s.max>1?`/ ${s.max}`:''}</>;
  if(documentGrid)return <React.Fragment key={s.tag}>{s.sectionTitle&&<h4 className="customs-section-title">{s.sectionTitle}</h4>}<section className="customs-group" data-tag={s.tag} id={'field-'+path+'/'+s.tag} tabIndex={-1}><DocumentGroupWindow title={s.label} path={path+'/'+s.tag} count={rows.length} schema={s} rows={rows} issues={issues} profileId={spec.id} readOnly={readOnly} onAdd={add} renderCell={!readOnly?(index,column)=>{const row=rows[index];return documentCellEditable(s,row?.n,column.tag,{readOnly})?<FormFields schema={s} node={row.n} onChange={v=>replace(row.i,v)} spec={spec} busy={busy} context={context} root={root} goods={goods} issues={issues} fieldConditions={fieldConditions} path={path+'/'+s.tag+`[${index+1}]`} visibleTags={[column.tag]} compact/>:null}:undefined} transferLabel={s.tag==='AdditionalInformation'?(path==='Declaration/GoodsShipment[1]'?'Į prekę':'Į siuntą'):s.tag==='SupportingDocument'&&transferTargets(root,path,s.tag).some(t=>/\/GoodsItem\[/.test(t.path))?'Į siuntą ar kitą prekę':undefined} onMove={!readOnly&&spec.id==='ex-ie515-3.10'&&s.tag==='SupportingDocument'?moveDocument:undefined} onTransfer={!readOnly&&spec.id==='ex-ie515-3.10'&&onTransfer&&transferTargets(root,path,s.tag).length?index=>onTransfer({sourcePath:path,tag:s.tag,sourceIndex:index}):undefined} onChangeCategory={!readOnly&&spec.id==='ex-ie515-3.10'&&s.tag==='SupportingDocument'&&onTransfer&&/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[\d+\]$/.test(path)?index=>onTransfer({kind:'category',sourcePath:path,tag:s.tag,sourceIndex:index}):undefined}>{groupContent}</DocumentGroupWindow></section></React.Fragment>;
  return <React.Fragment key={s.tag}>{s.sectionTitle&&<h4 className="customs-section-title">{s.sectionTitle}</h4>}<details className="customs-group" data-tag={s.tag} id={'field-'+path+'/'+s.tag} tabIndex={-1} open={rows.length>0||(spec.id==='ex-ie515-3.10'&&s.tag==='Carrier')}><summary style={{cursor:'pointer',fontWeight:700}}>{heading}</summary>{groupContent}</details></React.Fragment>;
 })}</div>{pendingRemoval&&<FieldDialog title={informationRemoval?'Šalinti papildomą informaciją?':'Dėmesio'} closeLabel="Nutraukti" onClose={()=>setPendingRemoval(null)}>
  {informationRemoval?<><p>Bus pašalinta tik ši papildomos informacijos eilutė.</p><dl><dt>Kodas</dt><dd>{pendingRemoval.node.children.find(n=>n.tag==='code')?.text||'Neužpildyta'}</dd><dt>Tekstas</dt><dd>{pendingRemoval.node.children.find(n=>n.tag==='text')?.text||'Neužpildyta'}</dd></dl>{removalStale&&<p role="alert">Blankas arba jo versija pasikeitė. Nutraukite ir pasirinkite eilutę iš naujo.</p>}</>:<p>Ar tikrai norite pašalinti prekę?</p>}
  <button type="button" disabled={informationRemoval&&(readOnly||busy||removalStale)} onClick={confirmRemoval}>{informationRemoval?'Šalinti':'Tęsti'}</button>
 </FieldDialog>}</>
}
export default function CustomsForm({profileId,initialTree,initialGoodsIdentity,initialMifInvoice,initialEditorMetadata=null,initialCosts,initialValuationFxContext,initialXmlSenderRole=null,importSource=null,preparationSource=null,preparationUpdate=null,recordId,savedLrn='',registryClientId=null,baseDatasetId,readOnly=false,messageMode=false,startMode=false,onSaved,onCancel,navigationRequest,onCopyCreated,workingCopyEnabled=true,onRequestEdit=null}){
 const {me,loading:authLoading}=useAuth();
 const formContext=useMemo(()=>({}),[profileId,initialTree,initialGoodsIdentity,initialMifInvoice,initialEditorMetadata,initialCosts,initialValuationFxContext,importSource,preparationSource,preparationUpdate,recordId,savedLrn,registryClientId,baseDatasetId,readOnly,messageMode,startMode,me?.id,me?.client_id,me?.role_name,authLoading]);
 const restoredEditor=useRef(null);
 const [restoredSources,setRestoredSources]=useState(null);
 const [advancedOpen,setAdvancedOpen]=useState(false),[transfer,setTransfer]=useState(null),[transferUndo,setTransferUndo]=useState(null),[draftCopy,setDraftCopy]=useState(null),[copyNotice,setCopyNotice]=useState('');
 const pendingGoodsCopies=useRef(new WeakMap());
 const initialShipmentEditor=useMemo(()=>(initialGoodsIdentity||initialEditorMetadata?.goods_identity_v1)&&initialTree?{tree:initialTree,metadata:initializeExMetadata(initialTree,initialEditorMetadata||{goods_identity_v1:initialGoodsIdentity,mif_item_invoice_v1:initialMifInvoice,mif_non_insurance_costs_v1:initialCosts,valuation_fx_context_v1:initialValuationFxContext})}:null,[formContext]);
 const shipmentEditor=restoredEditor.current||initialShipmentEditor;
 const key=useMemo(()=>crypto.randomUUID(),[formContext]);
 const [loadedContext,setLoadedContext]=useState(null);
 const [contractNotice,setContractNotice]=useState('');
 const [spec,setSpec]=useState(null),[tree,setTree]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[report,setReport]=useState(null),[reason,setReason]=useState('Tęsiamas juodraščio pildymas'),[lrn,setLrn]=useState(''),[dirty,setDirty]=useState(false),[savedAt,setSavedAt]=useState('');
 const [xmlSenderRole,setXmlSenderRole]=useState(initialXmlSenderRole||'');
 const [saveOutcomeUnknown,setSaveOutcomeUnknown]=useState(false);
 const displayLrn=recordId?savedLrn:lrn;
 const autoConditions=useAutoFieldConditions(spec,tree,readOnly);
 const activeConditions=report?.field_conditions||autoConditions.conditions;
 const postcodeNotice=ex1RecipientPostcodeNotice(spec?.id,activeConditions);
 const formRef=useRef(null),unloadWarning=useRef(null);
 const [dateDrafts,setDateDrafts]=useState({}),hasDateDrafts=Object.keys(dateDrafts).length>0;
 const setDateDraft=(id,value)=>setDateDrafts(before=>{if(value)return {...before,[id]:value};if(!Object.hasOwn(before,id))return before;const next={...before};delete next[id];return next});
 useEffect(()=>setDateDrafts({}),[formContext]);
 const [sidebarOpen,setSidebarOpen]=useState(false),sidebarId=React.useId();
 const autosaveEligible=workingCopyEnabled&&!readOnly&&!messageMode&&spec?.mode==='new_declaration';
 const autosave=useWorkingCopyAutosave({formKey:formContext,profileId,
  mode:startMode?'start':recordId?'edit':'new',recordId:recordId??null,baseDatasetId:startMode?null:baseDatasetId??null,
  ready:loadedContext===formContext&&!!spec&&!!tree&&!authLoading,enabled:autosaveEligible,readOnly:workingCopyEnabled&&readOnly&&!messageMode&&spec?.mode==='new_declaration',
  content:{declaration:tree,editor_metadata:shipmentEditor?.metadata||{},xml_sender_role:xmlSenderRole||null,reason,
   import_source:restoredSources?restoredSources.import_source:importSource||null,
   preparation_source:restoredSources?restoredSources.preparation_source:preparationSource||null},
  editorState:{date_drafts:dateDrafts},
  onRestore:(content,editorState)=>{
   restoredEditor.current={tree:content.declaration,metadata:content.editor_metadata||{}};
   setTree(content.declaration);setReason(content.reason);setXmlSenderRole(content.xml_sender_role||'');
   setDateDrafts(editorState.date_drafts||{});setRestoredSources({import_source:content.import_source,preparation_source:content.preparation_source});
   setTransfer(null);setTransferUndo(null);pendingGoodsCopies.current=new WeakMap();setDirty(true);setReport(null);
  },
  onArchived:async result=>{
   const warn=unloadWarning.current;if(warn){window.removeEventListener('beforeunload',warn);unloadWarning.current=null;}
   setDirty(false);setTransferUndo(null);setSavedAt(new Date().toLocaleTimeString('lt-LT'));await onSaved?.({...result,id:result.record_id});
  },
 });
 const unsavedWorking=!readOnly&&(autosaveEligible?(autosave.unsynced||(!autosave.enabled&&(dirty||hasDateDrafts))):(dirty||hasDateDrafts));
 useEffect(()=>{let alive=true;setLoadedContext(null);setAdvancedOpen(false);setTransfer(null);setTransferUndo(null);setDraftCopy(null);setCopyNotice('');pendingGoodsCopies.current=new WeakMap();restoredEditor.current=null;setRestoredSources(null);setSpec(null);setTree(null);setError('');setReport(null);setDirty(false);setSavedAt('');setBusy(false);setXmlSenderRole(initialXmlSenderRole||'');
  Promise.all([apiGet(`/api/record-templates/forms/catalog/${encodeURIComponent(profileId)}`),!recordId&&!readOnly&&!messageMode?apiGet('/api/declaration-preferences/me').catch(()=>null):Promise.resolve(null)]).then(([s,staffPreferences])=>{if(alive){setLoadedContext(formContext);setSpec(presentationSpec(s));const next=prepareOperatorSource(initializeNewFormTree(s,initialTree||(readOnly?catalogNode(s.tree):s.blank),{recordId,readOnly,messageMode,preferences:readBrowserBdPreferences(me?.client_id,me?.id),staffPreferences}),s,{recordId,readOnly});if(s.id==='ex-ie515-3.10'&&s.mode==='new_declaration')restoredEditor.current={tree:next,metadata:initializeExMetadata(next,initialEditorMetadata||{goods_identity_v1:initialGoodsIdentity,mif_item_invoice_v1:initialMifInvoice,mif_non_insurance_costs_v1:initialCosts,valuation_fx_context_v1:initialValuationFxContext})};setTree(next)}}).catch(e=>{if(alive)setError(e.message)});
  if(!recordId&&!readOnly)apiGet('/api/record-templates/next-lrn').then(n=>{if(alive)setLrn(n.lrn)}).catch(()=>{});
  return()=>{alive=false};
 },[formContext]);
 useEffect(()=>{
  if(!unsavedWorking&&!saveOutcomeUnknown&&!autosave.pending&&!autosave.state.busy)return;
  const warn=e=>{e.preventDefault();e.returnValue=''};
  unloadWarning.current=warn;window.addEventListener('beforeunload',warn);
  return()=>{window.removeEventListener('beforeunload',warn);if(unloadWarning.current===warn)unloadWarning.current=null};
 },[unsavedWorking,saveOutcomeUnknown,autosave.pending,autosave.state.busy]);
 function cancel(){if(saveOutcomeUnknown||controller.current?.pending()||autosave.pending||autosave.state.busy){setError('Palaukite ir sutikrinkite išsaugojimo rezultatą prieš uždarydami blanką.');return;}if(!unsavedWorking||window.confirm('Yra neišsaugotų pakeitimų. Uždaryti jų neišsaugojus?'))onCancel?.()}
 function goToIssue(path){
  const event=new CustomEvent('customs-field-navigation',{detail:path});
  formRef.current?.dispatchEvent(event);
  if(!event.paperHandled)requestAnimationFrame(()=>focusCustomsField(formRef.current,path));
 }
 useEffect(()=>{
  if(!navigationRequest||!readOnly||profileId!=='ex-ie515-3.10'||navigationRequest.recordId!==recordId||navigationRequest.datasetId!==baseDatasetId)return;
  const frame=requestAnimationFrame(()=>goToIssue(navigationRequest.path));
  return()=>cancelAnimationFrame(frame);
 },[navigationRequest,recordId,baseDatasetId,readOnly,profileId]);
 function datesReady(){if(!hasDateDrafts)return true;const pending=formRef.current?.querySelector('[data-ex-date-pending="true"]');pending?.focus();pending?.reportValidity();setError('Užbaikite 50 arba 54 laukelio datos įvedimą pagrindiniame blanke. Esc atšaukia nebaigtą pakeitimą.');return false}
 async function check(){
  if(checkPending.current||controller.current.pending()||!datesReady())return;
  const opened=formContext,openedTree=tree;checkPending.current=true;setSidebarOpen(true);setBusy(true);setError('');
  try{const result=readOnly&&recordId&&baseDatasetId&&profileId==='ex-ie515-3.10'?await apiGet(`/api/record-templates/${recordId}/collection-check?expected_dataset_id=${baseDatasetId}`):await apiPost('/api/record-templates/forms/check',{request_id:key,profile_id:profileId,declaration:tree});if(latest.current.context===opened&&latest.current.tree===openedTree)setReport(result)}
  catch(e){if(latest.current.context===opened)setError(e.message)}
  finally{checkPending.current=false;if(latest.current.context===opened)setBusy(false);else if(formRef.current)refreshSaveState(v=>v+1)}
 }
 const latest=useRef(null),checkPending=useRef(false),controller=useRef(null);
 const [,refreshSaveState]=useState(0);
 latest.current={context:formContext,ready:loadedContext===formContext,spec,tree,readOnly,
  authReady:!authLoading&&me?.id!=null&&(Boolean(recordId)||me?.client_id!=null),busy:busy||checkPending.current,
  editorMetadata:shipmentEditor?.metadata,profileId,recordId,baseDatasetId,startMode,messageMode,importSource,preparationSource,preparationUpdate,requestId:key,reason,hasDateDrafts,onSaved,xmlSenderRole};
 if(!controller.current)controller.current=createCustomsSaveController({
  current:()=>({...latest.current,form:formRef.current}),
  blocker:s=>exSheetNavigationBlocker(s.form,{pendingDates:s.hasDateDrafts}),
  blur:s=>{const active=s.form?.ownerDocument?.activeElement;if(s.form?.contains(active))active.blur?.()},
  settle:()=>new Promise(resolve=>requestAnimationFrame(resolve)),
  submit:async(path,body)=>{try{const result=await apiPost(path,body);setSaveOutcomeUnknown(false);return result}catch(e){if(!e?.status||e.status>=500||e.status===408)setSaveOutcomeUnknown(true);throw e}},
  changed:()=>refreshSaveState(v=>v+1),
  failed:(e,alreadySaved)=>setError(alreadySaved?'Juodraštis išsaugotas, bet jo atverti nepavyko. Patikrinkite deklaracijų archyvą. '+e.message:e.status===409?'Archyvo versija pasikeitė. Jūsų įvestis liko šiame lange. Prieš išsaugodami suderinkite ją su naujausia versija.':e.message),
  succeeded:async(result,snapshot)=>{
   // onSaved may navigate synchronously before React cleans up the dirty
   // effect. Remove only this form's warning after confirmed persistence.
   const warn=unloadWarning.current;
   if(warn){window.removeEventListener('beforeunload',warn);unloadWarning.current=null}
   setDirty(false);setSavedAt(new Date().toLocaleTimeString('lt-LT'));await snapshot.onSaved?.(result);
  },
 });
 useEffect(()=>{controller.current.setMounted(true);refreshSaveState(v=>v+1);return()=>controller.current.setMounted(false)},[]);
 const saveAction=useRef(null);saveAction.current=save;
 useEffect(()=>{
  const form=formRef.current;
  const handle=event=>{if(event.target!==form)return;event.saveHandled=true;saveAction.current?.()};
  form?.addEventListener('customs-save-request',handle);
  return()=>form?.removeEventListener('customs-save-request',handle);
 },[]);
 function save(){setError('');return autosaveEligible?autosave.flush():controller.current.request()}
 function archiveCurrent(){if(datesReady())return autosave.archive();}
 const saveState=autosaveEligible?(!autosave.enabled||autosave.error||autosave.state.uncertain?'blocked':autosave.state.busy||autosave.state.archivePending?'busy':'ready'):controller.current.state();
 const savePending=autosaveEligible?autosave.state.archivePending:saveState==='busy';
 const working=busy||controller.current.phase()==='saving'||autosave.blocking||autosave.state.archivePending;
 const workspaceGuard=useWorkWindowGuard({dirty:unsavedWorking,busy:controller.current.phase()==='saving'||autosave.state.busy,pending:saveOutcomeUnknown||controller.current.pending()||autosave.pending,label:'Deklaracijos forma'});
 const isExport=spec?.id==='ex-ie515-3.10';
 const paperMode=spec?.mode==='new_declaration';
 const header=spec&&tree?(isExport?exportHeaderLayout(spec,tree):importHeaderLayout(spec,tree)).sort((a,b)=>headerAreas.indexOf(headerArea(a.area))-headerAreas.indexOf(headerArea(b.area))):[];
 const headerPaths=header.flatMap(b=>b.tags.map(tag=>b.path+'/'+tag));
 const generalBlocks=header.filter(b=>b.window==='mdas');
 function changeTree(t,{syncContract=false,invoiceInputs,preserveProjection=false}={}){
  try{
   const projected=preserveProjection?{next:t,conflicts:[],added:0}:projectExporterDocuments(t,tree,spec,{force:syncContract});
   const next=preserveProjection?t:reconcileExContainerModes(spec,tree,projected.next,{readOnly});
   setContractNotice(projected.conflicts.length?'Sutarties automatiškai perkelti nepavyko: '+projected.conflicts.map(exporterDocumentProblemLabel).join('; ')+'. Esami dokumentai nepakeisti.':projected.added?`Iš eksportuotojo registro pridėta 9L32 sutarčių: ${projected.added}. Patikrinkite dokumentus prie prekių.`:'');
   if(shipmentEditor){if(Object.keys(shipmentEditor.metadata||{}).length)shipmentEditor.metadata=reconcileExMetadata(shipmentEditor.tree,next,shipmentEditor.metadata,{copies:pendingGoodsCopies.current,invoiceInputs:rebaseExInvoiceInputs(t,next,invoiceInputs)});shipmentEditor.tree=next}
   pendingGoodsCopies.current=new WeakMap();setTree(next);setDirty(true);setReport(null);
  }catch(e){pendingGoodsCopies.current=new WeakMap();setError(e.message)}
 }
 const editorMetadata=shipmentEditor?.metadata,editorState={current:shipmentEditor};
 const deliveryContext=JSON.stringify([profileId,recordId,baseDatasetId,messageMode,startMode]);
 const setCheckedReport=()=>setReport(null);
 const setEditorMetadata=metadata=>{if(shipmentEditor)shipmentEditor.metadata=metadata;setDirty(true);refreshSaveState(v=>v+1)};
 function applyRate(value,snapshot){
  try{
   if(readOnly||working||messageMode||snapshot.context!==deliveryContext||editorState.current?.tree!==snapshot.tree||editorState.current?.metadata!==snapshot.metadata)throw Error('Blankas pasikeitė. Atverkite kurso kontekstą iš naujo.');
   const result=setValuationFxContext(editorMetadata,tree,value);
   if(result.changed){editorState.current={tree,metadata:result.metadata};setEditorMetadata(result.metadata);setDirty(true);setReason('Preliminari kurso data ir šaltinis');setCheckedReport(previous=>previous?{...previous,invalidated:true}:null)}
   return {ok:true,changed:result.changed};
  }catch(error){return {ok:false,error:error.message}}
 }
 function applyDeliveryCopy(proposal,context,countryCodes){
  if(context!==deliveryContext)return {ok:false,error:'Blanko versija pasikeitė. Pasirinkite kopijavimo šaltinį iš naujo.'};
  const result=applyDeliveryTermsCopy(tree,spec,proposal,{readOnly,working,confirmed:true,countryCodes});
  if(result.ok&&result.changed)changeTree(result.tree);
  return result;
 }
 const requestTransfer=!readOnly&&!transferUndo&&!working&&spec?.mode==='new_declaration'?selection=>setTransfer(selection.tag==='AdditionalInformation'?{...selection,beforeTree:tree,formContext:deliveryContext}:selection):undefined;
 function applyTransfer(result,moveReason){if(readOnly||working||transferUndo||spec?.mode!=='new_declaration'||!result?.ok||result.undo.beforeTree!==tree||(result.undo.tag==='AdditionalInformation'&&(transfer?.beforeTree!==tree||transfer?.formContext!==deliveryContext))){setError('Blankas pasikeitė. Pasirinkite dokumentą iš naujo.');return}setTransferUndo({...result.undo,dirtyBefore:dirty,reasonBefore:reason,moveReason});setReason(moveReason);changeTree(result.tree);setTransfer(null);setError('')}
 function undoTransfer(){if(readOnly||working||!transferUndo)return;const restored=undoDocumentTransfer(tree,spec.tree,transferUndo);if(!restored.ok){setError(restored.error);return}changeTree(restored.tree);setDirty(restored.tree===transferUndo.beforeTree?transferUndo.dirtyBefore:true);if(reason===transferUndo.moveReason)setReason(transferUndo.reasonBefore);setTransferUndo(null);setCheckedReport(previous=>previous?{...previous,invalidated:true}:null);setError('')}
 const isNewBlank=!initialTree&&!importSource&&!restoredSources&&!recordId&&!messageMode&&!startMode;
 const mifContext=editorMetadata?{tree,metadata:editorMetadata,context:deliveryContext,readOnly,working,currency:tree?.children.find(n=>n.tag==='invoiceCurrency')?.text||'',
  noteGoodsCopy:(source,copy)=>pendingGoodsCopies.current.set(copy,source),
  onApply:(path,text,snapshot)=>{if(readOnly||working||editorState.current?.tree!==snapshot.tree||editorState.current?.metadata!==snapshot.metadata||snapshot.context!==deliveryContext)throw Error('Blankas pasikeitė. Atverkite MIF iš naujo.');const result=setMifInvoice(editorMetadata,path,text);if(result.changed){editorState.current={tree,metadata:result.metadata};setEditorMetadata(result.metadata);setDirty(true);setCheckedReport(previous=>previous?{...previous,invalidated:true}:null)}}}:null;
 function applyManualCosts(costs,snapshot){
  if(readOnly||working||messageMode||editorState.current?.tree!==snapshot.tree||editorState.current?.metadata!==snapshot.metadata||snapshot.context!==deliveryContext)throw Error('Blankas pasikeitė. Atverkite papildomas išlaidas iš naujo.');
  const result=setManualCosts(editorMetadata,tree,costs);
  if(result.changed){editorState.current={tree,metadata:result.metadata};setEditorMetadata(result.metadata);setDirty(true);setCheckedReport(previous=>previous?{...previous,invalidated:true}:null)}
 }
 function prepareDraftCopy(){if(readOnly||working||!editorMetadata)return;try{setDraftCopy(copyExDraft(tree,editorMetadata));setError('')}catch(e){setError(e.message)}}
 return <ExMifContext.Provider value={mifContext}><ExDateDraftContext.Provider value={{drafts:dateDrafts,setDraft:setDateDraft}}><section {...workspaceGuard} ref={formRef} data-customs-save-form={autosaveEligible||profileId==='ex-ie515-3.10'?'true':undefined} data-customs-save-state={autosaveEligible||profileId==='ex-ie515-3.10'?saveState:undefined} data-customs-save-reason={autosave.error?.message} data-dirty={unsavedWorking} className={'customs-form customs-paper'+(header.length?' customs-shared-layout':'')+(paperMode?' customs-sheet-mode':'')+(paperMode&&!sidebarOpen?' customs-sidebar-collapsed':'')} aria-label="Muitinės laukų forma" style={{padding:16,border:'1px solid #64748b',borderRadius:10,margin:'12px 0'}}>
 {readOnly&&<div role="status" className="customs-readonly-notice" style={{position:"sticky",top:0,zIndex:3,background:"#edf3f2",color:"#202a30",padding:8,border:"1px solid #aeb8bf"}}>Atverta išsaugota peržiūra. Laukai neaktyvūs, kol nepradėtas redagavimas. {onRequestEdit&&<button type="button" onClick={onRequestEdit}>Redaguoti šį blanką</button>}</div>}
 {(autosaveEligible||readOnly&&recordId)&&spec?.mode==='new_declaration'&&<WorkingCopyPanel autosave={autosave}/>}
 {error&&<p role="alert" style={{color:'#fecaca'}}>{error}</p>}
 {saveOutcomeUnknown&&<p role="alert">Išsaugojimo baigtis nepatvirtinta. Pirmiausia sutikrinkite jau išsaugotą deklaraciją ir šio prašymo rezultatą. Neišeikite iš šio lango ir nekartokite išsaugojimo su pakeistais duomenimis.</p>}
 {autoConditions.error&&<p role="status">{autoConditions.error}</p>}
 {!spec||!tree?<p>Įkeliama muitinės laukų forma…</p>:<>
 <details className="customs-metadata" open={!paperMode}><summary>{spec.label} · {spec.message}</summary><details className="customs-form-guide"><summary>Apie formą ir pildymo taisykles</summary><p>Specifikacija {spec.version}{spec.volume&&`, ${spec.volume} tomas`} · <a href={spec.source_url} target="_blank" rel="noreferrer">Muitinės instrukcijos</a></p>
 <p>„BD“ numeriai – įprasto blanko orientyrai. Prie lauko pateiktas DE kodas ir sąlygos priklauso pasirinktai pranešimo versijai.</p>
 <p>Žvaigždute pažymėti struktūroje privalomi laukai. Paspaudus „Patikrinti užpildymą“, prie laukų matysite įdiegtų sąlyginių taisyklių rezultatą ir priežastį. Pakeitus duomenis patikrą pakartokite. Užpildytas juodraštis dar nėra muitinės patvirtinta deklaracija.</p>
 </details>{!readOnly&&!recordId&&<p>Preliminarus LRN: <strong>{lrn||'Bus patikrintas išsaugant'}</strong>. Numeris panaudojamas tik įrašant į archyvą; automatinis juodraščio saugojimas numerio nesuteikia. MRN suteikia muitinė.</p>}

 {importSource&&<details open><summary>Importuoto IE515 kilmė</summary><p>Failas: {importSource.name}</p><p>SHA-256: {importSource.sha256}</p><p>Šaltinio LRN/MRN ir pranešimo apvalkalas nekopijuojami. Išsaugant bus suteiktas naujas LRN; muitinei nesiunčiama.</p><ul>{importSource.omitted_paths.map(path=><li key={path}>{path}</li>)}</ul></details>}
 {spec.national_rules?.length>0&&<details><summary>Nacionalinės tranzito taisyklės ({spec.national_rules.length})</summary>{spec.national_rules.map(r=><div key={r}><strong>{r}</strong><p style={{whiteSpace:'pre-wrap'}}>{spec.rules[r]}</p></div>)}</details>}
 {spec.deferred_until&&<p>Dalies eksporto taisyklių taikymas prasideda {spec.deferred_until}; konkrečios datos pažymėtos prie taisyklių.</p>}
 </details>
 {!readOnly&&isExport&&!messageMode&&<label>XML siuntėjas <select value={xmlSenderRole} onChange={e=>{setXmlSenderRole(e.target.value);setDirty(true)}} disabled={working}><option value="">Pasirinkite deklarantą arba atstovą</option><option value="declarant">Deklarantas</option><option value="representative">Atstovas</option></select><small>XML kuriamas tik aiškiai įrašant šią versiją į archyvą, ne automatiškai saugant juodraštį. Nepilnas juodraštis išsaugomas ir tada, kai XML dar negalima parengti.</small></label>}
 {!readOnly&&isExport&&!messageMode&&<OperatorDefaults spec={spec} tree={tree} recordId={recordId} baseDatasetId={baseDatasetId} busy={working||savePending} ownerScope={me?.id&&me?.client_id?`${me.id}:${me.client_id}`:""} xmlSenderRole={xmlSenderRole} onApply={(next,operator)=>{changeTree(next);setReason(`${operator.environment==='test'?'TEST':'Darbinis'} operatoriaus pildymo profilis ${operator.profile_id}, versija ${operator.profile_version}; vaidmuo ${operator.target_role}. Tai ne muitinės patvirtinimas.`);setXmlSenderRole(operator.target_role==='Representative'?'representative':'declarant');}}/>}
 {!messageMode&&<ExporterArchiveGate tree={tree} profileId={profileId} readOnly={readOnly} busy={working||savePending}/> }
 {!readOnly&&isExport&&!messageMode&&<div aria-label="Eksportuotojo sutarties dokumento perkėlimas">{contractNotice&&<p role="status">{contractNotice}</p>}<button type="button" disabled={working||savePending} onClick={()=>changeTree(tree,{syncContract:true})}>Pritaikyti sutartį iš eksportuotojo registro</button><small>9L32 numeris ir data perkeliami prie prekių. Esami skirtingi įrašai neperrašomi; juos reikia sutikrinti. Automatiškai nepasirašoma ir nesiunčiama.</small></div>}
 {readOnly&&isExport&&['admin','manager'].includes(me?.role_name)&&<button type="button" disabled={working||savePending} onClick={check}>Patikrinti EX1 surinkimo taisykles</button>}
 {isExport&&<Ex1CollectionReport report={report?.collection_report} onNavigate={goToIssue}/>}
 <CustomsInstructions key={spec.id} spec={spec} tree={tree}/>
 {!readOnly&&<div className="customs-toolbar"><p role="status" style={{marginTop:0}}>{autosaveEligible?'Automatika ir disketė išsaugo tą patį juodraštį.':(dirty||hasDateDrafts)?'Yra neišsaugotų pakeitimų':savedAt?'Juodraštis išsaugotas '+savedAt:recordId?'Atvertas išsaugotas juodraštis':'Naujas juodraštis dar neišsaugotas'}</p><button type="button" disabled={saveState!=='ready'} onClick={save}>{(working||savePending)?'Vykdoma…':autosaveEligible?(preparationSource?'D.1. Išsaugoti darbo kopiją':'Išsaugoti dabar'):(preparationSource?'D.2. ':'')+'Išsaugoti juodraštį'}</button>{autosaveEligible&&<button type="button" disabled={!autosave.enabled||working||autosave.state.busy||!!autosave.error||hasDateDrafts} onClick={archiveCurrent}>{preparationSource?'D.2. Įrašyti į archyvą':'Įrašyti į archyvą'}</button>} <button type="button" disabled={working||savePending} onClick={check}>Patikrinti užpildymą</button>{paperMode&&<button type="button" aria-expanded={sidebarOpen} aria-controls={sidebarId} onClick={()=>setSidebarOpen(v=>!v)}>Paieška ir patikra</button>}<p style={{marginBottom:0}}>Galima išsaugoti neužpildžius visų privalomų laukų. Vėliau atverkite šią kortelę ir pasirinkite „Tęsti pildymą“.</p></div>}
 {paperMode&&readOnly&&<div className="sad-navigation-toggle"><button type="button" aria-expanded={sidebarOpen} aria-controls={sidebarId} onClick={()=>setSidebarOpen(v=>!v)}>Paieška ir patikra</button></div>}
 <div className={header.length||paperMode?'customs-workspace':undefined}>
 {(header.length>0||paperMode)&&<aside id={sidebarId} className="customs-workspace-sidebar" aria-label="Deklaracijos navigacija ir patikra">
 <h4>Deklaracijos dalys</h4>
 <GoodsOverview tree={tree} profileId={profileId} editorMetadata={editorMetadata}/>
 <FieldNavigator spec={spec} tree={tree} readOnly={readOnly} onNavigate={goToIssue}/>
 <details className="customs-block-index"><summary>Pagrindiniai laukai</summary><nav aria-label="Blanko laukų grupės">{header.filter(b=>b.window!=='mdas').map(b=><button type="button" key={b.area} onClick={()=>goToIssue(b.path+'/'+b.tags[0])}>{b.title}</button>)}</nav></details>
 {report?<ValidationReport report={report} spec={spec} tree={tree} onNavigate={goToIssue} compact showCollection={false}/>:<p className="customs-check-placeholder">Patikros pastabos bus rodomos čia. {readOnly?'':'Pasirinkite „Patikrinti užpildymą“.'}</p>}
 </aside>}
 <div className="customs-workspace-main">
 {postcodeNotice&&<p role="status" className="customs-check-placeholder" data-ex1-postcode-policy={postcodeNotice.state}>{postcodeNotice.text}</p>}
 {!header.length&&!paperMode&&<><GoodsOverview tree={tree} profileId={profileId} editorMetadata={editorMetadata}/><FieldNavigator spec={spec} tree={tree} readOnly={readOnly} onNavigate={goToIssue}/></>}
 <nav className="customs-section-nav" aria-label="Deklaracijos dalys">{spec.tree.children.filter(s=>s.children.length&&(readOnly||!s.system)).map(s=><button key={s.tag} type="button" onClick={()=>goToIssue('Declaration/'+s.tag)}>{s.label}</button>)}</nav>
 <fieldset disabled={working} style={{border:0,padding:0}}>
 {paperMode?<DeclarationBlank recordId={recordId} editorMetadata={shipmentEditor?.metadata} onInvoiceChange={(path,value)=>{const result=editInvoiceInput(spec,tree,shipmentEditor.metadata,path,value);changeTree(result.tree);shipmentEditor.metadata=result.metadata}} onMifChange={t=>{changeTree(t,{preserveProjection:true});if(shipmentEditor)shipmentEditor.metadata=mifOutputMetadata(t,shipmentEditor.metadata,tree)}} clientId={registryClientId??(!recordId?me?.client_id:null)} newDraft={!recordId&&!initialTree} spec={spec} tree={tree} onChange={changeTree} readOnly={readOnly} lrn={displayLrn} issues={report?.issues||[]} conditions={activeConditions} mifIssues={autoConditions.mifIssues} generalBlocks={generalBlocks} renderFields={props=><FormFields {...props} busy={working} context={deliveryContext} onTransfer={requestTransfer} spec={spec} root={props.root||tree} readOnly={readOnly} issues={report?.issues||[]} fieldConditions={activeConditions}/>}/>:<>
 {header.length>0&&<div className={'declaration-blank-header '+(isExport?'export-blank-header':'import-blank-header')} aria-label={(isExport?'Eksporto':'Importo')+' deklaracijos pagrindiniai duomenys'}>{header.filter(b=>b.window!=='mdas').map(b=>{
 const fields=<FormFields busy={working} context={deliveryContext} onTransfer={requestTransfer} schema={b.schema} node={b.node} spec={spec} root={tree} path={b.path} visibleTags={b.tags} readOnly={readOnly} issues={report?.issues||[]} fieldConditions={activeConditions} onChange={v=>changeTree(isExport?replaceExportParent(tree,b,v):replaceHeaderParent(tree,b,v))}/>;
 return <section key={b.area} data-area={headerArea(b.area)} style={{gridArea:headerArea(b.area)}} className={'import-header-block '+(isExport?'export':'import')+'-header-'+b.area} aria-label={b.title}><h4 className="export-block-title">{b.title}</h4>{fields}</section>;
 })}
 {!isExport&&<section className="import-header-block" style={{gridArea:'consignor'}}><h4 className="export-block-title">Siuntėjas siuntos lygmeniu</h4><InactiveDeclarationField tag="Consignor" label="Siuntos siuntėjas" spec={spec}/></section>}
 {generalBlocks.length>0&&<section className="import-header-block export-header-carrier" aria-label="Bendri papildomi duomenys MDAS">
  <ExportGeneralWindow blocks={generalBlocks} readOnly={readOnly} issues={report?.issues||[]}>
   {generalBlocks.map(b=><section key={b.area} className="export-general-section" aria-label={b.title}><h4>{b.title}</h4><FormFields busy={working} context={deliveryContext} onTransfer={requestTransfer} schema={b.schema} node={b.node} spec={spec} root={tree} path={b.path} visibleTags={b.tags} readOnly={readOnly} issues={report?.issues||[]} fieldConditions={activeConditions} onChange={v=>changeTree(replaceExportParent(tree,b,v))}/></section>)}
  </ExportGeneralWindow>
 </section>}
 </div>}
 <FormFields busy={working} context={deliveryContext} onTransfer={requestTransfer} schema={spec.tree} node={tree} spec={spec} readOnly={readOnly} omitPaths={headerPaths} issues={report?.issues||[]} fieldConditions={activeConditions} onChange={changeTree}/>
 </>}

 <details className="customs-advanced-actions" open={advancedOpen} onToggle={e=>setAdvancedOpen(e.currentTarget.open)}><summary>Lentelės ir papildomi veiksmai</summary>
 {advancedOpen&&<fieldset disabled={working} style={{border:0,padding:0,minWidth:0}}>
 <ProcedurePreferenceApply tree={tree} spec={spec} isNewBlank={isNewBlank} readOnly={readOnly} busy={working} onApply={changeTree}/>
 <DeliveryTermsCopy tree={tree} spec={spec} context={deliveryContext} readOnly={readOnly} busy={working} onApply={applyDeliveryCopy}/>
 <ExchangeRateApply tree={tree} spec={spec} metadata={editorMetadata} context={deliveryContext} readOnly={readOnly} busy={working} onApply={applyRate}/>
 {isExport&&!messageMode&&editorMetadata&&<ExAdditionalCosts tree={tree} metadata={editorMetadata} context={deliveryContext} readOnly={readOnly} busy={working} currency={mifContext?.currency||''} onApply={applyManualCosts}/>}
 <GoodsOverview tree={tree} profileId={profileId} editorMetadata={editorMetadata}/>
 <FormFields busy={working} context={deliveryContext} onTransfer={requestTransfer} schema={spec.tree} node={tree} spec={spec} root={tree} readOnly={readOnly} issues={report?.issues||[]} fieldConditions={activeConditions} onChange={changeTree}/>
 {!readOnly&&mifContext&&<button type="button" disabled={working} onClick={prepareDraftCopy}>Naujas pagal šį juodraštį</button>}
 </fieldset>}
 </details>
 {draftCopy&&<FieldDialog title="Naujas pagal šio juodraščio duomenis" closeLabel="Nutraukti kopijos kūrimą" onClose={()=>setDraftCopy(null)}>
 <p>Tik aiškiai išsaugojus bus sukurta kita deklaracija. Dabartinė deklaracija nekeičiama.</p>
 <CustomsForm workingCopyEnabled={false} profileId={profileId} initialTree={draftCopy.tree} initialEditorMetadata={draftCopy.metadata} onCancel={()=>setDraftCopy(null)} onSaved={async result=>{setDraftCopy(null);setCopyNotice(`Sukurta nauja kopija #${result.id}. Originalas nepakeistas.`);await onCopyCreated?.(result)}}/>
 </FieldDialog>}
 {copyNotice&&<p role="status">{copyNotice}</p>}
 {transferUndo&&!readOnly&&<p role="status">Duomenys perkelti atvertame blanke. <button type="button" disabled={working} onClick={undoTransfer}>Atšaukti perkėlimą</button></p>}
 {transfer&&<DocumentTransferDialog tree={tree} schema={spec.tree} context={deliveryContext} selection={transfer} reason={reason} readOnly={readOnly} busy={working} onApply={applyTransfer} onClose={()=>setTransfer(null)}/>}
 {!readOnly&&<><button type="button" onClick={check}>Patikrinti užpildymą</button>
 {recordId&&!startMode&&<label style={{display:'block',margin:'12px 0'}}>Pakeitimo priežastis<input disabled={working} value={reason} onChange={e=>{setReason(e.target.value);setDirty(true)}} style={{display:'block',width:'100%'}}/></label>}
 <p>Galima išsaugoti ir neužbaigtą juodraštį. Pranešimas muitinei nesiunčiamas.</p>
 <button type="button" disabled={saveState!=='ready'} onClick={save}>{(working||savePending)?'Išsaugoma…':autosaveEligible?(preparationSource?'D.1. Išsaugoti darbo kopiją':'Išsaugoti dabar'):(preparationSource?'D.2. ':'')+(messageMode?'Išsaugoti pranešimo juodraštį':startMode?'Išsaugoti juodraštį':recordId?'Išsaugoti naują versiją':'Išsaugoti juodraštį ir suteikti LRN')}</button> <button type="button" onClick={cancel}>Atšaukti</button></>}
 </fieldset>
 {!header.length&&!paperMode&&report&&<ValidationReport report={report} spec={spec} tree={tree} onNavigate={goToIssue}/>}
 </div></div>
 </>}
 </section></ExDateDraftContext.Provider></ExMifContext.Provider>;
}
