import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, {useEffect, useRef, useState} from 'react';
import {preparationGet, preparationPost} from '../../api/orderDrafts';
import {validLineChoiceState} from '../../lineChoiceReview';
import {massChoiceKey, massProposalPayload, validMassProposal} from '../../massProposalReview';
import {massApplyPayload, validMassApply, massWriteNotice} from '../../massApplyReview';

const fieldLabel = field => field === 'net_weight' ? 'Neto masė' : 'Bruto masė';
const sourceLabel = c => `Dokumentas ${c.source.document_id}, ${c.source.location.sheet || 'lentelė'}, eilutė ${c.source.location.row}${c.coordinate ? `, ${c.coordinate}` : ''}`;
const diagnostics = {mass_explicit_kg_required:'Šaltinyje turi būti aiškiai nurodytas kg vienetas.',
  mass_existing_value_conflict:'Deklaracijoje jau įrašyta kitokia masė. Ji nebus perrašyta.',
  mass_target_value_out_of_bounds:'Masė neatitinka deklaracijos lauko dydžio arba tikslumo ribų.',
  mass_field_unmapped:'Šiam laukui masės perkėlimas nenumatytas.'};

export default function PreparationMassProposal({draftId, preflight, disabled, onApplied, onRefresh}) {
  const [options,setOptions] = useState(null), [journal,setJournal] = useState(null);
  const [choiceKey,setChoiceKey] = useState(''), [target,setTarget] = useState('');
  const [unit,setUnit] = useState(false), [match,setMatch] = useState(false), [reason,setReason] = useState('');
  const [result,setResult] = useState(null), [busy,setBusy] = useState(false), [error,setError] = useState('');
  const [reviewed,setReviewed] = useState(false), [uncertain,setUncertain] = useState(false);
  const pending = useRef(null), writing = useRef(false);
  const context = `${draftId}:${preflight.record_id}:${preflight.fingerprint}`;
  const active = useRef({context,disabled}), serial = useRef(0);
  active.current = {context,disabled};
  useEffect(() => {
    serial.current++;setOptions(null);setJournal(null);setChoiceKey('');setTarget('');
    setUnit(false);setMatch(false);setReason('');setResult(null);setError('');setBusy(false);
    setReviewed(false);setUncertain(false);pending.current=null;writing.current=false;
    return () => {serial.current++;};
  },[context,disabled]);
  const choices = options?.context === context ? options.current_choices.filter(c => ['net_weight','gross_weight'].includes(c.field)) : [];
  const selected = choices.find(c => massChoiceKey(c) === choiceKey);
  const targets = options?.context === context ? options.target_options : [];
  const currentResult = result?.context === context ? result : null;
  const provenanceOnly = currentResult?.placements[0]?.assessment.status === 'already_present';
  const resetApply = () => {setReviewed(false);pending.current=null;setUncertain(false);};
  const resetReview = () => {setUnit(false);setMatch(false);setReason('');setResult(null);resetApply();};
  const alive = id => id === serial.current && active.current.context === context && !active.current.disabled;
  async function load() {
    if (disabled || busy) return;
    const id = ++serial.current;setBusy(true);setError('');setOptions(null);setJournal(null);
    setChoiceKey('');setTarget('');resetReview();
    try {
      const state = await preparationGet(draftId,'line_choices');
      if (!alive(id)) return;
      if (!validLineChoiceState(state,state.line_evidence_fingerprint)) throw new Error('invalid');
      const value = await preparationPost(draftId,`saved_forms/${preflight.record_id}/mass_proposal`,massProposalPayload(preflight,state));
      if (!alive(id)) return;
      if (!validMassProposal(value,preflight,state)) throw new Error('invalid');
      setJournal(state);setOptions({...value,context});
    } catch (err) {if (alive(id)) setError('Masių šaltinių gauti nepavyko. Atnaujinkite deklaracijos patikrą ir bandykite dar kartą.');}
    finally {if (alive(id)) setBusy(false);}
  }
  async function preview() {
    if (disabled || busy || pending.current || !selected || !target || !unit || !match) return;
    const id = ++serial.current;setBusy(true);setResult(null);setError('');
    resetApply();
    try {
      const placement = {receipt_sha256:selected.receipt_sha256, observation_id:selected.observation_id,
        target_goods_item_number:Number(target), reviewed_mass_unit:unit, reviewed_correspondence:match, reason};
      const value = await preparationPost(draftId,`saved_forms/${preflight.record_id}/mass_proposal`,massProposalPayload(preflight,journal,placement));
      if (!alive(id)) return;
      if (!validMassProposal(value,preflight,journal,placement)) throw new Error('invalid');
      setResult({...value,context});
    } catch (err) {if (alive(id)) {setOptions(null);setJournal(null);setError('Šaltiniai ar deklaracija pasikeitė arba pasiūlymas nepatikrintas. Atnaujinkite patikrą ir pasirinkite iš naujo.');}}
    finally {if (alive(id)) setBusy(false);}
  }
  async function apply() {
    if (disabled || busy || writing.current || !currentResult || !reviewed) return;
    let attempt=pending.current;
    if (!attempt) {
      const operation=provenanceOnly ? 'rebind' : 'apply';
      try {attempt={operation,payload:massApplyPayload(preflight,journal,currentResult,currentResult.placements[0],reviewed,crypto.randomUUID(),operation)};}
      catch {setError('Pasiūlymą reikia peržiūrėti iš naujo.');return;}
      pending.current=attempt;
    }
    // Synchronous lock prevents a second click before React renders busy.
    writing.current=true;
    const id=++serial.current;setBusy(true);setError('');
    try {
      const value=await preparationPost(draftId,`saved_forms/${preflight.record_id}/mass_proposal/${attempt.operation}`,attempt.payload);
      if (!alive(id)) return;
      if (!validMassApply(value,preflight)) throw new Error('unverified_response');
      pending.current=null;setUncertain(false);setResult(null);setOptions(null);setJournal(null);setReviewed(false);
      await onApplied?.({...value,provenance_only:attempt.operation === 'rebind'});
    } catch (err) {
      if (!alive(id)) return;
      if (err?.status === 409 || err?.status === 403 || err?.status === 422) {
        pending.current=null;setUncertain(false);setResult(null);setOptions(null);setJournal(null);setReviewed(false);
        setError('Versija, šaltiniai arba prieiga pasikeitė. Atnaujinkite patikrą ir peržiūrėkite pasirinkimą iš naujo.');
      } else {
        setUncertain(true);
        setError('Įrašymo patvirtinimo negavome. Pakartokite tą patį veiksmą arba atnaujinkite deklaracijos patikrą.');
      }
    } finally {if (alive(id)) {writing.current=false;setBusy(false);}}
  }
  useWorkWindowGuard({dirty: !!choiceKey || !!target || !!reason.trim() || reviewed || unit || match, pending: !!pending.current, busy: busy && writing.current, label: 'Masių perkėlimas'});
  return <section aria-label="Prekės masių perkėlimo peržiūra" style={{maxWidth:900,overflowWrap:'anywhere'}}>
    <h5>Prekės masių perkėlimo peržiūra</h5>
    <p>Pasirinkite užfiksuotą masės reikšmę ir konkrečią deklaracijos prekę. Ši peržiūra deklaracijos nekeičia; prekių ir pakuočių atitiktį reikia sutikrinti atskirai.</p>
    <button disabled={disabled || busy || uncertain} onClick={load}>{busy ? 'Tikrinama…' : 'Rodyti užfiksuotas mases ir prekes'}</button>
    {error ? <p role="alert">{error}</p> : null}
    {options?.context === context ? <fieldset disabled={disabled || busy || uncertain}>
      <legend>Šaltinis ir deklaracijos prekė</legend>
      {!choices.length ? <p>Aktualių užfiksuotų masių nėra. Pirmiausia eilučių peržiūroje užfiksuokite skaičiaus interpretaciją.</p> : <>
        <label>Masės šaltinis <select value={choiceKey} onChange={e => {setChoiceKey(e.target.value);setTarget('');resetReview();}}>
          <option value="">Pasirinkite šaltinį</option>{choices.map(c => <option key={massChoiceKey(c)} value={massChoiceKey(c)}>{fieldLabel(c.field)} · {c.raw_value} · {sourceLabel(c)}</option>)}
        </select></label>
        {selected ? <p>Originalas: {selected.raw_value}; pasirinkta interpretacija: {selected.decimal_value}; masės vienetas: {selected.context.mass_unit || 'nenurodytas'}. {sourceLabel(selected)}.</p> : null}
        <label>Deklaracijos prekė <select value={target} onChange={e => {setTarget(e.target.value);resetReview();}}>
          <option value="">Pasirinkite prekę</option>{targets.map(t => <option key={t.goods_item_number} value={t.goods_item_number}>{t.goods_item_number}. {t.description || 'Aprašymas neįrašytas'}</option>)}
        </select></label>
        <label style={{display:'block'}}><input type="checkbox" checked={unit} onChange={e => {setUnit(e.target.checked);setResult(null);resetApply();}} />Sutikrinau šaltinyje nurodytą masės vienetą</label>
        <label style={{display:'block'}}><input type="checkbox" checked={match} onChange={e => {setMatch(e.target.checked);setResult(null);resetApply();}} />Sutikrinau, kad ši masė priklauso pasirinktai deklaracijos prekei</label>
        <label style={{display:'block'}}>Susiejimo pagrindimas <input value={reason} maxLength={1000} onChange={e => {setReason(e.target.value);setResult(null);resetApply();}} /></label>
        <button disabled={!selected || !target || !unit || !match || reason.trim().length < 3} onClick={preview}>Patikrinti masės perkėlimo pasiūlymą</button>
      </>}
    </fieldset> : null}
    {currentResult ? <div role="status"><p>{currentResult.state === 'blocked' ? 'Perkėlimas blokuojamas.' : currentResult.placements[0].assessment.status === 'already_present' ? 'Tokia masė jau įrašyta; originalus įrašas išlieka.' : 'Masę galima siūlyti pasirinktai prekei.'} {massWriteNotice(uncertain || !!pending.current)}</p>
      <p>Esama masė: {currentResult.placements[0].current_value || 'neįrašyta'}. Siūloma masė: {currentResult.placements[0].assessment.proposed_value ?? 'nenumatyta'}.</p>
      {currentResult.placements[0].assessment.diagnostics.map((d,i) => <p key={i}>{diagnostics[d] || 'Šios reikšmės perkėlimo patikra nepraeita.'}</p>)}
      {currentResult.state === 'proposed' ? <>
        {provenanceOnly ? <p>Galite atskirai susieti esamą masę su šiuo peržiūrėtu šaltiniu. Bus sukurta nauja juodraščio versija su nauja kilme; pati masė ir ankstesnė versija išlieka. Kitų masių kilmė šiuo veiksmu nepatvirtinama.</p> : null}
        <label style={{display:'block'}}><input type="checkbox" checked={reviewed} disabled={disabled || busy || uncertain} onChange={e => setReviewed(e.target.checked)} />{provenanceOnly ? 'Peržiūrėjau šaltinį ir sutinku atnaujinti šios masės kilmę nekeičiant jos reikšmės' : 'Peržiūrėjau pasiūlytą masę ir sutinku ją įrašyti naujoje juodraščio versijoje'}</label>
        <button disabled={disabled || busy || !reviewed} onClick={apply}>{busy ? 'Saugoma…' : uncertain ? 'Pakartoti tą patį įrašymą' : provenanceOnly ? 'Atnaujinti masės kilmę naujoje juodraščio versijoje' : 'Įrašyti masę naujoje juodraščio versijoje'}</button>
      </> : null}
      <p>Peržiūra nepatvirtina visos deklaracijos ir nesuteikia leidimo ją pateikti.</p>
    </div> : null}
    {uncertain ? <button disabled={disabled || busy} onClick={() => onRefresh?.(preflight.record_id)}>Atnaujinti deklaracijos patikrą</button> : null}
  </section>;
}
