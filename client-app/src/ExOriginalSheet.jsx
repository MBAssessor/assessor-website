import {mifValue} from './exEditorMetadata.js';
import React,{useContext,useEffect,useMemo,useRef,useState} from 'react';
import {useAuth} from './auth';
import {blankNode,paperField,replacePaperNode} from './paperBlankModel';
import {applyParty,partyEditValues} from './partyApplication';
import PartyPicker from './PartyPicker';
import ExPartyCompact,{ExPartyFullCard} from './ExPartyCompact';
import {PartyCodeChoice} from './PartyCardChoices.jsx';
import {changeExPartyDetail,exPartyContact,exPartyDetailState} from './exPartyEditing';
import ExPaperList from './ExPaperList';
import ExPaperTotals from './ExPaperTotals.jsx';
import ExDeferredPayments,{ExDeferredInline} from './ExDeferredPayments.jsx';
import ExRecipients from './ExRecipients.jsx';
import {recipientSchema} from './exRecipients';
import ExNativeList from './ExNativeList';
import ExGoodsImport from './ExGoodsImport.jsx';
import ExGoodsLocation from './ExGoodsLocation.jsx';
import ExAgreedLocation from './ExAgreedLocation.jsx';
import {AGREED_LOCATION_RECT} from './exAgreedLocation';
import ExAttachments from './ExAttachments.jsx';
import ExCommodityCodes from './ExCommodityCodes.jsx';
import ExGoodsCatalogue from './ExGoodsCatalogue.jsx';
import FieldCodeChoices from './FieldCodeChoices';
import {exTariffLinks} from './exTariffLinks';
import {exPageCounts} from './exPageCounts';
import {ExUnitField,ExUnitQuantityField} from './ExUnitChoices';
import ExAdditionalProcedures from './ExAdditionalProcedures.jsx';
import ExContainers from './ExContainers.jsx';
import ExContainerSummary from './ExContainerSummary.jsx';
import ExMarksLines from './ExMarksLines.jsx';
import {exContainerModeState,setExContainerMode} from './exContainerMode';
import ExPackaging,{ExInnerPackageField} from './ExPackaging.jsx';
import {exPackagingCount,exPackagingSummary} from './exPackaging';
import Ex44Dialog from './Ex44Dialog';
import {queueEx44ReturnFocus} from './ex44ReturnFocus';
import {ex44Rows} from './ex44Documents';
import ExUnitList from './ExUnitList.jsx';
import ExReturnCodes from './ExReturnCodes.jsx';
import ExSelectiveCopy from './ExSelectiveCopy.jsx';
import ExGoodsDescription from './ExGoodsDescription.jsx';
import {ExGoodsCountField} from './ExGoodsCount.jsx';
import {EX_COPY_EVENT,EX_COPY_ACTIONS} from './exBlankActions';
import {exSheetLayout,EX_BIS_GEOMETRY} from './exSheetLayout';
import {exSheetNavigationBlocker,exSheetNavigationContextProblem} from './exSheetNavigation';
import {exSheetModeScope,isExSheetMode,readBrowserExSheetModePreference,saveBrowserExSheetModePreference} from './exSheetModePreferences';
import {paperProjection} from './paperProjection';
import {exProfileControlState} from './exNativeProfile';
import {nativeListState,commonTransportNationality,setTransportNationality} from './exNativeLists';
import ExMif from './ExMif.jsx';
import ExMifDateNotice from './ExMifDateNotice';
import ExDateField,{ExDateDraftContext} from './ExDateField';
import ExTaxes from './ExTaxes.jsx';
import ExTaxRow from './ExTaxRow';
import {taxDraft,taxTableRows} from './exTaxes';
import {exRepresentation,setExDeclarantSource,setExRepresentationStatus,syncExRepresentationEdit,changeExPartyIdentity} from './exRepresentation';
import {deferredRows} from './exDeferredPayments';
import {paperValue,setLocalValue,setPrincipal,principalValue,changePrincipalEori,copyPrincipal,copyTransport,copyDeliveryCompany,copyDeliveryValues,commodityCode,setCommodityCode} from './exPaperData';
import {packageTotalDisplay,previousDocumentsDisplay,documentSummaryLines,signatureDisplay} from './exBlankDisplay.js';
import {usePartyDisplayCard,PartyDisplayCardView} from './usePartyDisplayCard';
import FieldDialog from './FieldDialog';
import './ExOriginalSheet.css';

const backgrounds=[['bnd1113_ek',0,0,400,428],['Bnd12',400,0,375,122],['Bnd14_ek',400,122,375,306],['Prk11',0,428,475,153],['Prk12',475,428,300,35],['Prk13',0,581,475,86],['Prk14_ek',475,462,300,205],['Bnd21',0,667,34,193],['Mokn',34,667,367,193],['Bnd22',401,667,374,193],['Bnd23_ek',0,860,775,313]];
// Installed BitmapResources.table (16x16 BMP), extracted as resource bytes only.
const sheetModeIcon='data:image/bmp;base64,Qk32AAAAAAAAAHYAAAAoAAAAEAAAABAAAAABAAQAAAAAAIAAAAATCwAAEwsAABAAAAAQAAAAAAAAAP8AAADGxsYA////AP///wD///8A////AP///wD///8A////AP///wD///8A////AP///wD///8A////ADMzMzMzMzMzMzMzMzMzMzMwAAAAAAAAADAzMzMzMzMwMDAAMAAwADAwMzMzMzMzMDAwADAAMAAwMDMzMzMzMzAwMAAwADAAMDAzMzMzMzMwMCIiIiIiIiAxERERERERETERERERERERMREREREREREzMzMzMzMzMzMzMzMzMzMz';
const leaf=tag=>({tag,label:tag,children:[],min:0,max:1,system:false,rules:[]});
const principalSchema={tag:'HolderOfTheTransitProcedure',label:'50 Vykdytojas',children:[leaf('identificationNumber'),leaf('name'),{tag:'Address',label:'Adresas',children:['streetAndNumber','country','postcode','city'].map(leaf),min:0,max:1,rules:[]}],min:0,max:1,rules:[]};
function At({rect,children,className=''}){const [left,top,width,height=21]=rect;return <div className={'ex-native-control '+className} style={{left,top,width,height}}>{children}</div>}
function CardInput({label,value,onChange,readOnly=false,...props}){return <input aria-label={label} title={label} value={value||''} readOnly={readOnly} onChange={e=>onChange?.(e.target.value)} {...props}/>}

