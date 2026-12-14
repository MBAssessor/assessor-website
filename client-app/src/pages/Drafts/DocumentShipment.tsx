import {CarrierCasePanel} from '../../CarrierPreparation.jsx';
import EoriCaseInformation from '../../EoriCaseInformation.jsx';
import {carrierQuestionRequest,carrierQuestionReceipt} from '../../carrierPreparation.js';
import ShipmentCountrySummary from '../../ShipmentCountrySummary.jsx';
import {shipmentContinuation} from '../../shipmentContinuation.js';
import {useWorkWindow} from '../../WorkWindowContext';
import { useWorkWindowGuard } from '../../WorkWindowContext';
import Ex1CollectionReport from '../../Ex1CollectionReport.jsx';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../../api';
import CustomsForm from '../../CustomsForm';
import ShipmentContext from './ShipmentContext';
import PreparationCodePicker from '../../PreparationCodePicker';
import {preparationCodeBindings} from '../../preparationCodeChoices';
import { newShipmentFields, importShipmentFieldProposals, shipmentApplyRequest, shipmentFieldLabels, shipmentFormSource,
  shipmentPending, shipmentPendingFailure, shipmentProposal, shipmentReceiptMatches, shipmentState } from '../../documentShipment.js';

const input = { padding: 7, background: '#fff', color: '#202a30', border: '1px solid #64748b', borderRadius: 3, maxWidth: '100%' };
const button = { ...input, background: '#075985', color: '#fff', fontWeight: 700, cursor: 'pointer' };
const cell = { padding: 7, border: '1px solid #c3ccd2', verticalAlign: 'top' as const };

