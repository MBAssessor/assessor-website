import SchemaTemporalField from './SchemaTemporalField';
import React,{useContext,useEffect,useRef,useState} from 'react';
import {useWorkWindow} from './WorkWindowContext';
import FieldDialog from './FieldDialog';
import GroupEditor from './GroupEditor';
import ProfileSupplement from './ProfileSupplement';
import {paperProjection,projectionGoods} from './paperProjection';
import FieldCodeChoices from './FieldCodeChoices';
import ExOriginRegion from './ExOriginRegion.jsx';
import {changeExOrigin,exOriginItemPath} from './exOriginRegion';
import PartyPicker from './PartyPicker';
import PartyInlineDetails from './PartyInlineDetails';
import {partyUsesIdentification} from './partyApplication';
import BDTypeDialog from './BDTypeDialog';
import {conditionalFieldState,readBrowserBdPreferences} from './bdTypeModel';
import {useAuth} from './auth';
import {focusCustomsField} from './focusCustomsField';
import {replaceLayoutParent} from './declarationLayout';
import {blankNode,paperField,paperPaths,replacePaperNode,setPaperValue} from './paperBlankModel';
import './DeclarationBlank.css';
import {documentCodelist} from './documentCodelists';
import {SupplementWindow,SupplementDocuments} from './SupplementWindow';
import ExOriginalSheet from './ExOriginalSheet';
import Ex44Dialog from './Ex44Dialog';
import ExGoodsCount from './ExGoodsCount.jsx';
import {ExDateDraftContext} from './ExDateField';
import {exPageCounts} from './exPageCounts';
import {exGoodsNavigationTarget,exSheetNavigationState,exSupplementPageTarget,exSheetNavigationContextProblem,exSheetNavigationBlocker,exFieldNavigationTarget} from './exSheetNavigation';

function ExPageNumber({item,pageCounts,onNavigate}){
 const state=exSheetNavigationState({item,pageCounts}),canonical=state.supported?String(state.pageNumber):'';
 const [value,setValue]=useState(canonical);
 useEffect(()=>setValue(canonical),[canonical,item,state.pageCount,state.itemsPerSupplement]);
 const apply=()=>{const requested=value;setValue(canonical);if(requested!==canonical)onNavigate(requested)};
 return <label>Lapas <input aria-label="Papildomo lapo numeris" title={state.supported?(state.provisional?state.reason+' ':'')+'Įveskite papildomo lapo numerį ir paspauskite Enter. Pagrindinis lapas – „Pirma prekė“.':state.reason} inputMode="numeric" maxLength={4} value={value} disabled={!state.supported||state.pageCount<2} style={{width:52,minWidth:40,boxSizing:'border-box'}} onChange={e=>setValue(e.target.value)} onBlur={apply} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();e.stopPropagation();apply()}if(e.key==='Escape'){e.preventDefault();e.stopPropagation();setValue(canonical)}}}/> iš {state.supported?state.pageCount:'—'}</label>;
}

