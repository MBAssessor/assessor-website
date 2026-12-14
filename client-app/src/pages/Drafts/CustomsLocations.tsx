import React, {useEffect,useRef,useState} from 'react';
import {api} from '../../api';
import {useWorkWindowGuard} from '../../WorkWindowContext';
import GoodsLocationRegister from './GoodsLocationRegister';
import PreparationCodePicker from '../../PreparationCodePicker';
import {preparationCodeBindings} from '../../preparationCodeChoices';
import {goodsLocationCandidate} from '../../documentGoodsLocations.js';
import {locationTargets,locationLeafLabels,locationLeafLimits,locationsQuery,locationsState,locationsEditors,locationsApplyRequest,
  locationDefaultsRequest,locationsPending,locationsRemember,locationsRestore,locationsClear,locationsFailure,locationsReceipt} from '../../documentCustomsLocations.js';

const input={background:'#fff',color:'#202a30',border:'1px solid #64748b',padding:7,borderRadius:3,maxWidth:'100%',boxSizing:'border-box' as const};
const button={...input,background:'#075985',color:'#fff',fontWeight:700,cursor:'pointer'};
const clone=value=>JSON.parse(JSON.stringify(value));
const freshContext=()=>({reply_id:null,carrier:'',transport_mode:'',direction:'EX'});
function sourceText(source:any){
  if(source?.kind==='goods_location_register')return `Vietų registras · ${source.code} · ${source.name} · ${source.address||''}`;
  if(source?.kind==='document')return `Dokumentas #${source.document_id} · ${source.page} psl.${source.field?` · ${source.field}`:''} · ${source.raw_value||''}`;
  if(source?.kind==='inbound_email'||source?.kind==='reply_email')return `Laiškas #${source.inbound_message_id} · ${source.raw_value||''}`;
  if(source?.kind==='contract_default')return `Sutartinis nustatymas · ${source.rule_id||''} · tai nėra faktinio atvykimo patvirtinimas`;
  return 'Darbuotojo pagrįstas įrašas';
}
function valueText(value:any){return value&&typeof value==='object'?Object.entries(value).filter(([,v])=>!!v).map(([k,v])=>`${locationLeafLabels[k]||k}: ${v}`).join(' · '):String(value||'TODO');}
function ValueFields({target,value,onChange,disabled,prefix}:{target:string;value:any;onChange:(value:any)=>void;disabled:boolean;prefix:string}){
  if(target!=='goods_location')return <label>{prefix} — kodas <PreparationCodePicker bindingKey={target} label={`${prefix} — kodas`} value={value||''} disabled={disabled} onChange={onChange} /></label>;
  return <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(250px,1fr))',gap:9}}>
    {Object.entries(locationLeafLabels).map(([key,label])=><label key={key}>{String(label)}{preparationCodeBindings[key]?<PreparationCodePicker bindingKey={key} label={`${prefix} — ${label}`} value={value?.[key]||''} disabled={disabled} onChange={v=>onChange({...value,[key]:v})} />:<input style={{...input,display:'block',width:'100%'}} aria-label={`${prefix} — ${label}`} value={value?.[key]||''} disabled={disabled} maxLength={locationLeafLimits[key]} onChange={e=>onChange({...value,[key]:e.target.value})} />}</label>)}
  </div>;
}