export default function DocumentShipment({ draftId, contextVersion = '' }: { draftId: number; contextVersion?: string }) {
  const workspace=useWorkWindow();
  const continuationKey=JSON.stringify([draftId,contextVersion]);
  const [continuationState,setContinuationState]=useState<any>(null);
  const continuation=continuationState?.key===continuationKey?continuationState.value:null;
  useEffect(()=>{
    let alive=true;const abort=new AbortController();
    api(`/api/admin/order_drafts/${draftId}/preparation/saved_forms`,{signal:abort.signal}).then(v=>{
      const value=shipmentContinuation(v);if(alive)setContinuationState({key:continuationKey,value});
    }).catch(e=>{if(alive&&e.name!=='AbortError')setContinuationState({key:continuationKey,value:{kind:'blocked',items:[]}})});
    return()=>{alive=false;abort.abort()};
  },[continuationKey]);
  const identity = useRef(draftId), context = useRef(contextVersion), sequence = useRef(0);
  const pending = useRef<any>(null);
  const [pendingState, setPendingState] = useState<any>(null), [state, setState] = useState<any>(null);
  const [loadedContext, setLoadedContext] = useState<string | null>(null);
  const [fields, setFields] = useState<any[]>(newShipmentFields), [lineIds, setLineIds] = useState<string[]>([]);
  const [reason, setReason] = useState(''), [reviewed, setReviewed] = useState(false), [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState(''), [error, setError] = useState('');
  const [proposal, setProposal] = useState<any>(null), [editing, setEditing] = useState(false), [editorReview, setEditorReview] = useState(false);
  // Workspace guards rerender this parent; keep the form's source identity stable
  // until the actual proposal changes, so its editor and autosave are not reset.
  const formSource = useMemo(() => proposal ? shipmentFormSource(proposal) : null, [proposal]);
  const [saved, setSaved] = useState<any>(null);
  const [updateForm,setUpdateForm]=useState<any>(null);
  const updateBinding=useMemo(()=>updateForm?{
    expected_preparation_revision:updateForm.context.preparation_update_revision,
    expected_working_data_sha256:updateForm.context.expected_working_data_sha256,
    expected_order_target_sha256:updateForm.context.expected_target_sha256,
  }:null,[updateForm]);
  const [carrierQuestion,setCarrierQuestion]=useState<any>(null);
  const wrongDraft = identity.current !== draftId;
  if (context.current !== contextVersion) { context.current = contextVersion; sequence.current++; }
  const stale = loadedContext !== contextVersion;
  const base = `/api/admin/order_drafts/${identity.current}/document_register/shipment`;

  useEffect(() => {
    setReviewed(false); setBusy(false); if (!editing) setProposal(null); setEditorReview(false);
    if (pending.current) { pending.current = shipmentPendingFailure(pending.current, undefined); setPendingState(pending.current); }
  }, [contextVersion]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => { if (dirty || pending.current || editing) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', warn); return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, editing]);
  function install(value) {
    const current = shipmentState(value, identity.current);
    const imported = !current.current ? importShipmentFieldProposals(newShipmentFields(), current) : {fields:newShipmentFields(),lineIds:[],changed:false};
    setState(current); setLoadedContext(context.current); setFields(imported.fields); setLineIds(imported.lineIds);
    setReviewed(false); setReason(''); setDirty(imported.changed); setProposal(null); setEditorReview(false);
  }
  async function load() {
    if (wrongDraft || busy || pending.current || editing) return;
    if (dirty && !window.confirm('Pakeisti neišsaugotą siuntos pasirinkimą aktualia serverio būsena?')) return;
    const token = ++sequence.current; setBusy(true); setError('');
    try { const value = await api(base); if (token === sequence.current) install(value); }
    catch (cause: any) { if (token === sequence.current) setError(cause?.status === 401 || cause?.status === 403 ? 'Neturite teisių arba seansas pasibaigė.' : cause.message || 'Siuntos duomenų patikrinti nepavyko.'); }
    finally { if (token === sequence.current) setBusy(false); }
  }
  useEffect(() => { load(); return () => { sequence.current++; }; }, []);
  function changed() { setDirty(true); setReviewed(false); setProposal(null); setEditorReview(false); setError(''); }
  function changeField(index, name, value) {
    setFields(previous => previous.map((row, i) => i === index ? { ...row,
      ...(name !== 'enabled' ? {automatic_candidate:undefined,source_evidence:undefined,
        reason:row.automatic_candidate && name !== 'reason' ? '' : row.reason} : {}), [name]: value } : row)); changed();
  }
  function importFields() {
    try {
      const imported=importShipmentFieldProposals(fields,state,lineIds);
      setFields(imported.fields);setLineIds(imported.lineIds);
      if(imported.changed)changed();
      setNotice(imported.changed?'Programa užpildė tuščius laukus pagal dokumentus. Peržiūrėkite prieš Apply.':'Esama įvestis išsaugota. Papildomų patikrintų reikšmių nerasta.');
    } catch(cause:any){setError(cause.message)}
  }
  async function apply() {
    if (wrongDraft || busy || stale || editing || pending.current) return;
    try {
      const payload = shipmentApplyRequest({ state, draftId: identity.current, lineIds, fields, reviewed, reason, requestId: crypto.randomUUID() });
      pending.current = shipmentPending(payload); setPendingState(pending.current);
    } catch (cause: any) { setError(cause.message); return; }
    await sendPending();
  }
  async function sendPending() {
    if (wrongDraft || busy || !pending.current) return;
    let exact = pending.current;
    if (exact.attempted) exact = shipmentPendingFailure(exact, undefined, true);
    exact = Object.freeze({ ...exact, attempted: true }); pending.current = exact; setPendingState(exact);
    const token = ++sequence.current; setBusy(true); setError(''); let acknowledged = false;
    try {
      const response = await api(`${base}/apply`, { method: 'POST', body: exact.body,
        headers: { 'X-Document-Register-Action': 'shipment' } });
      if (!shipmentReceiptMatches(exact, response)) throw new Error('Siuntos veiksmo kvitas neatitinka užklausos. Išlaikyta ta pati užklausa.');
      acknowledged = true;
      const fresh = await api(base);
      if (token !== sequence.current) return;
      install(fresh); pending.current = null; setPendingState(null);
      setNotice('Pasirinkti duomenys pritaikyti siuntos darbo suvestinei. Galite parengti deklaracijos ruošinį.');
    } catch (cause: any) {
      if (pending.current?.requestId === exact.requestId) { pending.current = shipmentPendingFailure(pending.current, cause, acknowledged); setPendingState(pending.current); }
      if (token === sequence.current) setError(cause?.status === 409
        ? 'Registro versija arba šaltiniai pasikeitė. Jūsų pasirinkimas paliktas; neaiškios baigties atveju pirmiausia pakartokite tą pačią užklausą.'
        : cause?.status === 422 ? 'Patikrinkite pasirinktas reikšmes, šaltinio puslapius, sumas ir paaiškinimus.'
          : 'Veiksmo baigtis nepatvirtinta. Išlaikyta ta pati užklausa ir identifikatorius saugiam pakartojimui.');
    } finally { if (token === sequence.current) setBusy(false); }
  }
  async function prepareCarrierQuestion(value, token=sequence.current) {
    const report=value?.carrier_preparation,request=carrierQuestionRequest(report);
    if(!request)return;
    setCarrierQuestion({status:'pending'});
    try{
      const response=await api(`/api/admin/order_drafts/${identity.current}/document_register/carrier/prepare`,{method:'POST',headers:{'X-Document-Register-Action':'carrier_prepare'},body:JSON.stringify(request)});
      if(!carrierQuestionReceipt(response,report))throw new Error('Vežėjo klausimo kvitas neatitinka peržiūros.');
      if(token===sequence.current)setCarrierQuestion({status:'saved'});
    }catch(cause){if(token===sequence.current)setCarrierQuestion({status:'unknown'});}
  }
  async function build() {
    if (wrongDraft || busy || stale || !state?.current || pending.current || editing || dirty || !reviewed) return;
    const token = ++sequence.current; setBusy(true); setError(''); setProposal(null); setEditorReview(false); setCarrierQuestion(null);
    try {
      const value = await api(`${base}/proposal`, { method: 'POST', headers: { 'X-Document-Register-Action': 'shipment_proposal' },
        body: JSON.stringify({ expected_revision: state.revision, reviewed: true }) });
      if (token === sequence.current) {const checked=shipmentProposal(value,state);setProposal(checked);await prepareCarrierQuestion(checked,token);}
    } catch (cause: any) { if (token === sequence.current) setError(cause.message || 'Ruošinio parengti nepavyko. Atnaujinkite siuntos šaltinius.'); }
    finally { if (token === sequence.current) setBusy(false); }
  }
  async function openVersionUpdate(recordId){
    if(wrongDraft||busy||stale||pending.current||editing||!currentProposal||!editorReview)return;
    const token=++sequence.current;setBusy(true);setError('');
    try{
      const fresh=await api(`/api/admin/order_drafts/${identity.current}/working_text?record_id=${recordId}`);
      const form=await api(`/api/record-templates/${recordId}/draft`);
      if(token!==sequence.current)return;
      if(fresh.working_draft_id!==identity.current||fresh.record.record_id!==recordId||form.dataset_id!==fresh.record.dataset_id||!form.can_edit||fresh.source.source_fingerprint!==currentProposal.evidence_fingerprint||fresh.unresolved.running.length||fresh.unresolved.review_required.length)throw Error('Deklaracijos arba teksto šaltinis pasikeitė. Atnaujinkite peržiūrą.');
      setUpdateForm({recordId,form,context:fresh});setEditing(true);
    }catch(e:any){setError(e.message||'Susietos deklaracijos peržiūra nepasiekiama. Nauja kopija nekuriama.')}
    finally{if(token===sequence.current)setBusy(false)}
  }
  const locked = wrongDraft || busy || stale || !!pendingState || editing;
  const docs = (state?.registry_documents || []).filter(doc => doc.confirmed);
  const currentProposal = !stale && proposal?.binding.shipment_revision === state?.revision ? proposal : null;
  const appliedFields = state?.applied?.fields || {};
  useWorkWindowGuard({dirty: dirty || editing || !!reason.trim() || reviewed, pending: !!pending.current, busy: busy && !!pending.current, label: 'Siuntos duomenys'});
  return <section aria-label="Siuntos duomenų perkėlimas" style={{ border: '2px solid #64748b', background: '#fff', color: '#202a30', padding: 16, marginTop: 18 }}>
    <h3>Siuntos duomenys ir deklaracijos ruošinys</h3>
    <EoriCaseInformation draftId={draftId}/>
    <CarrierCasePanel draftId={draftId} disabled={busy||wrongDraft||stale} onChanged={()=>setProposal(null)}/>
    <p>Pasirinkite išsaugotas prekes ir originaluose patikrintus bendrus duomenis. Nežinomus laukus palikite tuščius / TODO. Tai parengimas, ne deklaracijos pateikimas.</p>
    <button style={button} disabled={wrongDraft || busy || !!pendingState || editing} onClick={load}>S.1. Atnaujinti siuntos duomenis</button>
    {stale && state ? <p role="alert" style={{ background: '#fef3c7', padding: 10 }}>Dokumentų kontekstas pasikeitė. Jūsų įvestis palikta palyginimui; prieš naują veiksmą atnaujinkite siuntos duomenis.</p> : null}
    {wrongDraft ? <p role="alert">Pasikeitė byla. Atverkite siuntos skydelį iš naujo.</p> : null}
    {notice ? <p role="status">{notice}</p> : null}
    {error ? <p role="alert" style={{ background: '#fee2e2', color: '#991b1b', padding: 10 }}>{error}</p> : null}
    {pendingState ? <div role="alert"><p>Ankstesnis veiksmas dar nesuderintas. Nekurkite kitos užklausos ir neuždarykite lango.</p>
      <button style={button} disabled={busy || wrongDraft} onClick={sendPending}>Pakartoti tą patį siuntos veiksmą</button></div> : null}
    {state ? <>
      <p>Registro versija {state.registry_revision} · prekių versija {state.goods_revision} · siuntos versija {state.revision}.</p>
      {!state.source_current || !state.goods.source_current ? <p role="alert">Pirmiausia reikia aktualaus patvirtinto dokumentų ir išsaugoto prekių registro.</p> : null}
      <fieldset disabled={locked || !state.source_current || !state.goods.source_current}><legend>Prekės, priklausančios šiai deklaruojamai siuntai</legend>
        {!state.goods.lines.length ? <p>Prekių dar nėra. Užpildykite aukščiau esantį prekių darbo registrą.</p> : <div style={{ overflowX: 'auto' }}><table style={{ borderCollapse: 'collapse', width: '100%' }}><thead><tr><th style={cell}>Rinktis</th><th style={cell}>Aprašymas</th><th style={cell}>Kiekis / vnt.</th><th style={cell}>Suma / valiuta</th><th style={cell}>Neto kg</th></tr></thead>
          <tbody>{state.goods.lines.map(line => <tr key={line.line_id}><td style={cell}><input type="checkbox" aria-label={`Pasirinkti prekę ${line.description}`} checked={lineIds.includes(line.line_id)} onChange={event => { setLineIds(previous => event.target.checked ? [...previous, line.line_id] : previous.filter(id => id !== line.line_id)); changed(); }} /></td>
            <td style={cell}>{line.description}</td><td style={cell}>{line.quantity ?? 'TODO'} {line.unit || ''}</td><td style={cell}>{line.line_amount} {line.currency}</td><td style={cell}>{line.net_weight ?? 'TODO'}</td></tr>)}</tbody></table></div>}
      </fieldset>
      {state.goods.report ? <div aria-label="Prekių sumų patikra"><h4>Sumų sutikrinimas</h4>
        <p>{state.goods.report.arithmetic_consistent ? 'Įrašytų prekių sumos aritmetiškai sutampa.' : 'Yra sumų neatitikimų. Siuntos Apply negalimas, kol jie nesuderinti.'} Tai nėra savarankiškas originalo tikslumo patvirtinimas.</p>
        <ul>{(state.goods.report.invoice_reconciliation || []).map((row, i) => <li key={i}>{row.currency}: prekių suma {row.line_amount_sum}, sąskaitos prekių suma {row.goods_total ?? 'TODO'} · {row.status === 'exact' ? 'sutampa' : 'patikrinti'}</li>)}</ul>
      </div> : null}
      <fieldset disabled={locked || !state.source_current || !state.goods.source_current}><legend>Pasirinkti bendri laukai ir jų originalai</legend>
        <p>Programa užpildo patikrintus duomenis ir jų šaltinius. Nežinomi ar nesuderinti laukai lieka TODO. Esama įvestis neperrašoma.</p>
        <button style={button} disabled={locked || !state.source_current || !state.goods.source_current} onClick={importFields}>Užpildyti tuščius laukus iš dokumentų</button>
        {state.field_proposals?.todo?.length ? <p>Dar reikia patikrinti: {state.field_proposals.todo.map(row=>shipmentFieldLabels[row.field]||row.field).join(', ')}.</p>:null}
        {fields.map((row, index) => <fieldset key={row.field} style={{ border: '1px solid #c3ccd2', margin: '10px 0', padding: 10 }}><legend>{shipmentFieldLabels[row.field]}</legend>
          <label><input type="checkbox" checked={row.enabled} onChange={event => changeField(index, 'enabled', event.target.checked)} /> Perkelti {shipmentFieldLabels[row.field]}</label>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 8 }}>
            <label>Reikšmė: {shipmentFieldLabels[row.field]}<>{preparationCodeBindings[row.field]?<PreparationCodePicker bindingKey={row.field} label={`Reikšmė: ${shipmentFieldLabels[row.field]}`} disabled={!row.enabled||locked||!state.source_current||!state.goods.source_current} value={row.value} onChange={value=>changeField(index,'value',value)} />:<input style={{ ...input, display: 'block' }} disabled={!row.enabled} value={row.value} onChange={event => changeField(index, 'value', event.target.value)} maxLength={300} />}</></label>
            <label>Šaltinis: {shipmentFieldLabels[row.field]}<select style={{ ...input, display: 'block' }} disabled={!row.enabled} value={row.logical_document_id} onChange={event => {
              const source = docs.find(doc => doc.logical_id === event.target.value);
              setFields(previous => previous.map((item, i) => i === index ? { ...item, logical_document_id: event.target.value, page: source?.page_start || 1,
                automatic_candidate:undefined,source_evidence:undefined,reason:item.automatic_candidate?'':item.reason } : item)); changed();
            }}><option value="">Pasirinkite patvirtintą dokumentą</option>{docs.map(doc => <option key={doc.logical_id} value={doc.logical_id}>{doc.document_kind} · {doc.document_number || 'numeris TODO'} · #{doc.document_id} / {doc.page_start}–{doc.page_end} psl.</option>)}</select></label>
            <label>Puslapis: {shipmentFieldLabels[row.field]}<input style={{ ...input, display: 'block', width: 90 }} type="number" min={1} max={20} disabled={!row.enabled} value={row.page} onChange={event => changeField(index, 'page', Number(event.target.value))} /></label>
          </div>
          <label style={{ display: 'block', marginTop: 8 }}>Paaiškinimas: {shipmentFieldLabels[row.field]}<input style={{ ...input, display: 'block', width: '100%', boxSizing: 'border-box' }} disabled={!row.enabled} value={row.reason} maxLength={1000} onChange={event => changeField(index, 'reason', event.target.value)} /></label>
        </fieldset>)}
        <label style={{ display: 'block' }}>Siuntos pasirinkimo pagrindimas<input style={{ ...input, display: 'block', width: '100%', boxSizing: 'border-box' }} value={reason} maxLength={1000} onChange={event => { setReason(event.target.value); changed(); }} /></label>
        <label style={{ display: 'block', margin: '10px 0' }}><input type="checkbox" checked={reviewed} onChange={event => setReviewed(event.target.checked)} /> Patikrinau pasirinktų prekių ir bendrų duomenų priklausymą šiai siuntai; nežinomi laukai lieka TODO</label>
        <button style={button} disabled={!reviewed || !lineIds.length || !state.goods.report?.arithmetic_consistent || reason.trim().length < 3} onClick={apply}>S.2. Pritaikyti pasirinktus siuntos duomenis</button>
      </fieldset>
      {state.applied ? <div aria-label="Pritaikyti siuntos duomenys"><h4>Išsaugota siuntos darbo suvestinė {state.current ? '· aktuali' : '· reikia pakartotinės peržiūros'}</h4>
        <ul>{Object.entries(appliedFields).map(([name, item]: [string, any]) => <li key={name}>{shipmentFieldLabels[name] || name}: {String(item?.value ?? '')} · {item?.page ?? 'TODO'} psl.</li>)}</ul>
        <p>Ši projekcija nepakeičia senųjų siuntos laukų ar muitinės būsenų.</p>
      </div> : null}
      <details><summary>Siuntos sprendimų istorija ({state.history.length})</summary><ul>{state.history.map((row, i) => <li key={row.receipt_sha256 || i}>Versija {row.revision} · {row.recorded_at} · kvitas {row.receipt_sha256}</li>)}</ul></details>
      <div style={{ marginTop: 14 }}><button style={button} disabled={locked || dirty || !state.current || !reviewed} onClick={build}>S.3. Parengti ruošinį iš aktualių siuntos duomenų</button></div>
      <p>Kiekiai, vienetai ir kainos lieka darbo registre, kai EX katalogas neturi atitinkamo lauko. Šalys siūlomos tik pagal CMR vietos laukus su šaltinio nuoroda. Pakuotės kodas, procedūra ir galutinė klasifikacija reikalauja pagrįsto pasirinkimo.</p>
    </> : null}
    {currentProposal && !saved ? <div>
      <p role="status">Parengtas kanoninis EX ruošinys. Tai nėra muitinės parengties patvirtinimas.</p>
      <ShipmentCountrySummary report={currentProposal.shipment_countries}/>
      {continuation?.kind==='existing'?<section aria-label="Esamos deklaracijos tęsimas"><p>Ši byla jau turi deklaraciją. Tęskite esamą įrašą; papildoma kopija nekuriama.</p>
        <label><input type="checkbox" checked={editorReview} disabled={busy||editing||!!pendingState} onChange={event=>setEditorReview(event.target.checked)}/> Peržiūrėjau aktualų siuntos pasiūlymą ir esamos deklaracijos reikšmes. Atnaujinimas išsaugos naują to paties įrašo versiją su nauja kilme.</label>
        {continuation.items.map(item=>item.available?<div key={item.record_id}><button type="button" onClick={()=>workspace.openWindow?workspace.openWindow(`/records/${item.record_id}`):window.location.assign(`/client/records/${item.record_id}`)}>S.4. Tęsti esamą deklaraciją {item.lrn||'#'+item.record_id}</button><button type="button" disabled={!editorReview||busy||stale||editing||!!pendingState} onClick={()=>openVersionUpdate(item.record_id)}>S.4. Atnaujinti tos pačios deklaracijos #{item.record_id} versiją iš aktualių šaltinių</button></div>:<p key={item.record_id}>Deklaracijos #{item.record_id} duomenų peržiūra nepasiekiama; nauja kopija nekuriama.</p>)}
      </section>:continuation?.kind!=='new'?<p role="status">Tikrinamas esamos deklaracijos susiejimas. Naujos kopijos kūrimas užblokuotas.</p>:null}

      {currentProposal.transport_modes ? <section aria-label="Transporto rūšis iš dokumentų" style={{border:'1px solid #aebbb3',background:'#f0f2f0',color:'#202a30',padding:10}}>
        <h4>25 / 26 · Transporto rūšis iš dokumentų</h4>
        {currentProposal.transport_modes.status === 'proposed' ? <><p>3 — kelių transportas. Pasiūlyta iš šiai siuntai priskirto patvirtinto CMR; patikrinkite, ar nėra skirtingų transporto atkarpų.</p>
          <ul>{currentProposal.transport_modes.sources.map((s: any) => <li key={s.logical_document_id}>CMR {s.document_number || 'B/N'} · dokumentas #{s.document_id}, {s.page_start}–{s.page_end} psl.</li>)}</ul></>
          : <p role="status">TODO — transporto atkarpos arba dokumentai nepakankami, prieštaringi ar pasenę. Kodai neparinkti; patikrinkite šaltinius ir jau įvestas reikšmes.</p>}
        <p>Esami skirtingi kodai neperrašomi. Tai pasiūlymas peržiūrai, ne siuntimo leidimas.</p>
      </section> : null}
      <Ex1CollectionReport report={currentProposal.collection_report}/>
      {currentProposal.transport_vehicle ? <section aria-label="Transporto numerio perkėlimas" style={{border:'1px solid #aebbb3',background:'#f0f2f0',color:'#202a30',padding:10}}>
        <h4>18 · Transporto numeris iš dokumentų</h4>
        {currentProposal.transport_vehicle.fields.map(f=>f.field==='departure_identification'?<p key={f.field}>{f.value} — patvirtintos siuntos {f.source?.document_kind==='invoice'?'INV „Truck No“ grafos':'CMR'} identifikatorius.</p>:null)}
        <p>Registracijos šalis, identifikavimo rūšis ir pasienio transporto priemonė nespėjami — TODO.</p>
        {currentProposal.transport_vehicle.status!=='proposed'&&<p>Automatiškai neperkelta: reikia šaltinio arba esamų duomenų konflikto peržiūros.</p>}
      </section>:null}
      {currentProposal.document_references ? <section aria-label="Dokumentų nuorodų perkėlimas" style={{border:'1px solid #aebbb3',background:'#f0f2f0',color:'#202a30',padding:10}}>
        <h4>44 · Dokumentų nuorodos</h4><p>Siūlomos nuorodos iš patvirtinto registro. Tai nėra failų atrankos ar siuntimo muitinei patvirtinimas.</p>
        <table><thead><tr><th>Dokumentas</th><th>Numeris</th><th>Kodas</th><th>Būsena</th></tr></thead><tbody>
          {currentProposal.document_references.candidates.map(c=><tr key={c.logical_id}><td>{c.document_kind}</td><td>{c.document_number||'TODO'}</td><td>{c.type||'TODO'}</td><td>{c.status==='proposed'?'Pasiūlyta peržiūrai':c.status==='preserved'?'Esamas įrašas išsaugotas':'TODO — kodas ar šaltinis nepatvirtintas'}</td></tr>)}
        </tbody></table><p>Išdavimo ar pakrovimo data nekopijuojama į galiojimo datos lauką.</p>
      </section>:null}
      {currentProposal.security_policy ? <section aria-label="Automatinė saugos duomenų taisyklė" style={{border:'1px solid #aebbb3',background:'#f0f2f0',color:'#202a30',padding:10}}>
        <h4>Saugos duomenys: automatinis pasiūlymas</h4>
        <p>{currentProposal.security_policy.status === 'proposed' ? '2 — eksportas su EXS saugos duomenimis. Pasiūlyta pagal numatytąją pildymo politiką.' : 'Esamas pasirinkimas išsaugomas arba reikia patikslinimo (TODO).'}</p>
        <p>{currentProposal.security_policy.reason}</p>
        <p>0 automatiškai neparenkamas. Pasirašymas ir siuntimas nevykdomi.</p>
      </section> : null}
      <details><summary>Peržiūrėti siuntos EX ruošinį</summary><CustomsForm key={`view:${currentProposal.proposal_fingerprint}`} profileId={currentProposal.profile_id} initialTree={currentProposal.declaration} initialGoodsIdentity={currentProposal.initial_goods_identity} initialMifInvoice={currentProposal.initial_mif_invoice} readOnly /></details>
      <p>Neužbaigtos prievolės ir likę neužpildyti laukai turi būti peržiūrėti prieš galutinį deklaracijos patvirtinimą.</p>
      {!editing && continuation?.kind==='new' ? <><label style={{ display: 'block', margin: '10px 0' }}><input type="checkbox" checked={editorReview} onChange={event => setEditorReview(event.target.checked)} /> Suprantu, kad atveriu ruošinį pildymui; išsaugant bus patikrinta jo kilmė, galutinis pateikimas neleidžiamas</label>
        <button style={button} disabled={!editorReview || busy || stale || !!pendingState} onClick={() => setEditing(true)}>S.4. Atverti siuntos ruošinį pildymui</button></> : null}
    </div> : null}
    {editing && proposal && !updateForm ? <div><h4>Siuntos deklaracijos ruošinio pildymas</h4>
      {stale ? <p role="alert">Šaltinių kontekstas pasikeitė. Įvestis palikta; prieš išsaugojimą serveris iš naujo tikrins kilmę.</p> : null}
      <fieldset disabled={wrongDraft || stale}><CustomsForm key={`edit:${proposal.proposal_fingerprint}`} profileId={proposal.profile_id} initialTree={proposal.declaration}
        initialGoodsIdentity={proposal.initial_goods_identity} initialMifInvoice={proposal.initial_mif_invoice}
        preparationSource={formSource} onSaved={value => { setSaved(value); setEditing(false); setNotice('Išsaugotas deklaracijos juodraštis. Muitinei nesiųsta.'); }} onCancel={() => setEditing(false)} /></fieldset>
    </div> : null}
    {editing&&updateForm&&proposal?<section aria-label="Tos pačios deklaracijos nauja versija"><h4>S.4. Darbo versija #{draftId} → deklaracija #{updateForm.recordId}, ankstesnė versija {updateForm.form.version_no}</h4><p>Ankstesnės reikšmės išsaugotos. Palyginkite jas su aukščiau parodytu aktualiu siuntos pasiūlymu; nežinomos reikšmės nekopijuojamos. Įrašymas nekeičia LRN ir nesukuria kitos deklaracijos.</p><fieldset disabled={wrongDraft||stale}><CustomsForm profileId={updateForm.form.customs_form_id} initialTree={updateForm.form.declaration} initialEditorMetadata={updateForm.form} initialXmlSenderRole={updateForm.form.xml_sender_role} recordId={updateForm.recordId} baseDatasetId={updateForm.form.dataset_id} savedLrn={updateForm.form.lrn} preparationSource={formSource} preparationUpdate={updateBinding} workingCopyEnabled={false} onSaved={value=>{setSaved({...value,id:updateForm.recordId});setUpdateForm(null);setEditing(false);setNotice('Išsaugota nauja tos pačios deklaracijos versija. V.5 ir V.6 peržiūrėkite aktualų rezultatą; ankstesnė publikacija lieka istorijoje.')}} onCancel={()=>{setUpdateForm(null);setEditing(false)}}/></fieldset></section>:null}
    {saved ? <p role="status">Išsaugotas deklaracijos juodraštis {saved.lrn || saved.id}. Jį rasite <a href="/client/records-archive">deklaracijų archyve</a>. Pateikimas muitinei neatliktas.</p> : null}
    <ShipmentContext draftId={draftId} contextVersion={contextVersion} />
  </section>;
}
