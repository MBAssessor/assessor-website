import React, {useState} from 'react';
import {useAuth} from '../../auth';
import {useWorkWindowGuard} from '../../WorkWindowContext';
import GoodsPackagePicker from '../../GoodsPackagePicker';
import {packingBinding,packingUnitBinding,packingConversionBinding} from '../../packingAssignment.js';

const forms=new Map<string,any>();
const field={background:'#fff',color:'#202a30',border:'1px solid #9aa8b1',padding:6};
const empty=()=>({targetLineId:'',reason:'',typeCode:'',reviewed:false,binding:'',unitReviewed:false,unitReason:'',unitBinding:'',conversionReviewed:false,conversionBinding:''});
function SingleReview({analysis,value,links,onAssign,blocked,draftId}:any){
 const {me}=useAuth();
 const scope=`${me?.client_id}:${me?.id}:${draftId}:${analysis.logical_document_id}`;
 const [stored,setStored]=useState(()=>({scope,form:forms.get(scope)||empty()}));
 const [notice,setNotice]=useState('');
 const form=stored.scope===scope?stored.form:forms.get(scope)||empty();
 const needsUnitReview=analysis.totals.mass_unit!=='kg';
 const selected=value.saved_goods.lines.find((line:any)=>line.line_id===form.targetLineId);
 const currentLinks=links?.source_current&&links.source_fingerprint===value.source_fingerprint&&links.registry_revision===value.registry_revision?links:null;
 const link=currentLinks?.links.find((row:any)=>row.state==='current'&&row.packing_logical_id===analysis.logical_document_id&&row.invoice_logical_id===selected?.logical_document_id);
 const proposal={...value,analysis,targetLineId:form.targetLineId,typeCode:form.typeCode,reason:form.reason,
   link_revision:currentLinks?.revision,link_receipt_sha256:link?.receipt_sha256,unitReason:form.unitReason,
   packingNumber:currentLinks?.packing_documents.find((doc:any)=>doc.logical_id===analysis.logical_document_id)?.document_number,
   previousPackages:selected?.packages};
 const binding=packingBinding(proposal)+':'+analysis.review_fingerprint;
 const unitBinding=packingUnitBinding(proposal);
 const unitReviewed=Boolean(form.unitReviewed&&form.unitBinding===unitBinding);
 const conversionBinding=packingConversionBinding(proposal);
 const conversionReviewed=form.conversionReviewed&&form.conversionBinding===conversionBinding;
 const aggregate=selected?.packages?.length===1&&selected.packages[0].count>1?selected.packages[0]:null;
 const reviewed=form.reviewed&&form.binding===binding;
 const edit=(update:any)=>{const next={...form,...update};forms.set(scope,next);setStored({scope,form:next});setNotice('');};
 useWorkWindowGuard({dirty:!!(form.targetLineId||form.reason||form.typeCode||form.reviewed||form.unitReason||form.unitReviewed),pending:false,busy:false,label:'Pakavimo palečių priskyrimas'});
 const source=(e:any)=>e?<span><a href={`/api/admin/draft_documents/${e.document_id}/download#page=${e.page}`} target="_blank" rel="noopener noreferrer">Originalas · {e.page} psl.</a> <q>{e.raw_value}</q></span>:null;
 const knownIssues:Record<string,string>={packing_summary_low_confidence:'OCR nepakankamai patikimai perskaitė suvestinę — sutikrinkite originalą.',packing_mass_unit_requires_review:'Masės vienetą kg reikia patvirtinti originale.'};
 function assign(){
  const ok=onAssign({...proposal,reviewed,reviewedBinding:binding,unitReviewed:(needsUnitReview||!!aggregate)&&unitReviewed,unitReviewBinding:unitBinding,
    conversionReviewed,conversionReviewBinding:conversionBinding});
  if(ok){forms.set(scope,empty());setStored({scope,form:empty()});setNotice('Pasiūlymas perkeltas į neišsaugotą prekių eilutę. Peržiūrėkite ir išsaugokite per esamą prekių registrą.');}
 }
 return <section style={{background:'#fff',color:'#202a30',border:'1px solid #9aa8b1',padding:12,marginTop:12}} aria-label="Pakavimo paletės ir svoriai">
  <h4>Pakavimo lapas · {analysis.page_start}–{analysis.page_end} psl.</h4>
  <p>Fizinės paletės skaičiuojamos vieną kartą. Padalytas neto svoris rodomas komponentais; bruto dėl to nekartojamas. Ryšys su INV preke automatiškai nenustatomas.</p>
  {analysis.issues.map((issue:any,index:number)=><p role="status" key={index} style={{background:'#fff2cc',padding:6}}>{knownIssues[issue.code]||`TODO — ${issue.code}`}</p>)}
  <div style={{overflowX:'auto'}}><table style={{borderCollapse:'collapse',width:'100%'}}><thead><tr>{['Paletė','Partijos','Neto komponentai','Neto','Bruto','Šaltinis'].map(label=><th key={label} style={{...field,textAlign:'left'}}>{label}</th>)}</tr></thead><tbody>
   {analysis.rows.map((row:any)=><tr key={row.row_id}><th style={field}>{row.package_id}</th><td style={field}>{row.lots.map((lot:any)=>lot.value).join(' / ')||'TODO'}</td><td style={field}>{row.net_components.map((component:any)=>component.value).join(' + ')||'TODO'}</td><td style={field}>{row.net_weight??'TODO'}</td><td style={field}>{row.gross_weight??'TODO'}</td><td style={field}>{row.net_components.map((component:any,i:number)=><div key={i}>{source(component.evidence)}</div>)}</td></tr>)}
  </tbody><tfoot><tr><th style={field}>Iš viso: {analysis.rows.length} palečių</th><td style={field}>Partijos neapjungiamos į vieną datą</td><td style={field}>Apskaičiuota / spausdinta</td><td style={field}>{analysis.totals.net_weight.calculated??'TODO'} / {analysis.totals.net_weight.printed?.value??'TODO'}</td><td style={field}>{analysis.totals.gross_weight.calculated??'TODO'} / {analysis.totals.gross_weight.printed?.value??'TODO'}</td><td style={field}>{source(analysis.totals.net_weight.printed?.unit_evidence)}</td></tr></tfoot></table></div>
  <p>Masės vienetas: {analysis.totals.mass_unit==='kg'?'kg':'TODO — patvirtinkite spausdintą kg vienetą originale'}. Suvestinės sutapimas nėra INV prekės ryšio įrodymas.</p>
  {['net_weight','gross_weight'].some(key=>analysis.totals[key]?.printed?.unit_corroboration||analysis.totals[key]?.printed?.ocr_corroboration)?<p role="status">Suvestinės skaičiai ir kg papildomai sutikrinti dviem tikro originalo fragmento OCR režimais. Pirminis tekstas ir jo patikimumas nepakeisti; papildomos patikros įrodymai susieti su tuo pačiu puslapiu. Priskyrimą INV prekei patvirtinkite atskirai.</p>:null}
  {analysis.printed_total_observation?<p>Nepriklausomai spausdinta skaitinė suvestinė: {analysis.printed_total_observation.package_count.value} palečių; neto {analysis.printed_total_observation.fields.net_weight.value}; bruto {analysis.printed_total_observation.fields.gross_weight.value}. {source(analysis.printed_total_observation.fields.net_weight.evidence)} Vienetas čia dar nepatvirtintas.</p>:null}
  <label>Pasirinkta išsaugota INV prekė <select aria-label="Pakavimo INV prekė" style={field} value={form.targetLineId} disabled={blocked} onChange={event=>edit({targetLineId:event.target.value,reviewed:false})}><option value="">Pasirinkite patys</option>{value.saved_goods.lines.map((row:any)=><option key={row.line_id} value={row.line_id}>{row.description} · {row.line_amount} {row.currency}</option>)}</select></label>
  <label style={{display:'block',marginTop:8}}>Patvirtintas pakuotės tipo kodas <GoodsPackagePicker label="Pakavimo pakuotės tipo kodas" value={form.typeCode} disabled={blocked} onChange={typeCode=>edit({typeCode,reviewed:false})}/></label>
  <label style={{display:'block',marginTop:8}}>Priskyrimo paaiškinimas <textarea aria-label="Palečių priskyrimo paaiškinimas" style={{...field,display:'block',width:'100%',boxSizing:'border-box'}} rows={2} maxLength={700} value={form.reason} disabled={blocked} onChange={event=>edit({reason:event.target.value,reviewed:false})}/></label>
  {needsUnitReview||aggregate?<><label style={{display:'block',marginTop:8}}>Masės vieneto patvirtinimo paaiškinimas <input aria-label="Masės vieneto patvirtinimo paaiškinimas" style={{...field,width:'100%',boxSizing:'border-box'}} value={form.unitReason||''} maxLength={700} disabled={blocked} onChange={event=>edit({unitReason:event.target.value,unitReviewed:false})}/></label>
  <label style={{display:'block',margin:'10px 0'}}><input type="checkbox" disabled={blocked||!link||!analysis.printed_total_observation||(form.unitReason||'').trim().length<3} checked={unitReviewed} onChange={event=>edit({unitReviewed:event.target.checked,unitBinding})}/> Originale patvirtinu masės vienetą kg. Tai mano sprendimas pagal originalą; OCR tekstas nekeičiamas.</label>
  {!link?<p role="status">Pirmiausia pasirinkite INV prekę ir išsaugokite aktualų pakavimo lapo ryšį su šia INV.</p>:null}</>:null}
  {aggregate?<label style={{display:'block',margin:'10px 0'}}><input type="checkbox" disabled={blocked||!unitReviewed||!link} checked={conversionReviewed} onChange={event=>edit({conversionReviewed:event.target.checked,conversionBinding})}/> Atskirai patikrinau esamą agregatą: {aggregate.count} {aggregate.type_code}, „{aggregate.marks}“. Detalizuoju jį šiomis unikaliomis paletėmis, nekeisdamas bendro kiekio, tipo ir svorių. Ankstesnis agregatas išlieka išsaugojimo istorijoje ir prie šių palečių nebesumuojamas.</label>:null}
  <label style={{display:'block',margin:'10px 0'}}><input type="checkbox" disabled={blocked} checked={reviewed} onChange={event=>edit({reviewed:event.target.checked,binding})}/> Originale patikrinau visas šias paletes, svorius, kg ir pakuotės kodą; jos priklauso būtent pasirinktai INV prekei.</label>
  <button type="button" style={{...field,background:'#eef2f4'}} disabled={blocked||!reviewed||((needsUnitReview||aggregate)&&(!unitReviewed||!link))||(aggregate&&!conversionReviewed)||!form.targetLineId||form.reason.trim().length<3||!form.typeCode} onClick={assign}>Parengti priskyrimą prekių eilutėje</button>
  <p>Tai dar nėra išsaugojimas ar „Apply“. Esami skirtingi duomenys ir neišsaugotos pasirinktos eilutės pataisos neperrašomi. Kelioms prekėms bendros ar dalijamos paletės lieka TODO.</p>
  {notice?<p role="status">{notice}</p>:null}
 </section>;
}
export default function PackingReview({value,links,onAssign,blocked,draftId}:any){
 return <>{(value?.packing_reviews||[]).map((analysis:any)=><SingleReview key={analysis.logical_document_id} {...{analysis,value,links,onAssign,blocked,draftId}}/>)}</>;
}