function NativeParty({ctx,path,number,renderField}){
 const {me}=useAuth();
 const [expanded,setExpanded]=useState(false),[editing,setEditing]=useState(false),[error,setError]=useState(''),opener=useRef(null),skipFocus=useRef(false),field=paperField(ctx.spec,ctx.tree,path);
 const baseParty=partyEditValues(field.schema,field.node),short=number===14;
 const localLookup=usePartyDisplayCard({ctx,me,path,number,baseParty,snapshot:field.node?.registry_snapshot,enabled:number!==14});
 const lookup=number===14?ctx.display14Lookup:localLookup,data=lookup.data;
 const [lookupOpen,setLookupOpen]=useState(false);
 const positions=number===2?{eori:[180,19,186,17],picker:[366,19,34,17],name:[78,53,321,17],name2:[78,70,321,17],address:[78,87,321,34],aeo:[350,36,49,19]}:
 number===8?{eori:[210,122,156,17],picker:[366,122,34,17],name:[78,156,321,17],name2:[78,173,321,17],address:[78,190,321,34],aeo:[354,139,48,19]}:
 {eori:[139,225,156,16],picker:[389,227,11,16],name:[78,258,321,17],address:[78,275,321,17],aeo:[350,241,49,21],certificate:[316,225,73,17]};
 const state=key=>exPartyDetailState(ctx,path,key);
 const change=(key,value)=>{try{ctx.onChange(changeExPartyDetail(ctx,path,key,value));setError('')}catch(e){setError(e.message)}};
 const full=()=>{setExpanded(false);if(lookup.readOnlyView){setLookupOpen(true);return}setEditing(true)};
 const closeFull=()=>{setEditing(false);skipFocus.current=true;requestAnimationFrame(()=>opener.current?.focus())};
 const closeExpanded=restore=>{setExpanded(false);if(restore){skipFocus.current=true;opener.current?.focus()}};
 const fullKey=e=>{if(e.key==='F4'){e.preventDefault();full()}};
 return <>
  <At rect={positions.eori}>{renderField({...ctx,changeField:(_,value)=>ctx.onChange(changeExPartyIdentity(ctx.spec,ctx.tree,path,value))},path+'/identificationNumber[1]',number+' · EORI')}</At>
  <At rect={positions.picker} className={short?'ex-declarant-picker':''}>{ctx.readOnly?<button type="button" aria-label={number+' · Rekvizitų šaltinis'} title={lookup.notice} style={{width:'100%',height:'100%',padding:0}} onClick={()=>setLookupOpen(true)}>ⓘ</button>:<PartyPicker contextKey={JSON.stringify([ctx.recordId,ctx.spec.id,me?.id,ctx.clientId??me?.client_id,path,field.node,ctx.conditions,ctx.readOnly])} schema={field.schema} node={field.node||blankNode(field.schema)} readOnly={ctx.readOnly} showIdentity={false} kinds={short?['representative']:['lt','foreign']} onChange={n=>{if(!ctx.readOnly)ctx.onChange(replacePaperNode(ctx.spec,ctx.tree,path,n))}}/>}</At>
  <At rect={positions.name}><CardInput label={number+' · Pavadinimas, pirma eilutė'} value={data.name} maxLength={200} readOnly={lookup.isDerived('name')||state('name').disabled} title={lookup.notice} onChange={v=>change('name',v)} onKeyDown={fullKey} onDoubleClick={full}/></At>
  {positions.name2&&<At rect={positions.name2}><CardInput label={number+' · Pavadinimas, antra eilutė'} value={data.details?.name2} maxLength={200} readOnly={lookup.isDerived('name2')||state('name2').disabled} onChange={v=>change('name2',v)} onKeyDown={fullKey}/></At>}
  <At rect={positions.address} className="ex-native-party-address"><button ref={opener} type="button" title={lookup.notice||'Rekvizitai; F4 – pilna kortelė'} aria-label={number+' · išskleisti visus rekvizitus'} aria-expanded={expanded} onFocus={()=>{if(skipFocus.current){skipFocus.current=false;return}if(!editing&&!lookup.readOnlyView)setExpanded(true)}} onClick={()=>lookup.readOnlyView?full():setExpanded(true)} onKeyDown={fullKey}><span>{data.street}{short&&' '+[data.country,data.postcode,data.city].filter(Boolean).join(' ')}</span>{!short&&<span>{[data.country,data.postcode].filter(Boolean).join('-')} {data.city}</span>}</button>
   {expanded&&<ExPartyCompact ctx={ctx} path={path} number={number} onClose={closeExpanded} onFullCard={full}/>}
   {error&&<div className="ex-party-edit-error" role="alert">{error}</div>}
  </At>
  <At rect={positions.aeo}><PartyCodeChoice key={JSON.stringify([ctx.recordId,ctx.spec.id,me?.id,ctx.clientId??me?.client_id,path,data.eori])} kind="aeo" label={number+' · AEO'} value={data.details?.aeo_type||''} disabled={lookup.isDerived('aeo_type')||state('aeo_type').disabled} onChange={v=>change('aeo_type',v)}/></At>
  <At rect={[positions.aeo[0]-27,positions.aeo[1]+2,27,12]} className="ex-native-small-label">AEO:</At>
  {positions.certificate&&<At rect={positions.certificate}><CardInput label="14 · Atstovo pažymėjimas" value={data.details?.certificate_number} readOnly={lookup.isDerived('certificate_number')||state('certificate_number').disabled} maxLength={70} onChange={v=>change('certificate_number',v)}/></At>}
  {lookupOpen&&<PartyDisplayCardView number={number} lookup={lookup} onClose={()=>setLookupOpen(false)}/>}
  {editing&&<ExPartyFullCard ctx={ctx} path={path} number={number} onClose={closeFull}/>}
 </>;
}