export default function CustomsLocations({draftId,contextVersion=''}:{draftId:number;contextVersion?:string}){
  const identity=useRef(draftId),version=useRef(contextVersion),sequence=useRef(0),pending=useRef<any>(null);
  const[state,setState]=useState<any>(null),[context,setContext]=useState<any>(freshContext),[editors,setEditors]=useState<any[]>([]);
  const[rules,setRules]=useState<any[]>([]),[ruleReason,setRuleReason]=useState(''),[ruleReviewed,setRuleReviewed]=useState(false);
  const[reviewed,setReviewed]=useState(false),[dirty,setDirty]=useState(false),[rulesDirty,setRulesDirty]=useState(false);
  const[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[pendingState,setPendingState]=useState<any>(null);
  const[loadedVersion,setLoadedVersion]=useState<string|null>(null);
  const[registryOpen,setRegistryOpen]=useState(false);
  const[rulesConflict,setRulesConflict]=useState(false);
  const wrongDraft=identity.current!==draftId,stale=loadedVersion!==contextVersion;
  if(version.current!==contextVersion){version.current=contextVersion;sequence.current++;}
  const base=`/api/admin/order_drafts/${identity.current}/document_register/locations`;
  useEffect(()=>{setReviewed(false);setRuleReviewed(false);setBusy(false);if(pending.current){pending.current=locationsFailure(pending.current,undefined);setPendingState(pending.current);}},[contextVersion]);
  useEffect(()=>{const warn=e=>{if(dirty||rulesDirty||pending.current){e.preventDefault();e.returnValue='';}};window.addEventListener('beforeunload',warn);return()=>{sequence.current++;window.removeEventListener('beforeunload',warn);};},[dirty,rulesDirty]);
  useWorkWindowGuard({dirty:dirty||rulesDirty,pending:!!pending.current,busy:busy&&!!pending.current,label:'Prekių vietos ir muitinės įstaigos'});
  function changed(){setDirty(true);setReviewed(false);setError('');setNotice('');}
  function change(index,name,value){setEditors(rows=>rows.map((row,i)=>i===index?{...row,[name]:value}:row));changed();}
  function changeContext(name,value){setContext(c=>({...c,[name]:value}));setReviewed(false);setError('');}
  function ruleChange(index,name,value){setRules(rows=>rows.map((row,i)=>i===index?{...row,[name]:value}:row));setRulesDirty(true);setRuleReviewed(false);setError('');}
  async function load(){
    if(wrongDraft||busy||pending.current)return;
    if((dirty||rulesDirty)&&!window.confirm('Pakeisti neišsaugotus vietų pasirinkimus ir sutartinius nustatymus serverio duomenimis?'))return;
    let query;try{query=locationsQuery(context);}catch(cause:any){setError(cause.message);return;}
    const token=++sequence.current;setBusy(true);setError('');setNotice('');
    try{const fresh=locationsState(await api(base+query),identity.current);if(token!==sequence.current)return;
      setState(fresh);setLoadedVersion(version.current);setContext(fresh.context);setEditors(locationsEditors(fresh));setRules(clone(fresh.defaults));setDirty(false);setRulesDirty(false);setRulesConflict(false);setReviewed(false);setRuleReviewed(false);setRuleReason('');
      const old=locationsRestore(fresh);pending.current=old;setPendingState(old);
    }catch(cause:any){if(token===sequence.current)setError(cause?.status===401||cause?.status===403?'Prisijungimas ar teisės nepatvirtinti. Jūsų įvestis palikta.':'Vietų peržiūros gauti nepavyko. Jūsų įvestis palikta.');}
    finally{if(token===sequence.current)setBusy(false);}
  }
  async function write(operation){
    if(wrongDraft||busy||pending.current||stale||(operation==='locations_defaults'&&rulesConflict))return;
    try{const requestId=crypto.randomUUID(),payload=operation==='locations_apply'
      ?locationsApplyRequest({state,draftId:identity.current,context,editors,reviewed,requestId})
      :locationDefaultsRequest({state,rules,reason:ruleReason,reviewed:ruleReviewed,requestId});
      pending.current=locationsPending(state,operation,payload);setPendingState(pending.current);
    }catch(cause:any){setError(cause.message);return;}
    await sendPending();
  }
  async function refreshRegistry(entry?:any){
    const expectedVersion=version.current,token=++sequence.current;
    const fresh=locationsState(await api(base+locationsQuery(context)),identity.current);
    if(token!==sequence.current||expectedVersion!==version.current||wrongDraft)throw new Error('Siuntos kontekstas pasikeitė. Įvestis palikta.');
    const candidate=entry?goodsLocationCandidate(fresh,entry):null;
    if(rulesDirty&&fresh.settings_revision!==state.settings_revision){setRulesConflict(true);setRuleReviewed(false);}
    setState(fresh);setLoadedVersion(version.current);setReviewed(false);
    if(candidate){setEditors(rows=>rows.map(row=>row.target==='goods_location'?{...row,enabled:true,source:candidate.candidate_id,basisCandidateId:null,value:clone(candidate.value),reason:`Pasirinkta registro vieta ${entry.code} — ${entry.name}; šios siuntos vietą patikrino darbuotojas.`,replace:false}:row));changed();}
  }
  async function sendPending(){
    if(wrongDraft||busy||!pending.current)return;
    let exact=pending.current;if(exact.attempted)exact=locationsFailure(exact,undefined,true);
    exact=locationsRemember(Object.freeze({...exact,attempted:true}));pending.current=exact;setPendingState(exact);
    const token=++sequence.current;setBusy(true);setError('');let acknowledged=false;
    try{
      const response=await api(`${base}/${exact.operation==='locations_apply'?'apply':'defaults'}`,{method:'POST',headers:{'X-Document-Register-Action':exact.operation},body:exact.body});
      if(!locationsReceipt(exact,response))throw new Error('Veiksmo kvitas neatitinka užklausos.');acknowledged=true;
      const fresh=locationsState(await api(base+locationsQuery(context)),identity.current);
      if(token!==sequence.current)return;
      setState(fresh);setLoadedVersion(version.current);
      if(exact.operation==='locations_apply'){setEditors(locationsEditors(fresh));setDirty(false);setReviewed(false);}
      else{setRules(clone(fresh.defaults));setRulesDirty(false);setRuleReviewed(false);setRuleReason('');}
      locationsClear(exact);pending.current=null;setPendingState(null);setNotice(exact.operation==='locations_apply'?'Pasirinktos vietos ir įstaigos išsaugotos parengimui. Deklaracijos ruošinį reikia parengti iš naujo.':'Sutartiniai nustatymai išsaugoti. Jūsų nebaigti vietų pasirinkimai palikti; naujus pasiūlymus patikrinkite prieš taikydami.');
    }catch(cause:any){if(pending.current?.requestId===exact.requestId){pending.current=locationsFailure(pending.current,cause,acknowledged);setPendingState(pending.current);}
      if(token===sequence.current)setError(cause?.status===409?'Duomenų, šaltinio ar pasirinkimo konfliktas. Ankstesnės reikšmės ir jūsų įvestis išsaugotos.':cause?.status===422?'Patikrinkite laukų kodus, galiojimą, šaltinius ir paaiškinimus.':'Veiksmo baigtis nepatvirtinta. Saugiam pakartojimui išlaikyta ta pati užklausa.');
    }finally{if(token===sequence.current)setBusy(false);}
  }
  const locked=wrongDraft||busy||!!pendingState||stale||registryOpen;
  return <section aria-label="Prekių vietos ir muitinės įstaigos" style={{border:'2px solid #64748b',background:'#f2f5f7',color:'#202a30',padding:14,marginTop:16,minWidth:0,boxSizing:'border-box'}}>
    <h4>Prekių vietos ir muitinės įstaigos</h4>
    <p>Prekių buvimo vieta, pateikimo, eksporto ir išvežimo įstaigos pasirenkamos atskirai. Sutartinis pasiūlymas nepatvirtina faktinio prekių atvykimo.</p>
    <fieldset disabled={busy||wrongDraft||!!pendingState||registryOpen} style={{border:'1px solid #94a3b8',padding:10,minWidth:0,boxSizing:'border-box'}}><legend>Šios siuntos šaltiniai ir sutartinės sąlygos</legend>
      <div style={{display:'flex',gap:12,flexWrap:'wrap'}}>
        <label>Vežėjas <input style={input} aria-label="Vietų atrankos vežėjas" value={context.carrier} maxLength={100} onChange={e=>changeContext('carrier',e.target.value)} /></label>
        <label>Transporto rūšis <input style={input} aria-label="Vietų atrankos transporto rūšis" list={`location-modes-${draftId}`} value={context.transport_mode} maxLength={32} onChange={e=>changeContext('transport_mode',e.target.value)} /><datalist id={`location-modes-${draftId}`}><option value="road">Kelių</option><option value="air">Oro</option><option value="rail">Geležinkelio</option><option value="sea">Jūrų</option></datalist></label>
        <label style={{flex:'1 1 360px',minWidth:0,maxWidth:'100%'}}>Vėlesnis kliento ar vežėjo laiškas <select style={{...input,width:'100%',minWidth:0}} aria-label="Vietų atrankos laiškas" value={context.reply_id??''} onChange={e=>changeContext('reply_id',e.target.value?Number(e.target.value):null)}><option value="">Tik pradinis užsakymas ir dokumentai</option>{(state?.reply_candidates||[]).map(reply=><option key={reply.id} value={reply.id}>#{reply.id} · {reply.subject||'(be temos)'} · {reply.from_email}</option>)}</select></label>
      </div>
      <p>Vėlesnį laišką pasirinkite tik patikrinę jo priklausymą šiai siuntai. Kryptis: eksportas.</p>
      <button type="button" style={button} onClick={load}>Patikrinti vietas ir įstaigas</button>
    </fieldset>
    {error?<p role="alert" style={{background:'#fee2e2',color:'#991b1b',padding:10}}>{error}</p>:null}
    {notice?<p role="status" style={{background:'#e7f2eb',padding:10}}>{notice}</p>:null}
    {pendingState?<div role="alert"><p>Ankstesnio vietų veiksmo baigtis dar nesuderinta. Nekurkite naujos užklausos ir neuždarykite lango.</p><button type="button" style={button} disabled={busy||wrongDraft} onClick={sendPending}>Pakartoti tą patį vietų veiksmą</button></div>:null}
    {stale&&state?<p role="alert">Dokumentų kontekstas pasikeitė. Jūsų įvestis išliko; prieš naują veiksmą atnaujinkite peržiūrą.</p>:null}
    {state?<>
      <p>Vietų versija {state.revision} · sutartinių nustatymų versija {state.settings_revision}. Ši peržiūra nepatvirtina muitinės parengties.</p>
      {!state.source_current?<p role="alert" style={{background:'#fef3c7',padding:10}}>Išsaugotų vietų šaltiniai arba sutartiniai nustatymai pasikeitė. Ankstesnės reikšmės paliktos; prieš taikydami iš naujo pasirinkite ir pagrįskite visus anksčiau išsaugotus vietų laukus.</p>:null}
      <fieldset disabled={locked} style={{border:0,padding:0}}>
        {editors.map((row,index)=>{
          const candidates=state.candidates.filter(c=>c.target===row.target),selected=state.selected[row.target];
          return <details key={row.target} open style={{background:'#fff',border:'1px solid #94a3b8',padding:10,marginTop:10}}>
            <summary style={{fontWeight:700}}>{locationTargets[row.target]}</summary>
            {row.target==='goods_location'?<p><button type="button" style={button} disabled={locked} onClick={()=>setRegistryOpen(true)}>Prekių buvimo vietų registras</button></p>:null}
            <p>Išsaugota: {selected?valueText(selected.value):'TODO — dar nepasirinkta'}{selected?.reason?` · ${selected.reason}`:''}</p>
            <label><input type="checkbox" aria-label={`Taikyti: ${locationTargets[row.target]}`} checked={row.enabled} onChange={e=>change(index,'enabled',e.target.checked)} /> Pasirinkti šį lauką parengimui</label>
            <div style={{margin:'9px 0'}}><label>Šaltinis <select style={input} aria-label={`${locationTargets[row.target]} — šaltinis`} value={row.source} disabled={!row.enabled} onChange={e=>{const c=candidates.find(c=>c.candidate_id===e.target.value);setEditors(rows=>rows.map((r,i)=>i===index?{...r,source:e.target.value,value:c?clone(c.value):r.value,basisCandidateId:c?null:(r.source!=='manual'?r.source:r.basisCandidateId)}:r));changed();}}><option value="manual">Darbuotojo patikrintas įrašas</option>{candidates.map(c=><option key={c.candidate_id} value={c.candidate_id}>{sourceText(c.source)}{c.conflicts_with_selected?' · SKIRIASI nuo išsaugoto':''}</option>)}</select></label></div>
            {row.source!=='manual'?(()=>{const candidate=candidates.find(c=>c.candidate_id===row.source),source=candidate?.source;return <div>
              <p>Šaltinio pasiūlymas: {valueText(candidate?.value)}. {sourceText(source)}</p>
              {source?.kind==='document'&&Number.isSafeInteger(source.document_id)&&source.document_id>0&&Number.isSafeInteger(source.page)&&source.page>0?<p><a href={`/api/admin/draft_documents/${source.document_id}/download#page=${source.page}`} target="_blank" rel="noopener noreferrer">Atverti šaltinio originalą · {source.page} psl.{source.field?` · ${source.field}`:''}</a></p>:null}
              {source?.quote?<blockquote style={{margin:'8px 0',padding:8,background:'#f1f5f9',color:'#202a30',whiteSpace:'pre-wrap'}}>{source.quote}</blockquote>:null}
              {candidate?.review_note?<p>{candidate.review_note}</p>:null}
            </div>;})():null}
            {row.source!=='manual'&&row.target==='goods_location'?<button type="button" style={button} disabled={!row.enabled} onClick={()=>{setEditors(rows=>rows.map((r,i)=>i===index?{...r,source:'manual',basisCandidateId:r.source}:r));changed();}}>Papildyti vietos duomenis rankiniu būdu</button>:null}
            {row.source==='manual'&&row.basisCandidateId?<p>Rankinis papildymas išlaiko ryšį su pasirinktu šaltiniu; trūkstamų vietos kodų sistema nenustato.</p>:null}
            <ValueFields target={row.target} value={row.value} prefix={locationTargets[row.target]} disabled={locked||!row.enabled||row.source!=='manual'} onChange={v=>change(index,'value',v)} />
            {row.target==='goods_location'?<p>Vietos tipo ir identifikavimo būdo reikšmes imkite iš patvirtinto vietos / leidimo ir klasifikatoriaus. Vien muitinės posto kodas nėra gamyklos vietos identifikatorius.</p>:null}
            <label style={{display:'block',marginTop:9}}>Pasirinkimo pagrindimas<textarea style={{...input,display:'block',width:'100%'}} aria-label={`${locationTargets[row.target]} — pagrindimas`} maxLength={1000} disabled={!row.enabled} value={row.reason} onChange={e=>change(index,'reason',e.target.value)} /></label>
            {selected?<label><input type="checkbox" aria-label={`${locationTargets[row.target]} — patvirtinu pakeitimą`} checked={row.replace} disabled={!row.enabled} onChange={e=>change(index,'replace',e.target.checked)} /> Aiškiai patvirtinu jau išsaugotos reikšmės pakeitimą, jei ji skiriasi</label>:null}
          </details>;
        })}
        <p><label><input type="checkbox" aria-label="Patikrinau vietų pasirinkimą" checked={reviewed} onChange={e=>setReviewed(e.target.checked)} /> Patikrinau šaltinius, siuntos ryšį ir pasirinktus laukus; nežinomų kodų nespėju</label></p>
        <button type="button" style={button} disabled={!reviewed||!editors.some(row=>row.enabled)} onClick={()=>write('locations_apply')}>Išsaugoti pasirinktas vietas parengimui</button>
      </fieldset>
      <details style={{marginTop:12}} open={state.questions.length>0}><summary>Klausimų dėl trūkstamų vietų projektai ({state.questions.length})</summary>
        <p>Tik projektai peržiūrai. Klientui ar vežėjui automatiškai niekas nesiunčiama.</p>
        {state.questions.map(q=><div key={q.target} style={{marginTop:8}}>
          {q.channel==='email'?<p><strong>Laiško užsakovui projektas</strong> · Tema: {q.subject}<br />Pirmiausia tikrinamas šios siuntos susirašinėjimas ir veterinariniai dokumentai. Gavėjas ir siuntimas patvirtinami atskirai.</p>:null}
          <label style={{display:'block'}}>{locationTargets[q.target]}<textarea style={{...input,width:'100%',display:'block',minHeight:q.channel==='email'?160:70}} aria-label={`Vietos klausimas: ${locationTargets[q.target]}`} readOnly value={q.text} /></label>
        </div>)}
      </details>
      <details style={{marginTop:12}}><summary>Sutartiniai vietų ir maršrutų nustatymai ({rules.length})</summary>
        <p>Taikomi tik sutampant konkrečiam vežėjui, transporto rūšiai, krypčiai ir galiojimo laikui. UPS, TNT, FedEx, DHL ar gamyklos pavadinimas savaime kodo nenustato.</p>
        {!state.can_manage_defaults?<p>Nustatymus gali keisti administratorius. Galiojantys nustatymai pateikiami tik kaip pasiūlymai.</p>:null}
        {rulesConflict?<p role="alert">Kitas darbuotojas pakeitė sutartinius nustatymus. Jūsų įvestis išsaugota, jos įrašymas sustabdytas. Per „Patikrinti vietas ir įstaigas“ palyginkite ir iš naujo įkelkite aktualius nustatymus prieš keisdami.</p>:null}
        <fieldset disabled={locked||!state.can_manage_defaults||rulesConflict} style={{border:0,padding:0}}>
          {rules.map((rule,index)=><details key={rule.rule_id} style={{background:'#fff',border:'1px solid #94a3b8',padding:10,marginTop:8}} open>
            <summary>{rule.label||`Naujas nustatymas ${index+1}`} · {rule.enabled?'įjungtas':'išjungtas'}</summary>
            <div style={{display:'flex',gap:10,flexWrap:'wrap'}}>{[['label','Pavadinimas'],['carrier','Vežėjas'],['transport_mode','Transporto rūšis'],['contract_reference','Sutarties / patvirtinimo nuoroda']].map(([key,label])=><label key={key}>{label}<input style={input} aria-label={`Nustatymas ${index+1} — ${label}`} value={rule[key]||''} onChange={e=>ruleChange(index,key,e.target.value)} /></label>)}</div>
            <div style={{marginTop:8}}><label>Galioja nuo <input style={input} type="date" aria-label={`Nustatymas ${index+1} — galioja nuo`} value={rule.valid_from||''} onChange={e=>ruleChange(index,'valid_from',e.target.value)} /></label>{' '}<label>iki <input style={input} type="date" aria-label={`Nustatymas ${index+1} — galioja iki`} value={rule.valid_to||''} onChange={e=>ruleChange(index,'valid_to',e.target.value)} /></label></div>
            <p><label><input type="checkbox" aria-label={`Nustatymas ${index+1} — aktyvus`} checked={rule.enabled===true} onChange={e=>ruleChange(index,'enabled',e.target.checked)} /> Patvirtintas galiojantis sutartinis nustatymas</label></p>
            {Object.entries(locationTargets).map(([target,label])=><div key={target} style={{borderTop:'1px solid #c3ccd2',padding:8}}><label><input type="checkbox" aria-label={`Nustatymas ${index+1} — ${label}`} checked={Object.hasOwn(rule.values||{},target)} onChange={e=>{const values={...rule.values};if(e.target.checked)values[target]=target==='goods_location'?{}:'';else delete values[target];ruleChange(index,'values',values);}} /> {String(label)}</label>
              {Object.hasOwn(rule.values||{},target)?<ValueFields target={target} value={rule.values[target]} prefix={`Nustatymas ${index+1} — ${label}`} disabled={locked||!state.can_manage_defaults||rulesConflict} onChange={v=>ruleChange(index,'values',{...rule.values,[target]:v})} />:null}
            </div>)}
          </details>)}
          <button type="button" style={{...button,marginTop:10}} disabled={rules.length>=20} onClick={()=>{setRules(rows=>[...rows,{rule_id:crypto.randomUUID(),label:'',carrier:'',transport_mode:'',direction:'EX',valid_from:'',valid_to:'',enabled:false,contract_reference:'',values:{}}]);setRulesDirty(true);setRuleReviewed(false);}}>Pridėti sutartinį nustatymą</button>
          <label style={{display:'block',marginTop:10}}>Nustatymų keitimo pagrindimas<textarea style={{...input,width:'100%',display:'block'}} aria-label="Nustatymų keitimo pagrindimas" maxLength={1000} value={ruleReason} onChange={e=>{setRuleReason(e.target.value);setRulesDirty(true);setRuleReviewed(false);}} /></label>
          <p><label><input type="checkbox" aria-label="Patikrinau sutartinius nustatymus" checked={ruleReviewed} onChange={e=>setRuleReviewed(e.target.checked)} /> Patikrinau sutartį, galiojimą ir vietų / įstaigų kodus</label></p>
          <button type="button" style={button} disabled={!ruleReviewed||!rulesDirty} onClick={()=>write('locations_defaults')}>Išsaugoti sutartinius nustatymus</button>
        </fieldset>
      </details>
      {state.history.length?<details style={{marginTop:12}}><summary>Vietų pasirinkimo istorija ({state.history.length})</summary>{state.history.map((h,i)=><p key={i}>Versija {h.revision} · darbuotojas {h.actor_id} · {h.recorded_at||''} · kvitas {h.receipt_sha256}</p>)}</details>:null}
    </>:<p>Patikrinkite šios siuntos šaltinius. Nežinomos vietos ir kodai lieka TODO.</p>}
    <GoodsLocationRegister draftId={draftId} open={registryOpen} contextVersion={contextVersion} currentEntryId={state?.selected?.goods_location?.source?.entry_id} onClose={()=>setRegistryOpen(false)} onSaved={()=>refreshRegistry()} onSelect={entry=>refreshRegistry(entry)} />
  </section>;
}
