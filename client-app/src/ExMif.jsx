import {editMifRow,reviewMifRow,mifRowReviewed} from './exMifReview.js';
import React,{useState,useRef,useEffect,useContext} from 'react';
import FieldDialog from './FieldDialog';
import {useAuth} from './auth';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import {ExDateDraftContext} from './ExDateField';
import {editMifValuationDate,mifDateSelectionStatus} from './exMifDateSelection';
import useExLocalDay from './useExLocalDay';
import {blankMifDate,captureMifContext,mifContextProblem,beginMifRateRequest,finishMifRateRequest,previewMifCalculation,commitMifCalculation} from './exMifDate';
import {exPaperTotals} from './exPaperTotals';
import {MIF_CODES,mifDraft,mifSummary,sumGoodsMif,mifRowEuro} from './exMif';
import './ExMif.css';
import {api} from './api';
import {paperField} from './paperBlankModel';

export default function ExMif({ctx,path=null,onClose}){
 const {me}=useAuth(),dateStore=useContext(ExDateDraftContext),now=useExLocalDay();
 const context={spec:ctx.spec,tree:ctx.tree,editorMetadata:ctx.editorMetadata,path,recordId:ctx.recordId,clientId:ctx.clientId??me?.client_id,userId:me?.id,readOnly:ctx.readOnly,conditions:ctx.conditions||[]};
 context.pendingBlankDate=['signature_date','principal_date'].some(key=>{const entry=dateStore?.drafts[JSON.stringify([context.recordId,context.spec.id,context.clientId,context.userId,key,context.readOnly])];return !!entry&&entry.base===(ctx.tree.paper_data?.values?.[key]??'')});
 const [opened]=useState(()=>captureMifContext(context)),initial=opened.tree,[originalDraft]=useState(()=>mifDraft(opened.spec,initial,opened.path,opened.editorMetadata)),[draft,setDraft]=useState(originalDraft);
 const [selected,setSelected]=useState('01EK'),[error,setError]=useState('');
 const [loading,setLoading]=useState(false),revision=useRef(0),requestId=useRef(0),mounted=useRef(true),latest=useRef(context);latest.current=context;
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;requestId.current++}},[]);
 const contextProblem=mifContextProblem(opened,context,{view:true}),locked=ctx.readOnly||!!contextProblem;
 const {requestClose:close,confirmation}=useDiscardConfirmation({dirty:JSON.stringify(originalDraft)!==JSON.stringify(draft),onClose});
 const change=(key,value)=>{revision.current++;setError('');setDraft(d=>key==='valuation_date'?editMifValuationDate(d,value):({...d,[key]:value}))};
 const updateCurrency=value=>{revision.current++;setError('');setDraft(d=>({...d,currency:value.toUpperCase(),rate:value.toUpperCase()==='EUR'?'1':'',invoice_quote:undefined}))};
 const loadRates=async(useBlankDate=false)=>{
  const token=++requestId.current;setLoading(true);setError('');
  try{
   const request=beginMifRateRequest(opened,latest.current,draft,{revision:revision.current,useBlankDate});
   const catalog=await api('/api/reference-data/customs-exchange-rates?on='+encodeURIComponent(request.draft.valuation_date));
   if(!mounted.current||token!==requestId.current)return;
   const next=finishMifRateRequest(request,latest.current,revision.current,catalog);revision.current++;setDraft(next);
  }catch(e){if(mounted.current&&token===requestId.current)setError(typeof e.detail==='string'?e.detail:e.message)}
  finally{if(mounted.current&&token===requestId.current)setLoading(false)}
 };
 let blankDate=null,blankDateProblem='';try{blankDate=blankMifDate(initial,now)}catch(e){blankDateProblem=e.message}
 const dateSelection=mifDateSelectionStatus(initial,draft,now);
 let preview=null,problem=contextProblem;try{preview=previewMifCalculation(opened,context,draft)}catch(e){problem=e.message}
 let summary=preview?.summary;try{if(!summary)summary=mifSummary(draft)}catch{}
 const itemIndex=path?Number(path.match(/GoodsItem\[(\d+)\]/)?.[1])-1:-1;
 const itemNumber=path?paperField(ctx.spec,initial,path+'/goodsItemNumber[1]').value:'';
 const shownRows=path&&draft.distribute&&preview?preview.results[itemIndex].rows:!path&&!draft.distribute&&preview?sumGoodsMif(ctx.spec,preview.tree):draft.rows;
 const sums=()=>{revision.current++;const totals=exPaperTotals(ctx.spec,initial);if([totals.gross,totals.net,totals.invoice].some(t=>t.value===null)){setError('Užpildykite kiekvienos prekės bruto, neto masę ir 42 laukelio vertę.');return}setError('');setDraft(d=>({...d,gross:totals.gross.value,net:totals.net.value,invoice:totals.invoice.value}))};
 const apply=()=>{try{(ctx.onMifChange||ctx.onChange)(commitMifCalculation(opened,latest.current,draft));onClose()}catch(e){setError(e.message)}};
 const toggle=value=>{revision.current++;try{setDraft(d=>({...d,distribute:value,rows:value?d.rows:sumGoodsMif(ctx.spec,initial)}));setError('')}catch(e){setError(e.message)}};
 const input=(key,label,readOnly=false)=><input aria-label={label} value={draft[key]} inputMode="decimal" maxLength={24} readOnly={locked||readOnly} onChange={e=>change(key,e.target.value)}/>;
 const rowsReadOnly=locked||!!path&&draft.distribute||!path&&!draft.distribute;
 return <><FieldDialog portal title={'Muitinio įvertinimo forma – '+(path?'Prekė Nr. '+(itemNumber||itemIndex+1):'Bendra dalis')} className="ex-mif" onClose={close} footer={<>{!ctx.readOnly&&<button type="button" disabled={locked||!preview||loading} onClick={apply}>Pritaikyti blanke</button>}<button type="button" onClick={close}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  <div className="ex-mif-body">
   <label className="ex-mif-distribute"><input type="checkbox" aria-label="MĮF · išdalinti prekėms" checked={draft.distribute} disabled={locked||!!path} onChange={e=>toggle(e.target.checked)}/> išdalinti prekėms</label>
   <fieldset className="ex-mif-criteria"><legend>Dalinimo kriterijai</legend><div>
    <label>{path?'Bruto (L35), kg:':'Bruto, kg:'}{input('gross','MĮF · bruto masė',!!path&&draft.distribute)}</label>
    <label>{path?'Neto (L38), kg:':'Neto, kg:'}{input('net','MĮF · neto masė')}<span>kg</span></label>
    <label>Faktūrinė vertė:{input('invoice','MĮF · faktūrinė vertė',!!path&&draft.distribute)}</label><input className="ex-mif-currency" aria-label="MĮF – faktūrinė valiuta" maxLength={3} value={draft.currency} readOnly={locked||!!path} onChange={e=>updateCurrency(e.target.value)}/><output>{summary?.invoice_eur||'—'} EUR</output>
    {!path&&<button type="button" aria-label="MĮF · sumuoti iš prekių" title="Sumuoti bruto, neto ir faktūrines vertes iš prekių" disabled={locked} onClick={sums}>Σ</button>}
   </div></fieldset>
   <div className="ex-mif-rates"><label>Kurso data: <input type="text" placeholder="YYYY-MM-DD" maxLength={10} aria-label="MĮF – kurso data" value={draft.valuation_date} readOnly={locked||!!path} onChange={e=>change('valuation_date',e.target.value)}/></label><span>1 EUR = {draft.rate||'…'} {draft.currency||'…'}</span><button type="button" disabled={locked||loading||!draft.valuation_date||!!path&&draft.distribute} onClick={()=>loadRates(false)}>{loading?'Gaunami kursai…':'Pritaikyti 92LT kursus'}</button><span>Kursai pagal pasirinktą vertinimo datą</span></div>
   {!path&&<div className="ex-mif-blank-date"><span>{blankDate?`${blankDate.label}: ${blankDate.date}`:blankDateProblem}</span><button type="button" disabled={locked||loading||!blankDate||context.pendingBlankDate} onClick={()=>loadRates(true)}>Naudoti blanko datą</button>{context.pendingBlankDate&&<span role="alert">Užbaikite 50 arba 54 laukelio datos įvedimą arba jį atšaukite.</span>}</div>}
   {!path&&<p className="ex-mif-rate-preview" role="status">Blanke: {originalDraft.valuation_date||'data nepasirinkta'}, 1 EUR = {originalDraft.rate||'—'} {originalDraft.currency||'—'} → Peržiūroje: {draft.valuation_date||'data nepasirinkta'}, 1 EUR = {draft.rate||'—'} {draft.currency||'—'}. Kursas ir 46 laukelio sumos pasikeis paspaudus „Pritaikyti blanke“.</p>}
   <div className="ex-mif-date-origin" aria-label="MĮF · kurso datos pasirinkimas"><span>{dateSelection.origin}</span>{dateSelection.notice&&<p role="status">{dateSelection.message}</p>}</div>
   <fieldset className="ex-mif-expenses"><legend>Papildomos išlaidos</legend><p>Nežinoma suma nėra nulis. Įrašykite 01EK ir 02EK sumas, pagrindą ir patvirtinkite. 01EK apima pridėtinas išlaidas iki Lietuvos sienos; jau įtrauktų išlaidų nedubliuokite.</p><div className="ex-mif-grid"><table><colgroup><col style={{width:114}}/><col/><col style={{width:88}}/><col style={{width:58}}/><col style={{width:88}}/><col style={{width:88}}/><col style={{width:250}}/></colgroup><thead><tr><th>Kodas</th><th/><th title="Suma užsienio valiuta">Suma užs...</th><th>Vali...</th><th>Kursas</th><th>Suma</th><th>Pagrindas ir patvirtinimas</th></tr></thead><tbody>{shownRows.map((row,i)=>{
    const def=MIF_CODES.find(c=>c.code===row.code);
    return <tr key={row.code} className={selected===row.code?'selected':''} onFocus={()=>setSelected(row.code)} onClick={()=>setSelected(row.code)}><td title={def.description}>{row.code}</td><td title={def.description}>{def.name}</td><td><input aria-label={`MĮF · ${row.code} suma`} value={row.amount} inputMode="decimal" maxLength={24} readOnly={rowsReadOnly} onChange={e=>change('rows',draft.rows.map((r,j)=>i===j?editMifRow(r,{amount:e.target.value}):r))}/></td><td><input aria-label={`MĮF – ${row.code} valiuta`} maxLength={3} value={row.currency} readOnly={rowsReadOnly} onChange={e=>change('rows',draft.rows.map((r,j)=>i===j?editMifRow(r,{currency:e.target.value.toUpperCase(),rate:e.target.value.toUpperCase()==='EUR'?'1':'',quote:undefined}):r))}/></td><td className="number" title={row.quote?.source==='92LT'?`92LT ${row.quote.valid_from} – ${row.quote.valid_to}`:''}>{row.rate||'…'}</td><td className="number">{(()=>{try{return mifRowEuro(row)}catch{return '—'}})()}</td><td><input aria-label={`MĮF · ${row.code} pagrindas`} placeholder="Dokumentas / laiškas / pagrįstas įvertinimas" value={row.review_basis||''} maxLength={500} readOnly={rowsReadOnly} onChange={e=>change('rows',draft.rows.map((r,j)=>i===j?editMifRow(r,{review_basis:e.target.value}):r))}/><label><input type="checkbox" aria-label={`MĮF · ${row.code} patvirtinta`} checked={mifRowReviewed(row)} disabled={rowsReadOnly} onChange={e=>{try{change('rows',draft.rows.map((r,j)=>i===j?reviewMifRow(r,e.target.checked):r))}catch(err){setError(err.message)}}}/> {mifRowReviewed(row)?row.review_state==='confirmed_zero'?'Patvirtinta 0':'Suma patvirtinta':'TODO — nepatvirtinta'}</label></td></tr>;
   })}</tbody></table></div></fieldset>
   <div className="ex-mif-summary">{path&&<label>Statistinė vertė:<output>{summary?.statistical||'—'}</output></label>}<label>Išlaidų suma:<output>{summary?.expenses||'—'}</output></label>{!path&&<label>Statistinė vertė, EUR:<output>{summary?.statistical||'—'}</output></label>}</div>
   {(error||problem)&&<p role="alert" className="ex-mif-error">{error||problem}</p>}
   {preview?.warnings.map((w,i)=><p key={i} role="status" className="ex-mif-error">{w}</p>)}
   {preview&&<details className="ex-mif-preview"><summary>{path?'Pasirinktos prekės rezultatas':'Paskirstymas prekėms'} · {preview.results.filter(r=>!path||r.changed).length}</summary><p>{path?'Pritaikius pasikeis tik pasirinktos prekės 46 laukelis. Kitų prekių duomenys išliks.':'Pritaikius bus perskaičiuoti visų prekių 46 laukeliai.'} Tiesiogiai importuotos 46 vertės bus pakeistos tik šiuo aiškiu veiksmu; ankstesnis importo šaltinis ir išsaugotos versijos išliks. {path?'Taikoma tik šios prekės išlaidų dalis; kitų prekių sumos nekeičiamos.':draft.distribute?'Bendros išlaidos pakeis atskirai prekėms įvestas MĮF sumas.':'Išlaidos imamos iš kiekvienos prekės MĮF.'}</p><table><thead><tr><th>Prekė</th><th>01EK</th><th>02EK</th><th>Veiksmas</th><th>Buvo 46, EUR</th><th>Nauja 46, EUR</th></tr></thead><tbody>{preview.results.filter(r=>!path||r.changed).map(r=><tr key={r.number}><td>{r.number}</td>{r.rows.map(v=><td key={v.code}>{mifRowEuro(v)} EUR</td>)}<td>{r.changed===false?'Nekeičiama':'Perskaičiuoti'}</td><td>{paperField(ctx.spec,initial,`Declaration/GoodsShipment[1]/GoodsItem[${r.index+1}]/statisticalValue[1]`).value||'—'}</td><td>{r.statistical}</td></tr>)}</tbody></table></details>}
  </div>
 </FieldDialog>{confirmation}</>;
}