function NativePrincipal({ctx,run,field14Path}){
 const {me}=useAuth();
 const [editing,setEditing]=useState(false),[expanded,setExpanded]=useState(''),addressOpener=useRef(null),contactOpener=useRef(null),skipFocus=useRef(false);
 const baseParty=principalValue(ctx.spec,ctx.tree);
 const lookup=usePartyDisplayCard({ctx,me,path:'Declaration/GoodsShipment[1]/Consignment[1]/Carrier[1]',number:50,baseParty,snapshot:ctx.tree.paper_data?.principal}),data=lookup.data,contact=exPartyContact(data);
 const [lookupOpen,setLookupOpen]=useState(false);
 const node=applyParty(principalSchema,blankNode(principalSchema),data,{clearEmpty:true}).next;
 const fullOrigin=useRef('address');
 const full=()=>{fullOrigin.current=expanded||'address';setExpanded('');if(lookup.readOnlyView){setLookupOpen(true);return}setEditing(true)};
 const closeFull=()=>{setEditing(false);skipFocus.current=true;requestAnimationFrame(()=>(fullOrigin.current==='contact'?contactOpener:addressOpener).current?.focus())};
 const closeExpanded=restore=>{const target=expanded==='contact'?contactOpener:addressOpener;setExpanded('');if(restore){skipFocus.current=true;target.current?.focus()}};
 const focus=kind=>{if(skipFocus.current){skipFocus.current=false;return}if(!editing&&!lookup.readOnlyView)setExpanded(kind)};
 const fullKey=e=>{if(e.key==='F4'){e.preventDefault();full()}};
 return <>
  <At rect={[180,860,170,17]}><CardInput label="50 · EORI" value={baseParty.eori} readOnly={ctx.readOnly} onChange={v=>run(()=>changePrincipalEori(ctx.spec,ctx.tree,v))}/></At>
  <At rect={[350,860,51,17]}><PartyPicker contextKey={JSON.stringify([ctx.recordId,ctx.spec.id,me?.id,ctx.clientId??me?.client_id,data,ctx.conditions,ctx.readOnly])} schema={principalSchema} node={node} readOnly={ctx.readOnly} showIdentity={false} onChange={n=>{if(!ctx.readOnly)ctx.onChange(setPrincipal(ctx.spec,ctx.tree,n.registry_snapshot))}}/></At>
  <At rect={[80,893,439,17]}><CardInput label="50 · Vykdytojo pavadinimas" value={[data.name,data.details?.name2].filter(Boolean).join(' ')} readOnly onClick={full} onKeyDown={e=>{if(e.key==='Enter'||e.key==='F4'){e.preventDefault();full()}}}/></At>
  <At rect={[80,910,434,17]} className="ex-native-party-address"><button ref={addressOpener} type="button" className="ex-principal-address-preview" aria-label="50 · išskleisti adresą" aria-expanded={expanded==='address'} onFocus={()=>focus('address')} onClick={()=>lookup.readOnlyView?full():setExpanded('address')} onKeyDown={fullKey}><span>{data.street||'Pildyti rekvizitus…'}</span><span>{[data.country,data.postcode].filter(Boolean).join('-')} {data.city}</span></button>
   {expanded==='address'&&<ExPartyCompact ctx={ctx} number={50} principal onClose={closeExpanded} onFullCard={full}/>}
  </At>
  <At rect={[119,927,400,17]}><button ref={contactOpener} type="button" className="ex-principal-contact-preview" aria-label="50 · išskleisti atstovo kontaktus" aria-expanded={expanded==='contact'} onFocus={()=>focus('contact')} onClick={()=>lookup.overlay?full():setExpanded('contact')} onKeyDown={fullKey}>{[contact.name,contact.position,contact.phone,contact.email].filter(Boolean).join(' / ')}</button>
   {expanded==='contact'&&<ExPartyCompact ctx={ctx} number={50} principal contactsOnly onClose={closeExpanded} onFullCard={full}/>}
  </At>
  <At rect={[10,872,40,15]}><button type="button" tabIndex={-1} disabled={ctx.readOnly} onClick={()=>run(()=>copyPrincipal(ctx.spec,ctx.tree,ctx.projection.p.exporter))}>Iš L2</button></At>
  <At rect={[50,872,40,15]}><button type="button" tabIndex={-1} disabled={ctx.readOnly} onClick={()=>run(()=>copyPrincipal(ctx.spec,ctx.tree,field14Path))}>Iš L14</button></At>
  {lookupOpen&&<PartyDisplayCardView number={50} lookup={lookup} onClose={()=>setLookupOpen(false)}/>}
  {editing&&<ExPartyFullCard ctx={ctx} number={50} principal onClose={closeFull}/>}
 </>;
}

export default function ExOriginalSheet(props){
 const {ctx,item,goodsRows,onSelectItem}=props;
 const {me,loading}=useAuth(),dateStore=useContext(ExDateDraftContext);
 // One shared source for boxes14 and54: render-only, current record/tenant/identity.
 const display14Path=exRepresentation(ctx.spec,ctx.tree).field14Path;
 const display14Field=paperField(ctx.spec,ctx.tree,display14Path);
 const display14Lookup=usePartyDisplayCard({ctx,me,path:display14Path,number:14,baseParty:partyEditValues(display14Field.schema,display14Field.node),snapshot:display14Field.node?.registry_snapshot});
 const display14Card=display14Lookup.signatureCard;
 const displaySignature=signatureDisplay(ctx.tree,display14Card);
 const preference=useMemo(()=>{
  const scope=exSheetModeScope(ctx,me,{loading});
  return {scope,...readBrowserExSheetModePreference(scope)};
 },[loading,me?.id,me?.client_id,ctx.userId,ctx.clientId,ctx.spec.id,ctx.spec.record_type]);
 const [scale,setScale]=useState(1.25),[choice,setChoice]=useState(null),[modeNotice,setModeNotice]=useState('');
 // Derive the view from the new environment during render: a previous user's
 // mode is never briefly rendered or automatically written into another scope.
 const selectedMode=choice?.source===preference?choice:preference,mode=selectedMode.mode;
 const pageRef=useRef(null),modeFrame=useRef(null),currentMode=useRef(null);
 currentMode.current={spec:ctx.spec,recordId:ctx.recordId,clientId:ctx.clientId??me?.client_id,userId:me?.id,item,readOnly:ctx.readOnly,preference,pendingDates:Object.keys(dateStore?.drafts||{}).length>0};
 useEffect(()=>()=>{if(modeFrame.current!==null)cancelAnimationFrame(modeFrame.current)},[]);
 const changeMode=value=>{
  if(!isExSheetMode(value)||value===mode)return;
  const opened=currentMode.current;
  if(modeFrame.current!==null)cancelAnimationFrame(modeFrame.current);
  modeFrame.current=requestAnimationFrame(()=>{
   modeFrame.current=null;
   const current=currentMode.current;
   if(opened.preference!==current.preference)return;
   const problem=exSheetNavigationContextProblem(opened,current);
   if(problem){setModeNotice(problem);return}
   const blocker=exSheetNavigationBlocker(pageRef.current,{pendingDates:current.pendingDates});
   if(blocker){setModeNotice(blocker.reason);blocker.element?.focus();blocker.element?.reportValidity?.();return}
   setChoice({source:preference,...saveBrowserExSheetModePreference(preference.scope,value)});
   setModeNotice('');
  });
 };
 const modeHint=selectedMode.canSave?'Pasirinkimas išsaugomas šioje naršyklėje, atskirai kiekvieno naudotojo ir kliento EX profiliui.':'Pasirinkimas taikomas šiam atvertam blankui; šiuo metu naršyklėje neišsaugomas.';
 useEffect(()=>{pageRef.current?.querySelector(`[data-ex-item="${item}"]`)?.scrollIntoView({block:'nearest',inline:'nearest'})},[item,mode]);
 const counts=exPageCounts(ctx.spec,ctx.tree);
 // Access permissions disable editing; they do not remove existing tax data
 // from the explicitly selected one-item view. This flag is the native profile.
 const taxesEditable=exProfileControlState(ctx.spec,'D47').nativeEditable;
 let layout=exSheetLayout({item,pageCounts:counts,mode,taxesEditable});
 const problem=layout.supported?'':layout.reason;
 // Invalid security/page metadata must not make a draft impossible to repair.
 // Show the current goods only, without inventing a page number.
 if(!layout.supported)layout=exSheetLayout({item,pageCounts:{supported:true,goodsCount:Math.max(1,goodsRows.length),itemsPerSupplement:3,pageCount:1+Math.ceil((Math.max(1,goodsRows.length)-1)/3)},mode:'one-item',taxesEditable});
 const modeButton=<button type="button" className="ex-native-mode-toggle" aria-label="Prekių rodymo režimas" aria-pressed={mode==='one-item'} title={`Prekių rodymo režimas: ${mode==='one-item'?'viena prekė. Rodyti visą papildomą lapą.':'visas papildomas lapas. Rodyti vieną prekę.'} ${modeHint}`} onClick={()=>changeMode(mode==='one-item'?'page':'one-item')}><img src={sheetModeIcon} alt="" width="16" height="16" draggable={false}/></button>;
 return <>
  {props.renderNavigation?props.renderNavigation(modeButton):<nav className="sad-sheet-tabs ex-native-navigator" aria-label="Blanko rodymo režimas">{modeButton}</nav>}
  <div className="ex-native-scale"><span>{problem?'Prekė '+item:layout.kind==='main'?'Pagrindinis lapas':`Papildomas lapas ${layout.pageNumber} iš ${layout.pageCount}`}</span><label>Blanko mastelis <select value={scale} onChange={e=>setScale(Number(e.target.value))}>{[1,1.25,1.5].map(v=><option key={v} value={v}>{v*100} %</option>)}</select></label></div>
  {modeNotice&&<p role="status" className="ex-native-error">{modeNotice}</p>}
  {problem&&<p role="status" className="ex-native-error">{problem} Rodoma pasirinkta prekė.</p>}
  <ExMifDateNotice ctx={ctx}/>
  <details aria-label="54 · Duomenų kilmė"><summary>54 · Vietos, datos ir pasirašymo duomenų šaltinis</summary><p role="status">{displaySignature.notice}</p><p>Trūkstamos reikšmės nepildomos iš seno PDF, XML kontakto ar šiandienos datos.</p></details>
  <div className="sad-scroll"><div ref={pageRef} className="ex-native-page" data-ex-layout={layout.kind} data-ex-view={layout.mode} style={{position:'relative',width:layout.width*scale,height:layout.height*scale,margin:'auto'}}>
   {layout.slots.map(slot=>{const projection=paperProjection(ctx.spec,ctx.tree,slot.item);const itemCtx={...ctx,display14Card,display14Lookup,goods:goodsRows[slot.item-1]||null,projection,resolve:projection.resolve};return <ExNativeItemSheet {...props} key={slot.item} ctx={itemCtx} item={slot.item} selectedItem={item} scale={scale} slot={slot} main={layout.kind==='main'} active={slot.item===item} onActivate={()=>onSelectItem?.(slot.item)} onItem={()=>props.onItem(slot.item)}/>})}
  </div></div>
 </>;
}