export function Cell({x,y,w,h,title,children,inactive=false,className=''}){
 return <section className={'sad-cell '+(inactive?'sad-inactive ':'')+className} style={{left:x,top:y,width:w,height:h}} aria-label={title}>
  <div className="sad-caption">{title}</div><div className="sad-cell-body">{children}</div>
 </section>;
}
export function PaperField({ctx,path,label,multiline=false,grow=1,idPrefix,tabIndex,displayValue,displayTitle,onFocus,onBlur}){
 path=ctx.resolve?ctx.resolve(path):path;
 const f=paperField(ctx.spec,ctx.tree,path);
 const boundList=f.schema&&documentCodelist(ctx.spec.id,f.schema.path);
 if(boundList)f.schema={...f.schema,codelist:boundList};
 const fieldId=(idPrefix||ctx.idPrefix||'paper-')+path;
 const issues=ctx.issues.filter(i=>i.path===path||i.path===path.replace(/\[1\]$/,''));
 const conditions=ctx.conditions.filter(i=>i.path===path||i.path===path.replace(/\[1\]$/,''));
 const text=issues.map(i=>i.message).concat(conditions.map(i=>i.reason)).join(' ');
 const condition=conditionalFieldState(ctx.conditions,path,f.value);
 const indexed=path.match(/^(.*\/[^/]+)\[(\d+)\]\//);
 const missingPrevious=indexed&&Number(indexed[2])>1&&!paperField(ctx.spec,ctx.tree,indexed[1]+'['+(Number(indexed[2])-1)+']').node;
 const disabled=!f.available||f.ambiguous||condition.disabled||missingPrevious;
 const notice=missingPrevious?'Pirmiausia užpildykite ankstesnę šios grupės eilutę.':condition.prohibited?condition.reason+(f.value?' Įrašyta reikšmė palikta; ją galima pataisyti arba išvalyti.':''):disabled?(f.ambiguous?'Keli įrašai: atverkite visus duomenis.':`Netaikoma ${ctx.spec.record_type} · ${ctx.spec.message}`):text;
 const change=value=>exOriginItemPath(ctx.spec,path,'countryOfOrigin')?ctx.onChange(changeExOrigin(ctx.spec,ctx.tree,path,value,{readOnly:ctx.readOnly})):ctx.changeField?ctx.changeField(path,value):ctx.onChange(setPaperValue(ctx.spec,ctx.tree,path,value));
 if(exOriginItemPath(ctx.spec,path,'regionOfDispatch'))return <ExOriginRegion ctx={ctx} path={path} fieldId={fieldId} label="34b · Kilmės regionas" onChange={change} tabIndex={tabIndex} disabled={disabled}/>;
 const props={id:fieldId+'-input',value:displayValue??f.value,disabled,readOnly:ctx.readOnly||f.schema?.system,tabIndex:f.schema?.system?-1:tabIndex,'aria-label':label,'aria-invalid':issues.length?true:undefined,title:[notice,displayTitle].filter(Boolean).join('\n')||label,onFocus,onBlur,onChange:e=>change(e.target.value)};
 return <div id={fieldId} data-paper-path={path} className={'sad-field'+(disabled?' sad-field-disabled':'')+(condition.prohibited?' sad-field-prohibited':'')+(issues.length?' sad-field-error':'')} style={{flex:grow}}>
  {multiline?<textarea {...props} rows={2}/>:['date','dateTime'].includes(f.schema?.facets?.base)?<SchemaTemporalField kind={f.schema.facets.base} value={props.value} onChange={change} inputProps={props} contextKey={JSON.stringify([ctx.recordId,ctx.spec.id,ctx.clientId,path])}/>:<input {...props}/>}
  {!disabled&&!ctx.readOnly&&!f.schema?.system&&f.schema.codelist&&f.schema.codelist!=='-'&&<FieldCodeChoices qualifier={paperField(ctx.spec,ctx.tree,path.slice(0,path.lastIndexOf('/'))+'/ccQualifier[1]').value} schema={f.schema} spec={ctx.spec} root={ctx.tree} goods={ctx.goods} value={f.value} onChange={change}/>}
  {notice&&<span className="sad-sr-only">{notice}</span>}
 </div>;
}
export function Party({ctx,path,title,x,y,w,h,extra}){
 const [expanded,setExpanded]=useState(false);
 path=ctx.resolve?ctx.resolve(path):path;
 const f=paperField(ctx.spec,ctx.tree,path),snapshot=f.node?.registry_snapshot;
 const identity=paperField(ctx.spec,ctx.tree,path+'/identificationNumber[1]').value;
 const identityOnly=partyUsesIdentification(f.schema,identity);
 const copied=Boolean(snapshot&&(snapshot.eori||'')===identity);
 const field=(suffix,label,grow=1)=>{
  const full=path+'/'+suffix+'[1]',available=paperField(ctx.spec,ctx.tree,full).available;
  if(suffix!=='identificationNumber'&&(identityOnly||(!available&&copied))){
   const key=suffix==='name'?'name':suffix.split('/').pop();
   const value=copied?(key==='name'?[snapshot.name,snapshot.details?.name2].filter(Boolean).join(' '):key==='streetAndNumber'&&h<100?[snapshot.street,snapshot.country,snapshot.postcode,snapshot.city].filter(Boolean).join(' '):snapshot[key==='streetAndNumber'?'street':key]||''):'';
   return <div className="sad-field" style={{flex:grow}}><input aria-label={title+' · '+label} value={value} readOnly title="Rekvizitai iš pasirinktos kortelės; redaguojami pilnų rekvizitų lange." onFocus={()=>setExpanded(true)}/></div>;
  }
  return <PaperField ctx={ctx} path={full} label={title+' · '+label} grow={grow}/>;
 };
 return <Cell x={x} y={y} w={w} h={h} title={title} inactive={!f.available} className={'sad-party'+(h<100?' sad-party-short':'')+(expanded?' sad-party-expanded':'')}>
  <div className="sad-party-id"><span>EORI Nr.</span>{field('identificationNumber','EORI')}
   {f.available&&!f.ambiguous&&<PartyPicker readOnly={ctx.readOnly} schema={f.schema} node={f.node||blankNode(f.schema)} onChange={node=>ctx.onChange(replacePaperNode(ctx.spec,ctx.tree,path,node))}/>} {extra}
   <button type="button" disabled={!f.available} className="sad-small-button" onClick={()=>ctx.open(path)} aria-label={title+' – visi duomenys'}>…</button>
  </div>
  <div className="sad-party-line" onClick={()=>{if(f.available)setExpanded(true)}}><span>Pavad.:</span>{field('name','Pavadinimas')}</div>
  <div className="sad-party-line" onClick={()=>{if(f.available)setExpanded(true)}}><span>Adresas:</span>{field('Address[1]/streetAndNumber','Gatvė ir numeris')}</div>
  <div className="sad-party-address">{field('Address[1]/country','Šalis',1)}{field('Address[1]/postcode','Pašto kodas',2)}{field('Address[1]/city','Miestas',5)}</div>
  {f.available&&<button type="button" className="sad-party-expand" aria-expanded={expanded} aria-label={title+' – išskleisti rekvizitus'} onClick={()=>setExpanded(!expanded)}>↕</button>}
  {expanded&&<PartyInlineDetails ctx={ctx} path={path} title={title} onClose={()=>setExpanded(false)} renderField={(context,p,label,multiline)=><PaperField ctx={context} path={p} label={label} multiline={multiline}/>}/>}
 </Cell>;
}
function firstMissing(spec,tree,path){
 const pieces=path.split('/');let current=pieces.shift();
 for(const piece of pieces){current+='/'+piece;const f=paperField(spec,tree,current);if(f.available&&!f.node&&f.schema.children.length)return current.replace(/\[\d+\]$/,'')}
 return path;
}
export default function DeclarationBlank({recordId,editorMetadata=null,onMifChange=null,onInvoiceChange=null,clientId=null,spec,tree,onChange,readOnly,lrn,issues=[],conditions=[],mifIssues=[],generalBlocks=[],renderFields,newDraft=false}){
 const {me}=useAuth();
 const workWindow=useWorkWindow(),windowActive=workWindow.active,windowActiveRef=useRef(windowActive);windowActiveRef.current=windowActive;
 const dateStore=useContext(ExDateDraftContext);
 const [typeOpen,setTypeOpen]=useState(()=>spec.id==='ex-ie515-3.10'&&newDraft&&!readOnly&&readBrowserBdPreferences(me?.client_id,me?.id).ask);
 const [selected,setSelected]=useState(1),[detail,setDetail]=useState(null),[target,setTarget]=useState(''),[revision,setRevision]=useState(0);
 const [goodsCountRequest,setGoodsCountRequest]=useState(null);
 const [navigationNotice,setNavigationNotice]=useState(''),navigationFrame=useRef(null),navigationCurrent=useRef(null);
 const ref=useRef(null),ex=spec.id==='ex-ie515-3.10';
 const rows=projectionGoods(spec,tree),goodsRows=rows.map(r=>r.node);
 const item=Math.min(selected,Math.max(1,goodsRows.length)),projection=paperProjection(spec,tree,item),{p,resolve,standard}=projection,G=p.goods,C=p.consignment,S=p.shipment,R=p.root;
 navigationCurrent.current={spec,tree,recordId,userId:me?.id,clientId:me?.client_id,item,readOnly,goodsCount:goodsRows.length,pendingDates:Object.keys(dateStore?.drafts||{}).length>0};
 useEffect(()=>()=>{if(navigationFrame.current!==null)cancelAnimationFrame(navigationFrame.current)},[]);
 useEffect(()=>setNavigationNotice(''),[item,spec,recordId]);
 const available=path=>paperField(spec,tree,resolve(path)).available;
 const open=path=>{setTarget(firstMissing(spec,tree,resolve(path)));setRevision(v=>v+1);setDetail('all')};
 const ctx={recordId,clientId,spec,tree,editorMetadata,onMifChange,onInvoiceChange,onChange,readOnly,issues,conditions,mifIssues,goods:goodsRows[item-1]||null,open,resolve,projection};
 const F=(path,label,props={})=><PaperField key={path} ctx={ctx} path={path} label={label} {...props}/>;
 const V=path=>paperField(spec,tree,resolve(path)).value;
 const button=(label,path)=><button type="button" disabled={!available(path)} onClick={()=>open(path)}>{label}</button>;
 useEffect(()=>{
  if(!ex||!windowActive)return;
  const editor=ref.current,toolbar=editor?.closest('.customs-form')?.querySelector('.customs-toolbar');
  if(!toolbar)return;
  const measure=()=>{const style=getComputedStyle(toolbar);editor.style.setProperty('--ex-navigator-top',`${style.position==='sticky'?(parseFloat(style.top)||0)+toolbar.getBoundingClientRect().height:0}px`)};
  measure();const observer=new ResizeObserver(measure);observer.observe(toolbar);window.addEventListener('resize',measure);
  return()=>{observer.disconnect();window.removeEventListener('resize',measure)};
 },[ex,windowActive]);
 useEffect(()=>{
  const form=ref.current?.closest('.customs-form');
  const navigate=e=>{
   if(!windowActiveRef.current||e.paperHandled||typeof e.detail!=='string')return;
   if(ex){e.paperHandled=true;e.stopImmediatePropagation();requestFieldNavigation(e.detail);return}
   const found=projectionGoods(spec,tree).findIndex(r=>e.detail===r.path||e.detail.startsWith(r.path+'/'));if(found>=0)setSelected(found+1);else if(ex)setSelected(1);
   setTarget(e.detail);setRevision(v=>v+1);
  };
  form?.addEventListener('customs-field-navigation',navigate,true);
  return()=>form?.removeEventListener('customs-field-navigation',navigate,true);
 },[spec,tree,ex]);
 useEffect(()=>{
  if(!target||!windowActive)return;
  const frame=requestAnimationFrame(()=>{
   if(!windowActiveRef.current)return;
   const form=ref.current?.closest('.customs-form');
   if(detail){
    const event=new CustomEvent('customs-field-navigation',{detail:firstMissing(spec,tree,target)});event.paperHandled=true;form?.dispatchEvent(event);
    focusCustomsField(form,firstMissing(spec,tree,target));return;
   }
   const cell=ref.current?.querySelector('#'+CSS.escape('paper-'+target));
   const input=cell?.querySelector('input:not(:disabled),textarea:not(:disabled)');
   if(input&&input.getClientRects().length){form?.querySelectorAll('[data-navigation-target]').forEach(n=>n.removeAttribute('data-navigation-target'));cell.setAttribute('data-navigation-target','true');cell.scrollIntoView({block:'center'});input.focus({preventScroll:true})}
   else setDetail('all');
  });
  return()=>cancelAnimationFrame(frame);
 },[target,revision,item,detail,spec,windowActive]);
 const close=()=>{setDetail(null);setTarget('')};
 const docRows=['PreviousDocument','SupportingDocument','TransportDocument','AdditionalInformation','AdditionalReference'].flatMap(tag=>{
  const node=goodsRows[item-1];return (node?.children||[]).filter(n=>n.tag===tag).map(n=>[n.children.find(c=>c.tag==='type'||c.tag==='code')?.text,n.children.find(c=>c.tag==='referenceNumber'||c.tag==='text')?.text].filter(Boolean).join(' '));
 });
 const taxes=goodsRows[item-1]?.children.filter(n=>n.tag==='DutiesAndTaxes')||[];
 const totalPackages=goodsRows.flatMap(n=>n.children.filter(c=>c.tag==='Packaging')).map(n=>n.children.find(c=>c.tag==='numberOfPackages')?.text);
 const packages=totalPackages.length&&totalPackages.every(v=>/^\d+$/.test(v||''))?totalPackages.reduce((sum,v)=>sum+BigInt(v),0n).toString():'';
 const selectItem=index=>{setTarget('');setSelected(index)};
 const requestFieldNavigation=path=>navigate('field',path);
 function navigate(action,value){
  if(!windowActiveRef.current)return;
  if(!ex){selectItem(action==='previous'?item-1:action==='next'?item+1:Number(value));return}
  const opened=navigationCurrent.current;
  if(navigationFrame.current!==null)cancelAnimationFrame(navigationFrame.current);
  navigationFrame.current=requestAnimationFrame(()=>{
   navigationFrame.current=null;if(!windowActiveRef.current)return;const current=navigationCurrent.current,problem=exSheetNavigationContextProblem(opened,current);
   if(problem){setNavigationNotice(problem);return}
   const form=ref.current?.closest('.customs-form');
   const visibleCell=action==='field'?ref.current?.querySelector('#'+CSS.escape('paper-'+value)):null;
   const visibleInput=visibleCell&&Array.from(visibleCell.querySelectorAll('input:not(:disabled),select:not(:disabled),textarea:not(:disabled)')).find(input=>input.getClientRects().length);
   const blocked=exSheetNavigationBlocker(ref.current,{pendingDates:current.pendingDates});
   // A visible paper field can be focused without changing the rendered page
   // or opening a detail editor. Keep other pending fields visible for repair.
   if(visibleInput&&!(workWindow.rootRef.current||ref.current.ownerDocument).querySelector('dialog[open]')){
    setTarget('');setNavigationNotice('');form?.querySelectorAll('[data-navigation-target]').forEach(node=>node.removeAttribute('data-navigation-target'));visibleCell.setAttribute('data-navigation-target','true');visibleCell.scrollIntoView({block:'center'});visibleInput.focus({preventScroll:true});return;
   }
   if(blocked){setNavigationNotice(blocked.reason);blocked.element?.focus();blocked.element?.reportValidity?.();return}
   try{
    let next;
    if(action==='field'){
     const result=exFieldNavigationTarget({path:value,goodsPaths:projectionGoods(current.spec,current.tree).map(row=>row.path)});
     if(!result.accepted){setNavigationNotice(result.reason);return}
     setNavigationNotice('');setSelected(result.item);setTarget(value);setRevision(version=>version+1);return;
    }else if(action==='page'){
     const result=exSupplementPageTarget({item:current.item,pageCounts:exPageCounts(current.spec,current.tree),value});
     if(!result.accepted){setNavigationNotice(result.reason);return}next=result.item;
    }else if(action==='select'){
     next=Number(value);if(!Number.isSafeInteger(next)||next<1||next>current.goodsCount)throw new Error('Pasirinkta prekė neegzistuoja.');
    }else next=exGoodsNavigationTarget({item:current.item,goodsCount:current.goodsCount,action});
    setNavigationNotice('');selectItem(next);
   }catch(error){setNavigationNotice(error.message)}
  });
 }
 const goodsNavigation=(modeButton=null)=><nav className={'sad-sheet-tabs'+(ex?' ex-native-navigator':'')} aria-label="Blanko prekių lapai">{ex&&<button type="button" aria-label="Pirma prekė" disabled={item<=1} onClick={()=>navigate('first')}>|←</button>}<button type="button" aria-label="Ankstesnė prekė" disabled={ex?goodsRows.length<=1:item<=1} onClick={()=>navigate('previous')}>←</button><label>Prekė <select value={item} onChange={e=>navigate('select',e.target.value)}>{goodsRows.map((_,i)=><option key={i} value={i+1}>{standard?i+1:rows[i].label}</option>)}</select> iš {goodsRows.length}</label>{ex&&<ExPageNumber item={item} pageCounts={exPageCounts(spec,tree)} onNavigate={value=>navigate('page',value)}/>}<button type="button" aria-label="Kita prekė" disabled={ex?goodsRows.length<=1:item>=goodsRows.length} onClick={()=>navigate('next')}>→</button>{ex&&<button type="button" aria-label="Paskutinė prekė" disabled={item>=goodsRows.length} onClick={()=>navigate('last')}>→|</button>}{ex&&modeButton} {ex&&<ExGoodsCount ctx={ctx} item={item} onApplied={selectItem} request={goodsCountRequest} onRequestHandled={()=>setGoodsCountRequest(null)}/>} {button(ex?'Visi prekės duomenys':'Prekių sąrašas ir pridėjimas',standard?S+'/GoodsItem':R)}</nav>;
 return <div ref={ref} className="sad-editor">
  <div className="sad-view-tools"><span>{ex?'EX blankas':'Blankas · 100 %'}</span>{button('Visi duomenų elementai',R)}<span className="sad-view-hint">Detalūs duomenys – paspaudus „…“</span></div>
  {ex&&navigationNotice&&<p role="status" className="ex-native-error">{navigationNotice}</p>}
  {ex?<ExOriginalSheet renderNavigation={goodsNavigation} onGoodsCount={count=>setGoodsCountRequest({count})} ctx={ctx} item={item} goodsRows={goodsRows} lrn={lrn} onSelectItem={index=>{setTarget('');setSelected(index)}} renderField={(context,path,label,multiline,fieldProps={})=><PaperField ctx={context} path={path} label={label} multiline={multiline} {...fieldProps}/>} onType={()=>setTypeOpen(true)} onGeneral={()=>{setTarget('');setDetail('general')}} onItem={index=>{setSelected(index);setTarget('');setDetail('item')}} onDocuments={()=>{setTarget('');setDetail('documents')}}/>:<div className="sad-scroll"><div className="sad-sheet" aria-label={spec.record_type+' deklaracijos blankas'}>
   <div className="sad-header">
    <div className="sad-form-title">{ex?<button type="button" onClick={()=>setTypeOpen(true)}>BD rinkinio tipas…</button>:<>BD rinkinio tipas…</>} <strong>{spec.record_type} (Su papildomais lapais)</strong></div><div className="sad-left-strip" aria-hidden="true"/>
    <Party ctx={ctx} path={p.exporter} title="2 Siuntėjas / eksportuotojas" x={40} y={20} w={460} h={130}/>
    <Cell x={500} y={0} w={160} h={65} title="1 D E K L A R A C I J A"><div className="sad-row">{F(R+'/declarationType[1]','Deklaracijos tipas')}{F(R+'/additionalDeclarationType[1]','Papildomas deklaracijos tipas')}</div></Cell>
    <Cell x={660} y={0} w={310} h={108} title="A MUITINĖS ĮSTAIGA"><div className="sad-office-date">{V(S+'/dateOfAcceptance[1]')}</div><div className="sad-mrn">{V(R+'/mrn[1]')}</div><div className="sad-row">{F(p.office+'/referenceNumber[1]','Muitinės įstaigos kodas')}<button type="button" onClick={()=>{setTarget('');setDetail('general')}}>{['TR','TIR'].includes(spec.record_type)?'NTKS B.':'MDAS B.'}</button></div></Cell>
    <Cell x={500} y={65} w={80} h={43} title="3 Lapai" inactive/>
    <Cell x={580} y={65} w={80} h={43} title="4 Krov. apr." inactive/>
    <Cell x={500} y={108} w={80} h={42} title="5 Iš viso prekių"><span className="sad-readout">{goodsRows.length||''}</span></Cell>
    <Cell x={580} y={108} w={80} h={42} title="6 Iš viso vietų"><span className="sad-readout">{packages}</span></Cell>
    <Cell x={660} y={108} w={310} h={42} title="7 Registracijos numeris"><span className="sad-readout" title="Naujam blankui numeris preliminarus, skiriamas išsaugant">{V(R+'/lrn[1]')||lrn}</span></Cell>
    <Party ctx={ctx} path={p.recipient} title="8 Gavėjas" x={40} y={150} w={460} h={128}/>
    <Party ctx={ctx} path={ex?R+'/PersonResponsibleForFinancialSettlement[1]':p.declarant} title={ex?'9 Asmuo, atsakingas už finansinį atsiskaitymą':'9 Deklarantas'} x={500} y={150} w={470} h={86}/>
    <Cell x={500} y={236} w={90} h={42} title="10 Paskutinė" inactive/><Cell x={590} y={236} w={78} h={42} title="11 Prekiauj. š." inactive/>
    <Cell x={668} y={236} w={230} h={42} title="12 Vertės detalizacija">{button('MĮF',S+'/AdditionsAndDeductions')}</Cell><Cell x={898} y={236} w={72} h={42} title="13 BŽŪP" inactive/>
    <Party ctx={ctx} path={ex?p.declarant:p.representative} title="14 Deklarantas / atstovas" x={40} y={278} w={460} h={86} extra={ex||!standard?button('Atst.',p.representative):null}/>
    <Cell x={500} y={278} w={230} h={42} title="15 Šalis siuntėja / eksportuotoja" inactive/>
    <Cell x={730} y={278} w={120} h={42} title="15a Šalies siunt. kod.">{F(p.country,'Išsiuntimo / eksporto šalis')}</Cell>
    <Cell x={850} y={278} w={120} h={42} title="17a Šalies gavėj. kod.">{F(S+'/countryOfDestination[1]','Paskirties šalis')}</Cell>
    <Cell x={500} y={320} w={230} h={44} title="16 Kilmės šalis" inactive/><Cell x={730} y={320} w={240} h={44} title="17 Šalis gavėja" inactive/>
    <Cell x={40} y={364} w={410} h={42} title={'18 Transporto priemonė '+(ex?'išvykstant':'atvykstant')}><div className="sad-row">{F(p.departure+'/identificationNumber[1]','Transporto priemonės numeris')}{F(p.departure+'/nationality[1]','Transporto registracijos šalis',{grow:.22})}{button('…',p.departure)}</div></Cell>
    <Cell x={450} y={364} w={50} h={42} title="19 Kont.">{F(C+'/containerIndicator[1]','Konteinerio požymis')}</Cell>
    <Cell x={500} y={364} w={470} h={42} title="20 Pristatymo sąlygos"><div className="sad-row">{F(S+'/DeliveryTerms[1]/incotermCode[1]','INCOTERMS',{grow:1})}{F(S+'/DeliveryTerms[1]/location[1]','Pristatymo vieta',{grow:4})}{F(S+'/DeliveryTerms[1]/country[1]','Pristatymo šalis',{grow:.7})}{button('…',S+'/DeliveryTerms')}</div></Cell>
    <Cell x={40} y={406} w={460} h={42} title="21 Aktyvioji transporto priemonė pasienyje"><div className="sad-row">{F(C+'/ActiveBorderTransportMeans[1]/identificationNumber[1]','Pasienio transporto numeris')}{F(C+'/ActiveBorderTransportMeans[1]/nationality[1]','Pasienio transporto šalis',{grow:.18})}{button('…',C+'/ActiveBorderTransportMeans')}</div></Cell>
    <Cell x={500} y={406} w={230} h={42} title="22 Valiuta ir bendra faktūrinė vertė"><div className="sad-row">{F(p.invoice+'/invoiceCurrency[1]','Sąskaitos valiuta',{grow:1})}{F(p.invoice+'/totalAmountInvoiced[1]','Bendra sąskaitos suma',{grow:3})}</div></Cell>
    <Cell x={730} y={406} w={190} h={42} title="23 Kursas">{F(p.invoice+'/exchangeRate[1]','Valiutos kursas')}</Cell><Cell x={920} y={406} w={50} h={42} title="24 Sand.">{F(S+'/natureOfTransaction[1]','Sandorio pobūdis')}</Cell>
    <Cell x={40} y={448} w={116} h={42} title="25 Transporto rūšis pasienyje">{F(C+'/modeOfTransportAtBorder[1]','Transporto rūšis pasienyje')}</Cell>
    <Cell x={156} y={448} w={116} h={42} title="26 Vidaus transporto rūšis">{F(C+'/inlandModeOfTransport[1]','Vidaus transporto rūšis')}</Cell>
    <Cell x={272} y={448} w={228} h={42} title={ex?'27 Pakrovimo vieta':'27 Iškrovimo vieta'} inactive/>
    <Cell x={500} y={448} w={470} h={84} title="28 Finansiniai ir banko duomenys" inactive><div className="sad-bank-labels">a/s:<br/>banko p.:<br/>banko kod.:</div></Cell>
    <Cell x={40} y={490} w={230} h={42} title={ex?'29 Išvykimo per sieną įstaiga':'29 Atvykimo per sieną įstaiga'}>{F(R+(ex?'/CustomsOfficeOfExit[1]':'/CustomsOfficeAtBorder[1]')+'/referenceNumber[1]','29 Muitinės įstaiga',{idPrefix:'paper-box29-'})}</Cell>
    <Cell x={270} y={490} w={230} h={42} title="30 Prekių buvimo vieta"><div className="sad-row">{F(C+'/LocationOfGoods[1]/authorisationNumber[1]','Prekių vietos leidimo numeris')}{button('…',C+'/LocationOfGoods')}</div></Cell>
   </div>
   <div className="sad-goods">
    <Cell x={0} y={0} w={532} h={43} title="31 Krovinio vietos ir prekės aprašymas"><div className="sad-row sad-indent"><span>1-Pak.:</span>{F(G+'/Packaging[1]/numberOfPackages[1]','Pakuočių skaičius',{grow:1})}{F(G+'/Packaging[1]/typeOfPackages[1]','Pakuotės rūšis',{grow:1})}{F(G+'/Packaging[1]/shippingMarks[1]','Pakuočių ženklai',{grow:3})}{button('…',G+'/Packaging')}</div></Cell>
    <Cell x={532} y={0} w={40} h={43} title="32 Prekė">{F(G+'/goodsItemNumber[1]','Prekės numeris')}</Cell>
    <Cell x={572} y={0} w={398} h={43} title="33 Prekės kodas"><div className="sad-row">{F(G+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]','HS kodas',{grow:3})}{F(G+'/CommodityCode[1]/combinedNomenclatureCode[1]','KN kodas',{grow:1})}{F(G+'/CommodityCode[1]/taricCode[1]','TARIC kodas',{grow:1})}{button('…',G+'/CommodityCode')}</div></Cell>
    <Cell x={0} y={43} w={594} h={149} title="" className="sad-description"><span className="sad-side-label">31 Prekės aprašymas</span>{F(G+'/descriptionOfGoods[1]','Prekės aprašymas',{multiline:true})}</Cell>
    <Cell x={594} y={43} w={116} h={43} title="34 Kilmės šalies k.">{F(G+'/countryOfOrigin[1]','Kilmės šalis')}</Cell><Cell x={710} y={43} w={160} h={43} title="35 Bruto masė (kg)">{F(G+'/grossMass[1]','Bruto masė')}</Cell><Cell x={870} y={43} w={100} h={43} title="36 Preferencija">{F(G+'/preference[1]','Preferencija')}</Cell>
    <Cell x={594} y={86} w={116} h={43} title="37 PROCEDŪRA"><div className="sad-row">{F(G+'/Procedure[1]/requestedProcedure[1]','Prašoma procedūra')}{F(G+'/Procedure[1]/previousProcedure[1]','Ankstesnė procedūra')}{button('…',G+'/AdditionalProcedure')}</div></Cell><Cell x={710} y={86} w={160} h={43} title="38 Neto masė (kg)">{F(G+'/netMass[1]','Neto masė')}</Cell><Cell x={870} y={86} w={100} h={43} title="39 Kvota">{F(G+'/quotaOrderNumber[1]','Kvotos eilės numeris')}</Cell>
    <Cell x={594} y={129} w={376} h={43} title="40 Bendroji deklaracija / pirminis dokumentas"><div className="sad-row">{F(G+'/PreviousDocument[1]/type[1]','Ankstesnio dokumento rūšis',{grow:1})}{F(G+'/PreviousDocument[1]/referenceNumber[1]','Ankstesnio dokumento numeris',{grow:4})}{button('…',G+'/PreviousDocument')}</div></Cell>
    <Cell x={594} y={172} w={200} h={43} title="41 Papildomas matavimo vienetas">{F(G+'/supplementaryUnits[1]','Papildomas kiekis')}</Cell><Cell x={794} y={172} w={140} h={43} title="42 Prekės vertė">{F(G+'/itemAmountInvoiced[1]','Prekės sąskaitos suma')}</Cell><Cell x={934} y={172} w={36} h={43} title="43 VĮ">{F(G+'/valuationMethod[1]','Muitinio įvertinimo metodas')}</Cell>
    <Cell x={0} y={192} w={594} h={110} title="44 Papildoma informacija / pateikiami dokumentai" className="sad-documents"><div className="sad-doc-summary">{docRows.join(', ')}</div><div className="sad-doc-buttons">{button('Pap. inf.',G+'/AdditionalInformation')}<button type="button" onClick={()=>{setTarget('');setDetail('documents')}}>Dok. sąr.</button><button type="button" onClick={()=>{setTarget('');setDetail('item')}}>MDAS P.</button>{button('Visi dok.',G+'/TransportDocument')}</div></Cell>
    <Cell x={594} y={215} w={200} h={87} title="" inactive/>
    <Cell x={794} y={215} w={176} h={43} title="45 Patikslinimas">{available(G+'/AdditionsAndDeductions')?button('MĮF',G+'/AdditionsAndDeductions'):<input disabled aria-label="45 Patikslinimas – netaikoma"/>}</Cell>
    <Cell x={794} y={258} w={176} h={44} title="46 Statistinė vertė">{F(G+'/statisticalValue[1]','Statistinė vertė')}</Cell>
    <Cell x={0} y={302} w={500} h={240} title="47 Mokesčių apskaičiavimas" className="sad-taxes"><table><thead><tr>{['Tipas','Mokesčio pagrindas','Norma','Suma','MB'].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>{taxes.map((tax,i)=>{const value=tag=>tax.children.find(n=>n.tag===tag)?.text||'',base=tax.children.find(n=>n.tag==='TaxBase'),bv=tag=>base?.children.find(n=>n.tag===tag)?.text||'';return <tr key={i} onDoubleClick={()=>open(G+`/DutiesAndTaxes[${i+1}]`)}><td>{value('taxType')}</td><td>{bv('amount')||bv('quantity')}</td><td>{bv('taxRate')}</td><td>{value('payableTaxAmount')}</td><td>{value('methodOfPayment')}</td></tr>})}</tbody></table><div className="sad-tax-bottom">{button('Mokesčių duomenys',G+'/DutiesAndTaxes')}<span>Iš viso: {V(G+'/totalDutiesAndTaxesAmount[1]')}</span></div></Cell>
    <Cell x={500} y={302} w={230} h={54} title="48 Mokėjimo atidėjimas"><div className="sad-row">{F(R+'/DeferredPayments[1]/deferredPayment[1]','Mokėjimo atidėjimo numeris')}{button('…',R+'/DeferredPayments')}</div></Cell><Cell x={730} y={302} w={240} h={54} title="49 Muitinės sandėlis">{button('Sandėlio duomenys',S+'/Warehouse')}</Cell>
    <Cell x={500} y={356} w={470} h={186} title="B APSKAIČIAVIMO DETALIZACIJA" inactive/>
    <Party ctx={ctx} path={R+'/HolderOfTheTransitProcedure[1]'} title="50 Vykdytojas" x={0} y={542} w={650} h={110}/><Cell x={650} y={542} w={320} h={110} title="C IŠVYKIMO ĮSTAIGA">{F(R+'/CustomsOfficeOfDeparture[1]/referenceNumber[1]','Išvykimo įstaiga',{idPrefix:'paper-boxC-'})}</Cell>
    <Cell x={0} y={652} w={650} h={54} title="51 Numatytos tranzito įstaigos (ir šalys)">{button('Tranzito įstaigų sąrašas',R+'/CustomsOfficeOfTransitDeclared')}</Cell>
    <Cell x={0} y={706} w={600} h={54} title="52 Garantija">{available(R+'/Guarantee')?button('Garantijos duomenys',R+'/Guarantee'):<input disabled aria-label="Garantija – netaikoma"/>}</Cell><Cell x={600} y={706} w={370} h={54} title="53 Paskirties įstaiga (ir šalis)">{F(R+'/CustomsOfficeOfDestinationDeclared[1]/referenceNumber[1]','Paskirties įstaiga')}</Cell>
    <Cell x={0} y={760} w={600} h={130} title="D IŠVYKIMO ĮSTAIGOS TIKRINIMAS" inactive/><Cell x={600} y={760} w={370} h={130} title="54 Vieta ir data" inactive><span>Deklaranto / atstovo pavadinimas<br/>(vardas, pavardė) ir parašas</span></Cell>
   </div>
  </div></div>}
  {!ex&&goodsNavigation()}
  {standard&&['general','item'].includes(detail)&&<SupplementWindow key={detail+item} kind={detail} ctx={ctx} item={item} onClose={close} renderFields={renderFields} renderField={(context,path,label)=><PaperField ctx={context} path={path} label={label}/>}/>}
  {!standard&&['general','item'].includes(detail)&&<ProfileSupplement key={detail+item} kind={detail} ctx={ctx} onClose={close} renderField={(context,path,label)=><PaperField ctx={context} path={path} label={label}/>}/> }
  {detail==='documents'&&(ex?<Ex44Dialog ctx={ctx} item={item} onClose={close} renderField={(context,path,label,multiline)=><PaperField ctx={context} path={path} label={label} multiline={multiline}/>}/>:<SupplementDocuments ctx={ctx} item={item} onClose={close} renderField={(context,path,label)=><PaperField ctx={context} path={path} label={label}/>}/>)}
  {detail==='all'&&<GroupEditor key={target+revision} ctx={ctx} path={target||R} onClose={close} renderField={(context,path,label)=><PaperField ctx={context} path={path} label={label}/>}/>}
  {typeOpen&&<BDTypeDialog ctx={ctx} item={item} onClose={()=>setTypeOpen(false)}/>}
 </div>;
}