function ExNativeItemSheet({ctx,item,selectedItem,goodsRows,lrn,renderField,onType,onGeneral,onItem,scale,slot,main,active,onActivate,onGoodsCount}){
 const [error,setError]=useState(''),[list,setList]=useState(null),[taxSelection,setTaxSelection]=useState({ti:0,bi:0});
 const [taxAnchor,setTaxAnchor]=useState(null),[taxDetailDraft,setTaxDetailDraft]=useState(null),[recipientAnchor,setRecipientAnchor]=useState(null);
 const [copyMode,setCopyMode]=useState(2),copyOpener=useRef(null);
 const sheetRef=useRef(null),currentItemRef=useRef(selectedItem),documentsFocusRef=useRef(null),focusCancelRef=useRef(null);currentItemRef.current=selectedItem;
 useEffect(()=>()=>focusCancelRef.current?.(),[]);
 const open44=mode=>{focusCancelRef.current?.();documentsFocusRef.current={mode,item,root:sheetRef.current};setList(mode)};
 const close44=()=>{const opened=documentsFocusRef.current;documentsFocusRef.current=null;setList(null);if(opened)focusCancelRef.current=queueEx44ReturnFocus({...opened,spec:ctx.spec,getCurrentItem:()=>currentItemRef.current,idPrefix:ctx.idPrefix||'paper-'})};
 const openRecipients=(mode,event)=>{const r=event.currentTarget.getBoundingClientRect();setRecipientAnchor({left:r.left,top:r.bottom});setList(mode)};
 const openTax=row=>{setTaxDetailDraft(null);setTaxSelection(row?{ti:row.ti,bi:row.bi}:{ti:0,bi:0});setList('taxes')};
 const openTaxRow=(row,event)=>{if(!ctx.goods||(!row&&ctx.readOnly))return;event.currentTarget.focus();setTaxSelection(row?{ti:row.ti,bi:row.bi}:{ti:taxDraft(ctx.spec,ctx.tree,ctx.projection.p.goods).length,bi:0});const r=event.currentTarget.getBoundingClientRect();setTaxAnchor({left:r.left,top:r.top});setList('taxRow')};
 const taxKey=(row,event)=>{if(event.key==='Enter'||event.key==='+'){event.preventDefault();event.stopPropagation();openTaxRow(event.key==='+'?null:row,event)}};
 const {spec,tree,readOnly,projection}=ctx,{p}=projection,G=p.goods,C=p.consignment,S=p.shipment,R=p.root;
 useEffect(()=>{
  const sheet=sheetRef.current;
  const openCopy=event=>{if(event.target!==sheet||readOnly||!ctx.goods||list||!EX_COPY_ACTIONS.some(action=>action.mode===event.detail?.mode))return;event.preventDefault();copyOpener.current=event.detail.opener;setCopyMode(event.detail.mode);setList('selectiveCopy')};
  sheet?.addEventListener(EX_COPY_EVENT,openCopy);return()=>sheet?.removeEventListener(EX_COPY_EVENT,openCopy);
 },[readOnly,ctx.goods,list]);
 const closeCopy=()=>{setList(null);const opener=copyOpener.current;copyOpener.current=null;requestAnimationFrame(()=>{if(opener?.isConnected)opener.focus()})};
 const V=path=>paperField(spec,tree,path).value;
 const run=fn=>{try{setError('');ctx.onChange(fn())}catch(e){setError(e.message)}};
 const representation=exRepresentation(spec,tree);
 const pageCounts=exPageCounts(spec,tree);
 const recipientList=(paperField(spec,tree,S).node?.children||[]).filter(n=>n.tag==='GoodsItem').some(n=>n.children.some(c=>c.tag==='Consignee'));
 const recipientPath=recipientList?G+'/Consignee[1]':p.recipient;
 const departureState=nativeListState(spec,tree,p.departure,'departure');
 const previousState=ctx.goods?nativeListState(spec,tree,G+'/PreviousDocument','previous'):null;
 const previousDisplay=ctx.goods?previousDocumentsDisplay(spec,tree,item):{rows:[],readOnlyProjection:false};
 const packageDisplay=packageTotalDisplay(spec,tree);
 const goodsPackageDisplay=ctx.goods?exPackagingSummary(spec,tree,G):null;
 let containerMode=null,containerModeError='';
 try{if(ctx.goods)containerMode=exContainerModeState(spec,tree,G)}catch(e){containerModeError=e.message}
 const showContainers=containerMode?.mode==='containers';
 const changeContainerMode=event=>{
  const enabled=event.target.checked;
  try{const next=setExContainerMode(spec,tree,G,enabled?'containers':'marks',{readOnly,conditions:ctx.conditions||[]});ctx.onChange(next);setError('');if(enabled)openRecipients('containers',event)}catch(e){setError(e.message)}
 };
 const partyContext={...ctx,onChange:next=>run(()=>syncExRepresentationEdit(spec,tree,next))};
 const F=(rect,path,label,tabIndex)=> <At key={path+rect.join(',')} rect={rect}>{renderField(ctx,path,label,false,{tabIndex})}</At>;
 const limits={total_packages:12,page_number:3,page_count:3,principal_place:100,principal_date:10,signature_place:100,signature_date:10,signature_position:100,invoice_amount:24,supplementary_unit:10,quantity:24,quantity_unit:10,package_marks_second_line:512};
 const signature=signatureDisplay(tree,ctx.display14Card);
 const L=(rect,path,key,label)=>{const n=paperField(spec,tree,path).node;return <At key={key} rect={rect}><CardInput label={label} value={path==='Declaration'&&key.startsWith('signature_')?signature.values[key]:key==='invoice_amount'&&ctx.editorMetadata?(mifValue(ctx.editorMetadata,path).text??''):paperValue(n,key)} title={key.startsWith('signature_')?signature.notice:undefined} readOnly={readOnly||!n||signature.derived.includes(key)} maxLength={limits[key]||200} onChange={v=>key==='invoice_amount'&&ctx.editorMetadata&&ctx.onInvoiceChange?ctx.onInvoiceChange(path,v):run(()=>setLocalValue(spec,tree,path,key,v))}/></At>};
 const B=(rect,label,action,disabled=false,tabIndex)=><At key={rect.join(',')} rect={rect}><button type="button" tabIndex={tabIndex} disabled={disabled} onClick={action}>{label}</button></At>;
 const open=(rect,label,path)=>B(rect,label,()=>ctx.open(path),!paperField(spec,tree,path).available);
 const commodity=G+'/CommodityCode[1]';
 let tariffLinks=null,tariffError='';
 if(ctx.goods&&!readOnly)try{tariffLinks=exTariffLinks(spec,tree,G)}catch(e){tariffError=e.message}
 let docRows=[];
 try{if(ctx.goods)docRows=documentSummaryLines([...ex44Rows(spec,tree,item,'documents'),...ex44Rows(spec,tree,item,'additional')])}catch{docRows=['Patikslinkite duomenis dokumentų sąraše.']}
 const taxes=ctx.goods?taxTableRows(taxDraft(spec,tree,G)):[];
 return <>
  {error&&<p role="alert" className="ex-native-error">{error}</p>}
  <div className={'ex-native-size'+(!main?' ex-native-bis-frame':'')} data-ex-item={item} data-ex-active={active?'true':'false'} onFocusCapture={onActivate} onPointerDown={onActivate} style={{position:'absolute',left:0,top:slot.top*scale,width:slot.width*scale,height:slot.height*scale,'--ex-focus-border':`${4*scale}px`}}><div ref={sheetRef} className="sad-sheet ex-native-sheet" data-ex-copy={active&&!readOnly&&ctx.goods&&!list?'ready':'unavailable'} style={{left:main?0:EX_BIS_GEOMETRY.contentLeft*scale,top:main?0:EX_BIS_GEOMETRY.contentTop*scale,height:main?1173:slot.bodyHeight,transform:`scale(${scale})`}} aria-label={main?'EX deklaracijos blankas':`EX papildoma prekė ${item}`}>
   {backgrounds.filter(([name])=>main||name.startsWith('Prk')||slot.showTaxes&&['Bnd21','Mokn'].includes(name)).map(([name,x,y,w,h])=><img key={name} alt="" draggable={false} className="ex-native-background" src={`${import.meta.env.BASE_URL}reference/ex-original/${name}.gif`} style={{left:x,top:main?y:y-(['Bnd21','Mokn'].includes(name)?429:428),width:w,height:h}}/>)}
   {main&&<>
   {B([1,1,96,18],'BD rinkinio tipas…',onType,false,-1)}<At rect={[104,1,293,17]}><strong className="ex-native-title">EK (Su papildomais lapais)</strong></At>
   <NativeParty ctx={partyContext} number={2} path={p.exporter} renderField={renderField}/>
   {recipientList?<At rect={[78,156,321,17]}><CardInput label="8 · Gavėjų sąrašo žymėjimas" value="ĮVAIRŪS - 00200" readOnly onDoubleClick={e=>openRecipients('recipients',e)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();openRecipients('recipients',e)}}}/></At>:<NativeParty ctx={ctx} number={8} path={recipientPath} renderField={renderField}/>}
   <NativeParty ctx={partyContext} number={14} path={representation.field14Path} renderField={renderField}/>
   <At rect={[36,240,100,16]} className="ex-native-checkbox"><label title={representation.source==='custom'?'Deklarantas įvestas atskirai MDAS duomenyse. Pažymėjus bus naudojamas 14 laukelio subjektas.':'Pažymėjus deklarantas imamas iš 14 laukelio; nepažymėjus – iš 2 laukelio.'}><input type="checkbox" tabIndex={-1} aria-label="14 · Deklarantas" checked={representation.source==='field14'} disabled={readOnly} ref={el=>{if(el)el.indeterminate=representation.source==='custom'}} onChange={e=>run(()=>setExDeclarantSource(spec,tree,e.target.checked?'field14':'exporter'))}/>Deklarantas</label></At>
   {F([402,24,39,21],R+'/declarationType[1]','1 · Deklaracijos tipas')}{F([442,24,26,21],R+'/additionalDeclarationType[1]','1 · Papildomas deklaracijos tipas')}
   <At rect={[401,67,29,21]}><CardInput label="3 · Lapo numeris" value={pageCounts.pageNumber??'—'} readOnly title={pageCounts.reason}/></At><At rect={[431,67,37,21]}><CardInput label="3 · Iš viso lapų" value={pageCounts.pageCount??'—'} readOnly title={pageCounts.reason}/></At>
   <At rect={[411,101,48,21]}><ExGoodsCountField count={goodsRows.length} readOnly={readOnly} label="5 · Iš viso prekių" onRequest={onGoodsCount}/></At><At rect={[469,101,82,21]}><CardInput label="6 · Iš viso vietų" value={String(packageDisplay.value??'')} title={packageDisplay.notice} readOnly={readOnly} maxLength={12} onChange={v=>run(()=>setLocalValue(spec,tree,R,'total_packages',v))}/></At><At rect={[553,101,216,21]}><output aria-label="7 · Nuorodos numeris">{lrn||V(R+'/lrn[1]')}</output></At>
   <At rect={[534,19,123,21]}><output>{V(S+'/dateOfAcceptance[1]')}</output></At><At rect={[534,40,226,21]}><output>{V(R+'/mrn[1]')}</output></At>
   {F([534,64,123,21],p.office+'/referenceNumber[1]','A · Eksporto muitinės įstaiga')}{B([700,61,56,22],'MDAS B.',onGeneral)}
   <At rect={[37,133,13,17]} className="ex-native-checkbox"><input type="checkbox" aria-label="8 · Gavėjų sąrašas" checked={recipientList} disabled={readOnly} onChange={e=>openRecipients(e.target.checked?'recipients':'singleRecipient',e)}/></At>
   <At rect={[50,133,52,17]}><button type="button" aria-label="8 · Atverti gavėjų sąrašą" disabled={!recipientList} onClick={e=>openRecipients('recipients',e)}>Sąrašas</button></At>
   {representation.source==='field14'?<At rect={[84,225,13,17]}><CardInput label="14 · Atstovavimo būdas" value={V(p.representative+'/status[1]')||tree.paper_data?.representation_status} readOnly={readOnly} maxLength={1} onChange={v=>run(()=>setExRepresentationStatus(spec,tree,v))}/></At>:F([84,225,13,17],p.representative+'/status[1]','14 · Atstovavimo būdas')}
   {B([563,204,42,17],'MĮF',()=>setList('mif'))}
   {F([596,236,48,21],p.country,'15a · Eksporto šalis')}{F([693,236,48,21],S+'/countryOfDestination[1]','17a · Paskirties šalis')}
   {departureState.list?<At rect={[35,305,284,21]}><CardInput label="18 · Transporto priemonių sąrašo žymėjimas" value="ĮVAIRŪS" readOnly/></At>:F([35,305,284,21],p.departure+'/identificationNumber[1]','18 · Transporto priemonės numeris')}
   <At rect={[321,304,38,21]}>{departureState.list?<div className="sad-field"><CardInput label="18 · Bendra registracijos šalis" value={commonTransportNationality(departureState.rows)} readOnly={readOnly} maxLength={2} onChange={v=>run(()=>setTransportNationality(spec,tree,p.departure,v))}/>{!readOnly&&<FieldCodeChoices schema={paperField(spec,tree,p.departure+'/nationality[1]').schema} spec={spec} root={tree} goods={ctx.goods} value={commonTransportNationality(departureState.rows)} onChange={v=>run(()=>setTransportNationality(spec,tree,p.departure,v))}/>}</div>:renderField(ctx,p.departure+'/nationality[1]','18 · Registracijos šalis')}</At>
   <At rect={[255,294,13,16]} className="ex-native-checkbox"><input type="checkbox" aria-label="18 · Transporto priemonių sąrašas" checked={departureState.list} disabled={readOnly} onChange={e=>openRecipients(e.target.checked?'departure':'departureSingle',e)}/></At>
   <At rect={[268,294,49,16]}><button type="button" aria-label="18 · Atverti transporto sąrašą" disabled={!departureState.list} onClick={e=>openRecipients('departure',e)}>Sąrašas</button></At>
   {F([371,304,20,21],C+'/containerIndicator[1]','19 · Konteineris')}
   {F([35,338,324,21],C+'/ActiveBorderTransportMeans[1]/identificationNumber[1]','21 · Transporto priemonės numeris')}{F([361,338,38,21],C+'/ActiveBorderTransportMeans[1]/nationality[1]','21 · Registracijos šalis')}<At rect={[295,327,63,16]}><button type="button" disabled title="Šiame EX profilyje leidžiama viena aktyvioji transporto priemonė">Sąrašas</button></At>
   {B([17,312,16,19],'↓',()=>run(()=>copyTransport(spec,tree,p.departure,C+'/ActiveBorderTransportMeans[1]')),readOnly)}{B([17,331,16,19],'↑',()=>run(()=>copyTransport(spec,tree,C+'/ActiveBorderTransportMeans[1]',p.departure)),readOnly)}
   {B([520,293,50,15],'Iš L2',()=>run(()=>copyDeliveryCompany(spec,tree,p.exporter,S+'/DeliveryTerms[1]')),readOnly,-1)}{B([570,293,50,15],'Iš L8',e=>recipientList?openRecipients('recipientDelivery',e):run(()=>copyDeliveryCompany(spec,tree,recipientPath,S+'/DeliveryTerms[1]')),readOnly,-1)}
   {F([401,305,46,20],S+'/DeliveryTerms[1]/incotermCode[1]','20 · INCOTERMS')}{F([449,305,286,20],S+'/DeliveryTerms[1]/location[1]','20 · Pristatymo vieta')}{F([737,305,35,20],S+'/DeliveryTerms[1]/country[1]','20 · Pristatymo šalis')}
   {F([400,338,50,21],R+'/invoiceCurrency[1]','22 · Valiuta')}{F([451,338,110,21],R+'/totalAmountInvoiced[1]','22 · Bendra faktūrinė vertė')}
   {B([562,338,16,20],'Σ',()=>setList('totals'),false,-1)}
   {F([585,338,145,21],R+'/exchangeRate[1]','23 · Valiutos kursas',-1)}{F([735,338,38,21],S+'/natureOfTransaction[1]','24 · Sandoris')}
   {F([35,372,30,21],C+'/modeOfTransportAtBorder[1]','25 · Transporto rūšis pasienyje')}{F([127,372,32,21],C+'/inlandModeOfTransport[1]','26 · Vidaus transporto rūšis')}
   {F([60,407,103,21],R+'/CustomsOfficeOfExit[1]/referenceNumber[1]','29 · Išvykimo per sieną įstaiga')}<At rect={[219,407,178,21]}><ExGoodsLocation ctx={ctx}/></At>
    <At rect={AGREED_LOCATION_RECT} className="ex-agreed-location-slot"><ExAgreedLocation ctx={ctx}/></At>
   </>}
   <div className="ex-native-goods-controls" style={{position:'absolute',left:0,top:main?0:-428,width:775}}>
   {B([638,612,26,19],'MĮF',()=>setList('mifGoods'))}
   {goodsPackageDisplay?.multiple?<><At rect={[64,440,62,21]}><CardInput label="31 · Pakuočių skaičius" value={goodsPackageDisplay.count??'—'} title={goodsPackageDisplay.title} readOnly/></At><At rect={[128,440,40,21]}><CardInput label="31 · Pakuotės rūšis" value={goodsPackageDisplay.type||'—'} title={goodsPackageDisplay.title} readOnly/></At></>:<>{F([64,440,62,21],G+'/Packaging[1]/numberOfPackages[1]','31 · Pakuočių skaičius')}{F([128,440,40,21],G+'/Packaging[1]/typeOfPackages[1]','31 · Pakuotės rūšis')}</>}
   <At rect={[35,440,29,21]}><button type="button" style={{fontSize:11,padding:0}} aria-label={'31 · Visos pakuotės ('+(ctx.goods?exPackagingCount(spec,tree,G):0)+')'} title="Visų prekės pakuočių ir palečių žymų sąrašas" disabled={!ctx.goods} onClick={e=>openRecipients('packaging',e)}>{goodsPackageDisplay?.multiple?'Σ-Pak':'1-Pak'}</button></At>
   {ctx.goods&&<><At rect={[174,440,59,21]}><ExInnerPackageField ctx={ctx} path={G} kind="count" label="31 · Vidinės pakuotės skaičius"/></At><At rect={[235,440,40,21]}><ExInnerPackageField ctx={ctx} path={G} kind="type" label="31 · Vidinės pakuotės rūšis"/></At></>}{L([277,440,146,21],G,'packaging_description','31 · Pakuočių aprašymas')}
   {F([425,440,29,21],G+'/goodsItemNumber[1]','32 · Prekės numeris',-1)}
   <At rect={[410,463,59,19]} className="ex-native-container-mode">
    <input type="checkbox" aria-label="31 · Rodyti konteinerių santrauką" checked={Boolean(showContainers)} disabled={readOnly||!containerMode} tabIndex={showContainers?-1:0} title={containerModeError||'Blanko rodymas: konteinerių santrauka arba originalūs ženklai. Išjungus konteinerių duomenys iš deklaracijos nepašalinami.'} onChange={changeContainerMode}/>
    <button type="button" aria-label="31 · Atverti konteinerių sąrašą" disabled={!showContainers} tabIndex={showContainers?0:-1} onClick={e=>openRecipients('containers',e)}>Kont</button>
   </At>
   <ExContainerSummary ctx={ctx} path={G}>
    <ExMarksLines ctx={ctx} path={G} renderField={renderField}/>
   </ExContainerSummary>
   <At rect={[45,498,420,48]}><ExGoodsDescription ctx={ctx} scale={scale} modalOpen={list!==null}/></At>
   {L([45,546,352,18],G,'quantity_description','31 · Kiekio aprašymas')}<At rect={[85,561,120,20]}><ExUnitQuantityField ctx={ctx} path={G} kind="313" label="31 · Kiekis"/></At><At rect={[215,561,55,20]}><ExUnitField ctx={ctx} path={G} kind="313" label="31 · Kiekio matavimo vienetas"/></At>
   {B([413,544,56,15],'BŽŪP p.k.',()=>setList('return'),false,-1)}
   <At rect={[1,526,33,18]}><button type="button" tabIndex={-1} aria-label="31 · Importuoti prekes iš Excel / CSV" title="Importuoti prekes iš Excel / CSV" disabled={readOnly} onClick={()=>setList('goodsImport')}>XLSX</button></At>
   <At rect={[476,441,78,21]}><CardInput label="33 · Prekės kodas" value={commodityCode(spec,tree,commodity)} readOnly={readOnly} onChange={v=>run(()=>setCommodityCode(spec,tree,commodity,v))} onKeyDown={e=>{if(e.key==='F3'&&!e.ctrlKey&&!e.altKey&&!e.metaKey&&!readOnly){e.preventDefault();setList('commodity')}}}/></At>
   {!readOnly&&ctx.goods&&<At rect={[554,445,8,13]} className="ex-native-code-link"><button type="button" aria-label="33 · Pasirinkti prekės kodą" title="Prekių nomenklatūra (F3)" onClick={()=>setList('commodity')}>↓</button></At>}
   {!readOnly&&ctx.goods&&[['litar','LITAR',560],['taric','TARIC',594]].map(([key,label,x])=><At key={key} rect={[x,429,32,11]} className="ex-native-tariff-link"><a href={tariffLinks?.[key]||'#'} target="_blank" rel="noopener noreferrer" aria-label={'33 · Atverti '+label} title={tariffError||`${label}: ${tariffLinks.code||'visos prekės'}, ${tariffLinks.country||'visos šalys'}, ${tariffLinks.date}`} onClick={e=>{if(tariffError){e.preventDefault();setError(tariffError)}}}>{label}</a></At>)}
   {F([578,441,38,21],commodity+'/TARICAdditionalCode[1]/taricAdditionalCode[1]','33 · Pirmas papildomas TARIC kodas')}{F([624,441,38,21],commodity+'/TARICAdditionalCode[2]/taricAdditionalCode[1]','33 · Antras papildomas TARIC kodas')}{F([671,441,46,21],commodity+'/NationalAdditionalCode[1]/nationalAdditionalCode[1]','33 · Nacionalinis papildomas kodas')}
   {F([486,475,40,21],G+'/countryOfOrigin[1]','34a · Kilmės šalis')}{F([538,475,28,21],G+'/regionOfDispatch[1]','34b · Kilmės regionas')}{F([568,475,121,21],G+'/grossMass[1]','35 · Bruto masė')}
   {F([477,508,28,21],G+'/Procedure[1]/requestedProcedure[1]','37 · Prašoma procedūra')}{F([502,508,25,21],G+'/Procedure[1]/previousProcedure[1]','37 · Ankstesnė procedūra')}<At rect={[528,508,38,21]}><ExAdditionalProcedures ctx={ctx} scale={scale}/></At>{F([568,508,121,21],G+'/netMass[1]','38 · Neto masė')}
   {previousDisplay.readOnlyProjection?<>
    <At rect={[690,529,64,15]}><button type="button" aria-label="40 · Dokumentai ir XML lygmenys" onClick={()=>setList('previousProjection')}>Sąrašas</button></At>
    <At rect={[476,543,289,21]}><button type="button" aria-label="40 · Ankstesni dokumentai pagal XML lygmenį" title={previousDisplay.rows.map(r=>r.label+': '+r.type+' '+r.reference).join('\n')} onClick={()=>setList('previousProjection')} style={{width:'100%',textAlign:'left',overflow:'hidden',whiteSpace:'nowrap',textOverflow:'ellipsis'}}>{previousDisplay.single?previousDisplay.single.type+' '+previousDisplay.single.reference+' · '+previousDisplay.single.label:'Siuntos ir prekės dokumentai ('+previousDisplay.rows.length+')'}</button></At>
   </>:<>
   <At rect={[690,529,13,15]} className="ex-native-checkbox"><input type="checkbox" aria-label="40 · Ankstesnių dokumentų sąrašas" checked={Boolean(previousState?.list)} disabled={readOnly||!ctx.goods} onChange={e=>openRecipients(e.target.checked?'previous':'previousSingle',e)}/></At>
   <At rect={[703,529,51,15]}><button type="button" aria-label="40 · Atverti dokumentų sąrašą" disabled={!previousState?.list} onClick={e=>openRecipients('previous',e)}>Sąrašas</button></At>
   {previousState?.list?<At rect={[540,543,180,21]}><CardInput label="40 · Dokumentų sąrašo žymėjimas" value="ĮVAIRŪS" readOnly/></At>:<>{F([476,543,58,21],G+'/PreviousDocument[1]/type[1]','40 · Ankstesnio dokumento rūšis')}{F([540,543,180,21],G+'/PreviousDocument[1]/referenceNumber[1]','40 · Ankstesnio dokumento numeris')}{F([725,543,40,21],G+'/PreviousDocument[1]/goodsItemIdentifier[1]','40 · Ankstesnės prekės numeris')}</>}
   </>}
   <At rect={[476,579,55,19]}><ExUnitField ctx={ctx} path={G} kind="41" label="41 · Papildomas matavimo vienetas"/></At>{F([528,579,104,19],G+'/supplementaryUnits[1]','41 · Papildomas kiekis')}{L([633,577,107,21],G,'invoice_amount','42 · Prekės faktūrinė vertė')}
   {B([583,564,49,17],'Sąrašas',()=>setList('units'))}
   <At rect={[35,582,370,84]} className="ex-native-docs"><button type="button" aria-label="44 · Pateikiami dokumentai" onClick={()=>open44('documents')}>{docRows.join('\n')||' '}</button></At>
   {B([419,583,56,19],'Pap. inf.',()=>open44('additional'))}{B([419,601,56,19],'Dok. sąr.',()=>open44('documents'))}{B([419,628,56,19],'MDAS P.',onItem,false,-1)}
   {item===1&&B([419,646,56,19],'Failai',()=>setList('attachments'))}
    {F([598,645,105,21],G+'/statisticalValue[1]','46 · Statistinė vertė')}
   </div>
   {main&&<>
   {B([515,668,66,19],'Sąrašas',()=>setList('deferred'))}
   <At rect={[401,688,26,21]}><CardInput label="48 · Garantijos rūšis" value={deferredRows(tree)[0]?.guarantee_type} readOnly onClick={()=>setList('deferred')} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();setList('deferred')}}}/></At>
   <At rect={[427,688,155,21]} className="ex-deferred-inline-host"><ExDeferredInline ctx={ctx} onList={()=>setList('deferred')}/></At>
    {B([582,688,20,21],'…',()=>setList('deferred'))}
   </>}
   {slot.showTaxes&&<div className="ex-native-tax-controls" style={{position:'absolute',left:0,top:main?0:-429,width:775}}>
   <At rect={[34,703,367,138]} className="ex-native-taxes"><table aria-label="47 · Blanko mokesčių lentelė"><colgroup>{[40,99,99,100,25].map((width,i)=><col key={i} style={{width}}/>)}</colgroup><tbody>{taxes.map((row,i)=><tr key={i} tabIndex={0} aria-label={'47 · Mokesčio eilutė '+(i+1)} onDoubleClick={e=>openTaxRow(row,e)} onKeyDown={e=>taxKey(row,e)}>{[row.type,row.basis,row.rate,row.amount,row.payment].map((v,j)=><td key={j} title={v}>{v}</td>)}</tr>)}{!readOnly&&<tr tabIndex={0} aria-label="47 · Nauja mokesčio eilutė" title="Dukart spustelėkite arba paspauskite Enter / +" onDoubleClick={e=>openTaxRow(null,e)} onKeyDown={e=>taxKey(null,e)}>{Array.from({length:5},(_,i)=><td key={i}>&nbsp;</td>)}</tr>}</tbody></table></At>
    {B([143,668,256,20],'Mokesčių lentelė',()=>openTax(),!ctx.goods)}{F([266,841,114,18],G+'/totalDutiesAndTaxesAmount[1]','47 · Mokesčių suma')}
   </div>}
   {main&&<>
   <NativePrincipal ctx={ctx} run={run} field14Path={representation.field14Path}/>
   {L([119,944,140,17],R,'principal_place','50 · Vieta')}<At rect={[264,944,77,17]}><ExDateField ctx={ctx} dateKey="principal_date" label="50 · Data"/></At>
   <At rect={[689,1047,85,21]}><ExDateField ctx={ctx} dateKey="signature_date" label="54 · Data"/></At>{L([492,1058,170,21],R,'signature_place','54 · Vieta')}
    {L([491,1099,275,21],R,'signature_name','54 · Deklaranto atstovas, pirma eilutė')}{L([491,1118,275,21],R,'signature_position','54 · Deklaranto atstovas, antra eilutė')}{signature.derived.includes('signature_other')?<At rect={[491,1137,275,21]} className="ex-signature-certificate"><span>Pažymėjimo Nr.:</span><CardInput label="54 · Deklaranto atstovas, trečia eilutė" value={signature.values.signature_other} title={signature.notice} readOnly/></At>:L([491,1137,275,21],R,'signature_other','54 · Deklaranto atstovas, trečia eilutė')}
   </>}
  </div></div>
  {list==='previousProjection'&&<FieldDialog portal title="40 · Ankstesni dokumentai ir XML lygmuo" onClose={()=>setList(null)}>
   <p>Tik rodymas. Siuntos ir prekės dokumentai lieka savo XML lygyje; jie neperkeliami ir nedubliuojami.</p>
   <table><thead><tr><th>Lygmuo</th><th>Rūšis</th><th>Numeris</th><th>Prekės nuoroda</th></tr></thead><tbody>{previousDisplay.rows.map(row=><tr key={row.path}><td>{row.label}</td><td>{row.type}</td><td>{row.reference}</td><td>{row.goodsItemIdentifier===null?'Netaikoma šiame lygyje':row.goodsItemIdentifier}</td></tr>)}</tbody></table>
  </FieldDialog>}
  {list==='selectiveCopy'?<ExSelectiveCopy ctx={ctx} initialMode={copyMode} onClose={closeCopy}/>:list==='documents'||list==='additional'?<Ex44Dialog ctx={ctx} item={item} mode={list} scale={scale} renderField={renderField} onClose={close44}/>:list==='packaging'?<ExPackaging ctx={ctx} scale={scale} anchor={recipientAnchor} onClose={()=>setList(null)}/>:list==='return'?<ExReturnCodes ctx={ctx} path={G} scale={scale} onClose={()=>setList(null)}/>:list==='units'?<ExUnitList ctx={ctx} path={G} scale={scale} onClose={()=>setList(null)}/>:list==='containers'?<ExContainers ctx={ctx} scale={scale} anchor={recipientAnchor} onClose={()=>setList(null)}/>:list==='goodsCatalogue'?<ExGoodsCatalogue ctx={ctx} onClose={()=>setList(null)}/>:list==='commodity'?<ExCommodityCodes ctx={ctx} onClose={()=>setList(null)} onGoods={()=>setList('goodsCatalogue')}/>:list==='attachments'?<ExAttachments recordId={ctx.recordId} readOnly={readOnly} scale={scale} onClose={()=>setList(null)}/>:list==='goodsImport'?<ExGoodsImport ctx={ctx} onClose={()=>setList(null)}/>:['departure','departureSingle','previous','previousSingle'].includes(list)?<ExNativeList ctx={ctx} path={list.startsWith('departure')?p.departure:G+'/PreviousDocument'} kind={list.startsWith('departure')?'departure':'previous'} single={list.endsWith('Single')} scale={scale} anchor={recipientAnchor} onClose={()=>setList(null)}/>:list==='taxRow'?<ExTaxRow ctx={ctx} path={G} selection={taxSelection} anchor={taxAnchor} scale={scale} onClose={()=>setList(null)} onDetails={(taxes,tree)=>{setTaxDetailDraft({taxes,tree});setList('taxes')}}/>:list==='taxes'?<ExTaxes ctx={ctx} path={G} selection={taxSelection} initialTaxes={taxDetailDraft?.taxes} initialTree={taxDetailDraft?.tree} onClose={()=>setList(null)}/>:list==='mif'||list==='mifGoods'?<ExMif ctx={ctx} path={list==='mifGoods'?G:null} onClose={()=>setList(null)}/>:list==='recipients'||list==='singleRecipient'||list==='recipientDelivery'?<ExRecipients ctx={ctx} scale={scale} anchor={recipientAnchor} mode={list==='recipients'?'list':'single'} onSelect={list==='recipientDelivery'?node=>ctx.onChange(copyDeliveryValues(spec,tree,partyEditValues(recipientSchema(spec),node),S+'/DeliveryTerms[1]')):undefined} onClose={()=>setList(null)}/>:list==='totals'?<ExPaperTotals ctx={ctx} onClose={()=>setList(null)}/>:list==='deferred'?<ExDeferredPayments ctx={ctx} onClose={()=>setList(null)}/>:list&&list!=='previousProjection'&&<ExPaperList ctx={ctx} path={G} kind={list} onClose={()=>setList(null)}/>}
 </>;
}



