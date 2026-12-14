import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { goodsFailure, goodsGroup, goodsImportSuggestions, goodsOriginalUrl, goodsPdfCandidates, goodsPending, goodsReceiptMatches, goodsSaveRequest, newGoodsLine, updateGoodsLine } from '../../documentRegisterGoods.js';
import DocumentCrossDocument from './DocumentCrossDocument';
import DocumentFactAssignments from './DocumentFactAssignments';
import {assignDocumentFact} from '../../documentFactAssignment.js';
import {packingAssignment} from '../../packingAssignment.js';
import { goodsTableTotals } from '../../goodsTableTotals.js';
import GoodsUnitPicker from '../../GoodsUnitPicker';
import GoodsPackagePicker from '../../GoodsPackagePicker';
import GoodsCurrencyPicker from '../../GoodsCurrencyPicker';
import PreparationCodePicker from '../../PreparationCodePicker';
import GoodsCommodityPicker from '../../GoodsCommodityPicker';
import GoodsCustomsDescription, {useGoodsCustomsDescriptions, GoodsDescriptionToolbar} from '../../GoodsCustomsDescription.jsx';

const field = { padding: 7, background: '#fff', color: '#202a30', border: '1px solid #64748b', borderRadius: 3, boxSizing: 'border-box' as const, maxWidth: '100%' };
const button = { ...field, background: '#075985', color: '#fff', cursor: 'pointer', fontWeight: 700 };
const cell = { padding: 7, border: '1px solid #c3ccd2', verticalAlign: 'top' as const };
const labels = { description: 'Prekės aprašymas', quantity: 'Kiekis', unit: 'Vnt.', line_amount: 'Eilutės suma', currency: 'Valiuta', origin: 'Kilmė', hs_code: 'HS kodas', net_weight: 'Neto kg', gross_weight: 'Bruto kg' };
const conditionLabels = { additional_declaration_type: 'Papildomas deklaracijos tipas', procedure: 'Prašoma procedūra', previous_procedure: 'Ankstesnė procedūra', destination_country: 'Paskirties šalis' };
const warningLabels = { invoice_missing_lines: 'Sąskaitai trūksta prekių eilučių', invoice_missing_goods_total: 'Nenurodyta sąskaitos prekių suma', invoice_mismatch: 'Prekių eilučių suma nesutampa su sąskaita' };
const pdfWarningLabels = { registry_review_required: 'Pirmiausia reikia aktualios dokumentų registro peržiūros', invoice_source_unavailable: 'Sąskaitos nuskaitymo šaltinis nepasiekiamas', pdf_table_duplicate_headers: 'Lentelės antraštės pasikartoja — struktūra nepatikima', pdf_table_row_structure_uncertain: 'Neaiški lentelės eilutės struktūra', pdf_table_structure_unavailable: 'Palaikoma tekstinės lentelės struktūra nerasta', pdf_ocr_table_requires_human_review: 'Privaloma žmogaus patikra pagal originalą' };

export default function DocumentRegisterGoods({ draftId, contextVersion = '' }: { draftId: number; contextVersion?: string }) {
  const [state, setState] = useState<any>(null), [lines, setLines] = useState<any[]>([]), [totals, setTotals] = useState<any[]>([]);
  const [groups, setGroups] = useState<any[]>([]), [selectedMembers, setSelectedMembers] = useState<string[]>([]);
  const [groupReason, setGroupReason] = useState(''), [groupReviewed, setGroupReviewed] = useState(false);
  const [dirty, setDirty] = useState(false), [busy, setBusy] = useState(false), [reviewed, setReviewed] = useState(false);
  const [reason, setReason] = useState(''), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [pendingState, setPendingState] = useState<any>(null), pending = useRef<any>(null);
  const sequence = useRef(0), identity = useRef(draftId);
  const [pdfResult, setPdfResult] = useState<any>(null), [pdfBusy, setPdfBusy] = useState(false), [pdfError, setPdfError] = useState('');
  const pdfRequest = useRef({ generation: 0, sequence: 0, controller: null as AbortController | null });
  const currentContext = useRef(contextVersion);
  const [loadedContext, setLoadedContext] = useState<string | null>(null);
  if (currentContext.current !== contextVersion) {
    currentContext.current = contextVersion; sequence.current++;
    pdfRequest.current.generation++; pdfRequest.current.sequence++; pdfRequest.current.controller?.abort();
  }
  const contextStale = loadedContext !== contextVersion;
  useEffect(() => { setBusy(false); setReviewed(false); }, [contextVersion]);
  // The parent must mount this editor with key={draftId}; refuse any accidental
  // prop reuse rather than carrying an unknown mutation into another draft.
  const wrongDraft = identity.current !== draftId;
  const base = `/api/admin/order_drafts/${identity.current}/document_register/goods`;
  const invoices = state?.confirmed_invoices || [];
  const tableTotals = goodsTableTotals(lines);
  const descriptions = useGoodsCustomsDescriptions({draftId, contextKey: JSON.stringify([contextVersion,state?.source_fingerprint,state?.registry_revision,state?.revision]), registryRevision:state?.registry_revision, goodsRevision:state?.revision, blocked:dirty||wrongDraft||busy||!!pendingState||contextStale||!state?.can_edit});
  const descriptionSources = row => { const invoice=invoices.find(item=>item.logical_id===row.logical_document_id); return invoice ? [{document_id:invoice.document_id,page:invoice.page_start}] : []; };
  const pdfPreview = !wrongDraft && pdfResult?.contextVersion === contextVersion
    && pdfResult?.generation === pdfRequest.current.generation ? pdfResult.value : null;
  useEffect(() => { setPdfBusy(false); setPdfError(''); return () => { pdfRequest.current.sequence++; pdfRequest.current.controller?.abort(); }; }, [contextVersion]);
  async function loadPdfCandidates() {
    if (wrongDraft || pdfBusy) return;
    pdfRequest.current.controller?.abort();
    const controller = new AbortController(), token = ++pdfRequest.current.sequence;
    const generation = pdfRequest.current.generation, context = contextVersion;
    pdfRequest.current.controller = controller;
    const current = () => !controller.signal.aborted && token === pdfRequest.current.sequence
      && generation === pdfRequest.current.generation && context === currentContext.current;
    setPdfBusy(true); setPdfError('');
    try {
      const result = await api(`/api/admin/order_drafts/${identity.current}/document_register/pdf_lines`, { signal: controller.signal });
      if (!current()) return;
      setPdfResult({ contextVersion: context, generation, value: goodsPdfCandidates(result) });
    } catch (cause: any) {
      if (current()) { setPdfResult(null); setPdfError(cause?.status === 401 || cause?.status === 403 ? 'Neturite teisių arba seansas pasibaigė.' : 'PDF lentelių pasiūlymai nepatvirtinti. Atnaujinkite peržiūrą.'); }
    } finally { if (current()) setPdfBusy(false); }
  }
  function install(value) {
    if (!value || value.draft_id !== identity.current || value.contract_version !== 1 || !Number.isSafeInteger(value.revision)
        || !Array.isArray(value.lines) || !Array.isArray(value.invoice_totals) || !Array.isArray(value.confirmed_invoices)
        || !Array.isArray(value.groups) || !Array.isArray(value.history) || typeof value.can_edit !== 'boolean') throw new Error('Gautas neatitinkantis prekių registro atsakymas.');
    setState(value); setLines(value.lines); setTotals(value.invoice_totals); setGroups(value.groups); setSelectedMembers([]); setGroupReason(''); setGroupReviewed(false); setDirty(false); setReviewed(false); setReason(''); setLoadedContext(currentContext.current);
  }
  async function load() {
    if (wrongDraft || pending.current || busy || descriptions.lockGoods) return;
    if (dirty && !window.confirm('Pakeisti neišsaugotus duomenis serverio versija?')) return;
    const token = ++sequence.current; setBusy(true); setError('');
    try { const value = await api(base); if (token === sequence.current) install(value); }
    catch (cause: any) { if (token === sequence.current) setError(cause?.status === 401 || cause?.status === 403 ? 'Neturite teisių arba seansas pasibaigė.' : cause.message || 'Nepavyko gauti registro.'); }
    finally { if (token === sequence.current) setBusy(false); }
  }
  useEffect(() => { load(); return () => { sequence.current++; }; }, []);
  useEffect(() => {
    const warn = event => { if (dirty || pending.current) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', warn); return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  function changed() { setDirty(true); setReviewed(false); setGroupReviewed(false); setError(''); }
  function changeLine(index, name, value) { setLines(lines.map((row, i) => i === index ? updateGoodsLine(row, name, value) : row)); changed(); }
  function changeTotal(index, name, value) {
    setTotals(totals.map((row, i) => i === index ? { ...row, [name]: value, field_provenance: null, manual_reason: null } : row)); changed();
  }
  function changePackage(index, packageIndex, name, value) {
    changeLine(index, 'packages', lines[index].packages.map((item, i) => i === packageIndex ? { ...item, [name]: value || null } : item));
  }
  function changeCondition(index, name, value) {
    const next = { ...(lines[index].conditions || {}) };
    if (value === '') delete next[name]; else next[name] = value;
    changeLine(index, 'conditions', Object.keys(next).length ? next : null); setGroupReviewed(false);
  }
  function addGroup() {
    try {
      const group = goodsGroup({ groupId: crypto.randomUUID(), lineIds: selectedMembers, lines, reason: groupReason, reviewed: groupReviewed });
      if (group.line_ids.some(id => groups.some(existing => existing.line_ids.includes(id)))) throw new Error('Eilutė jau priklauso kitai grupei. Pirmiausia pašalinkite ankstesnį grupavimą.');
      setGroups([...groups, group]); setSelectedMembers([]); setGroupReason(''); setGroupReviewed(false); changed();
    } catch (cause: any) { setError(cause.message); }
  }
  function assignPacking(proposal) {
    if (wrongDraft || busy || pending.current || descriptions.lockGoods || contextStale || !state?.can_edit) {
      setError('Užbaikite nepatvirtintą išsaugojimą arba atnaujinkite prekių registrą. Įvestis išsaugota.');return false;
    }
    try {
      const updated=packingAssignment({state,lines,proposal});
      setLines(updated);changed();
      setNotice('Palečių priskyrimas parengtas neišsaugotoje prekės eilutėje. Patikrinkite ir išsaugokite; „Apply“ neatliktas.');
      return true;
    } catch(cause:any) {setError(cause.message);return false;}
  }
  function importSuggestions(proposal) {
    if (wrongDraft || busy || pending.current || descriptions.lockGoods || contextStale || !state?.can_edit) { setError('Pirmiausia atnaujinkite prekių registrą ir užbaikite nepatvirtintą išsaugojimą.'); return; }
    try {
      const result = goodsImportSuggestions({ state, lines, totals, proposal });
      setLines(result.lines); setTotals(result.totals); changed();
      setNotice(`Į darbo formą įkelti neišsaugoti pasiūlymai: ${result.added} naujų eilučių, ${result.filled} papildytų tuščių laukų. ${result.conflicts ? `${result.conflicts} skirtingų reikšmių palikta nepakeista — sutikrinkite šaltinius.` : 'Esamos reikšmės išsaugotos.'} Patikrinkite originalus ir išsaugokite atskirai.`);
    } catch (cause: any) { setError(cause.message); }
  }
  function assignFact(proposal) {
    if(wrongDraft||busy||pending.current||descriptions.lockGoods||contextStale||!state?.can_edit){setError('Pirmiausia atnaujinkite prekių registrą. Įvestis išsaugota.');return false}
    try {
      setLines(assignDocumentFact({state,lines,...proposal}));changed();
      setNotice('Dokumento faktas priskirtas neišsaugotai INV prekei. Patikrinkite ir išsaugokite darbo registrą; „Apply“ neatliktas.');return true;
    } catch(cause:any){setError(cause.message);return false}
  }
  async function save() {
    if (wrongDraft || busy || descriptions.lockGoods) return;
    if (!pending.current && contextStale) { setError('Pasikeitė dokumentų kontekstas. Atnaujinkite prekių registrą; jūsų pataisos paliktos.'); return; }
    if (!pending.current) {
      try { pending.current = goodsPending(goodsSaveRequest({ state, lines, totals, groups, reviewed, reason, requestId: crypto.randomUUID() })); }
      catch (cause: any) { setError(cause.message); return; }
    }
    let exact = pending.current;
    if (exact.attempted) exact = goodsFailure(exact, undefined, true);
    exact = Object.freeze({ ...exact, attempted: true }); pending.current = exact; setPendingState(exact);
    const token = ++sequence.current; setBusy(true); setError(''); let acknowledged = false;
    try {
      const receipt = await api(base, { method: 'POST', headers: { 'X-Document-Register-Action': 'goods' }, body: exact.body });
      if (!goodsReceiptMatches(exact, receipt)) throw new Error('Serverio kvitas neatitinka užklausos; išsaugota ta pati užklausa pakartojimui.');
      acknowledged = true;
      const value = await api(base);
      if (token !== sequence.current) return;
      install(value); pending.current = null; setPendingState(null);
      setNotice(`Išsaugota prekių darbo registro versija ${value.revision}. Deklaracija ir esamos prekių eilutės nepakeistos.`);
    } catch (cause: any) {
      pending.current = goodsFailure(pending.current, cause, acknowledged); setPendingState(pending.current);
      if (token === sequence.current) setError(cause?.status === 409
        ? 'Pasikeitė dokumentų ar prekių versija. Jūsų įrašai palikti. Jei baigtis nežinoma, pirmiausia pakartokite tą pačią užklausą.'
        : cause?.status === 422 ? 'Serveris nepriėmė reikšmių. Patikrinkite skaičius, šaltinius ir paaiškinimus.'
          : 'Išsaugojimas nepatvirtintas. Tą patį veiksmą galima saugiai pakartoti tuo pačiu identifikatoriumi.');
    } finally { if (token === sequence.current) setBusy(false); }
  }
  const locked = wrongDraft || busy || !!pendingState || !state?.can_edit || descriptions.lockGoods;
  function invoiceSelect(value, onChange) {
    return <select aria-label="Patvirtinta sąskaita" value={value} onChange={e => onChange(e.target.value)} style={{ ...field, width: 180 }}>
      <option value="">Pasirinkite sąskaitą</option>{invoices.map(invoice => <option key={invoice.logical_id} value={invoice.logical_id}>{invoice.document_number || 'Numeris nenustatytas'} · {invoice.page_start}–{invoice.page_end} psl.</option>)}
    </select>;
  }
  function summary(report) {
    const mass = report?.mass_summary, packages = report?.package_summary;
    return <>{mass ? <p>Neto: {mass.net_weight_kg == null ? 'TODO — ne visų eilučių svoris žinomas' : `${mass.net_weight_kg} kg`}. Bruto: {mass.gross_weight_kg == null ? 'TODO — ne visų eilučių svoris žinomas' : `${mass.gross_weight_kg} kg`}.</p> : null}
      {packages ? <><p>Išorinių pakuočių: {packages.total_root_count == null ? 'TODO — priskyrimas nepilnas' : packages.total_root_count}. {Object.entries(packages.known_root_counts_by_type || {}).map(([type, count]) => `${type}: ${count}`).join('; ')}{!packages.complete ? ' (žinoma dalis, ne patvirtinta bendra suma)' : ''}</p>
        {Object.keys(packages.known_nested_counts_by_type || {}).length ? <p>Vidinės pakuotės, atskirai nuo išorinių: {Object.entries(packages.known_nested_counts_by_type).map(([type, count]) => `${type}: ${count}`).join('; ')}.</p> : null}
        {packages.shared_package_ids?.length ? <p>Bendros kelioms prekėms pakuotės: {packages.shared_package_ids.length}. Bendroje suvestinėje skaičiuojamos vieną kartą; proporcingas paskirstymas neatliekamas.</p> : null}
        {packages.shared_outside_selection_ids?.length || packages.parent_outside_selection_ids?.length ? <p style={{ color: '#854d0e' }}>Šios grupės pakuotės bendros su kitomis prekėmis arba išorinė pakuotė priskirta kitai grupei. Grupės pakuočių suma nepatvirtinta.</p> : null}</> : null}</>;
  }
  useWorkWindowGuard({dirty: dirty || !!reason.trim() || reviewed || !!groupReason.trim() || groupReviewed, pending: !!pending.current, busy: busy && !!pending.current, label: 'Prekių registras'});
  return <section aria-label="Siuntos prekių darbo registras" style={{ background: '#fff', color: '#202a30', border: '2px solid #64748b', padding: 16, margin: '20px 0' }}>
    <h3>Siuntos prekės — darbo registras</h3>
    <p style={{ padding: 12, background: '#fef3c7', color: '#854d0e' }}>Papildoma peržiūra. Ribotas tekstinių PDF lentelių adapteris pateikia pasiūlymus; bendras OCR lentelių pilnumas dar TODO. Įrašykite tik patikrinę originalą. Rankinės reikšmės bus pažymėtos jūsų paaiškinimu; tai nėra muitinės patvirtinimas ar „Apply“.</p>
    <button type="button" style={button} onClick={load} disabled={busy || !!pendingState || wrongDraft || descriptions.lockGoods}>P.1. Atnaujinti prekių registrą</button>
    {wrongDraft ? <p role="alert">Pasikeitė juodraštis. Atverkite jo registrą iš naujo.</p> : null}
    {error ? <p role="alert" style={{ background: '#fee2e2', color: '#991b1b', padding: 12 }}>{error}</p> : null}
    <p role="status" aria-live="polite">{busy ? 'Vykdoma…' : notice}</p>
    {state && contextStale ? <p role="alert">Dokumentų registras arba šaltiniai pasikeitė. Pataisos paliktos palyginimui; prieš naują išsaugojimą atnaujinkite prekių registrą.</p> : null}
    {pendingState ? <p style={{ color: '#854d0e' }}>Užklausos {pendingState.requestId} baigtis dar nepatvirtinta. Pataisymai užrakinti; pakartojamas tiksliai tas pats turinys.</p> : null}
    {state && !state.can_edit ? <p>Pirmiausia išsaugokite aktualų patvirtintą dokumentų registrą, tada atnaujinkite šią peržiūrą.</p> : null}
    {state && !invoices.length ? <p>Patvirtintų sąskaitų nėra. Prekių eilutėms reikia patvirtintos sąskaitos.</p> : null}
    <aside aria-label="Patvirtintų sąskaitų originalai"><h4>Šaltiniai</h4>{invoices.map(invoice => <p key={invoice.logical_id}>{invoice.document_number || 'Numeris nenustatytas'} · {invoice.page_start}–{invoice.page_end} psl. {' '}
      {goodsOriginalUrl(invoice.document_id) ? <a href={goodsOriginalUrl(invoice.document_id)} target="_blank" rel="noopener noreferrer" style={{ color: '#075985', textDecoration: 'underline' }}>Atverti originalą atskirai</a> : 'Originalo nuoroda nepasiekiama — TODO'}</p>)}</aside>
    <DocumentCrossDocument draftId={draftId} contextVersion={contextVersion} onImport={importSuggestions} onPacking={assignPacking}/>
    <DocumentFactAssignments state={state} disabled={wrongDraft||busy||!!pending.current||contextStale||descriptions.lockGoods} onAssign={assignFact}/>
    {lines.some(row=>(row.document_fact_allocations||[]).some(proof=>proof.field==='hs_code'))?<p role="status">Prekės kodas paimtas iš originalaus CMR. Galutinė teisinė muitinės klasifikacija nepatvirtinta; dokumento fakto priskyrimas jos nepatvirtina.</p>:null}
    <section aria-label="PDF prekių eilučių pasiūlymai" style={{ background: '#f2f5f7', border: '1px solid #94a3b8', padding: 12, margin: '12px 0' }}>
      <h4>PDF tekstinių lentelių pasiūlymai</h4><p>Tik peržiūra. Pasiūlymai automatiškai neimportuojami į darbo registrą. Matoma citata pagrindžia nuskaitytą tekstą; OCR tikslumą ir priskyrimą reikia patikrinti originale.</p>
      <button type="button" style={button} onClick={loadPdfCandidates} disabled={pdfBusy || wrongDraft}>{pdfBusy ? 'Gaunami lentelių pasiūlymai…' : 'Peržiūrėti PDF lentelių pasiūlymus'}</button>
      {pdfError ? <p role="alert" style={{ color: '#991b1b' }}>{pdfError}</p> : null}
      {pdfResult && !pdfPreview ? <p>Dokumentų kontekstas pasikeitė. Ankstesni pasiūlymai paslėpti; peržiūrą reikia atnaujinti. Jūsų darbo eilutės ir neišspręsta išsaugojimo užklausa išlaikytos.</p> : null}
      {pdfPreview ? <><p>Registro versija: {pdfPreview.registry_revision}. {pdfPreview.source_current ? 'Šaltiniai aktualūs; pasiūlymai nepatvirtinti.' : 'Šaltiniai neaktualūs. Kandidatai nerodomi; reikia dokumentų peržiūros.'} Visų prekių eilučių pilnumas nepatvirtintas.</p>
        {pdfPreview.warnings.length ? <ul style={{ color: '#854d0e' }}>{pdfPreview.warnings.map((warning, index) => <li key={index}>{pdfWarningLabels[warning] || `Neužbaigta patikra: ${warning}`}</li>)}</ul> : null}
        {pdfPreview.source_current && !pdfPreview.candidates.length ? <p>Tinkamų tekstinių lentelių eilučių pasiūlymų nerasta. Tai nereiškia, kad sąskaitoje nėra prekių.</p> : null}
        {pdfPreview.candidates.map(candidate => <details key={candidate.candidate_id} style={{ padding: 10, marginTop: 8, background: '#fff', border: '1px solid #c3ccd2' }}>
          <summary>Prekės eilutės pasiūlymas · failas {candidate.document_id} · {candidate.page} psl.</summary>
          <p><a href={goodsOriginalUrl(candidate.document_id)} target="_blank" rel="noopener noreferrer" style={{ color: '#075985' }}>Atverti originalą atskirai</a></p>
          <ul style={{ color: '#854d0e' }}>{candidate.issues.map((issue, index) => <li key={index}>{pdfWarningLabels[issue] || issue}</li>)}</ul>
          <div style={{ overflowX: 'auto' }}><table style={{ borderCollapse: 'collapse', width: '100%' }}><thead><tr><th style={cell}>Laukas</th><th style={cell}>Nuskaityta citata</th><th style={cell}>Pasiūlymas</th><th style={cell}>Šaltinio vieta</th></tr></thead><tbody>
            {candidate.fields.filter(value => value.field_name !== 'unit_price').map(value => <tr key={value.field_name}><th scope="row" style={cell}>{labels[value.field_name] || value.field_name}</th><td style={{ ...cell, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}><q>{value.raw_value}</q></td>
              <td style={cell}>{value.normalized_value ?? 'Neaišku — būtina patikrinti'}</td><td style={cell}>{value.source.page} psl. · teksto pozicija {value.source.start}–{value.source.end}</td></tr>)}
          </tbody></table></div>
        </details>)}
      </> : null}
    </section>
    <GoodsDescriptionToolbar descriptions={descriptions} dirty={dirty} />
    <fieldset disabled={locked} style={{ border: 0, padding: 0, minWidth: 0 }}>
      <h4>Originalios prekių eilutės</h4>
      <div className="original-goods-scroll" style={{ overflowX: 'auto', maxWidth: '100%' }}><table className="original-goods-table" aria-label="Originalios prekių eilutės" style={{ borderCollapse: 'collapse', tableLayout: 'auto', width: 'max-content', minWidth: '100%', height: 'auto' }}><thead><tr><th style={cell}>Sąskaita</th>{Object.entries(labels).map(([name, label]) => <th key={name} style={cell}>{label}</th>)}<th style={cell}>DI aprašymas LT</th><th style={cell}>Šaltinis</th><th style={cell}>Veiksmas</th></tr></thead>
        <tbody>{lines.map((row, index) => <tr key={row.line_id}><td style={cell}>{invoiceSelect(row.logical_document_id, value => changeLine(index, 'logical_document_id', value))}</td>
          {Object.entries(labels).map(([name, label]) => <td key={name} style={cell}>{name === 'hs_code' ? <GoodsCommodityPicker value={row.hs_code} disabled={locked} label={`${index + 1} eilutė: ${label}`} onChange={value => changeLine(index, 'hs_code', value)} /> : name === 'unit' ? <GoodsUnitPicker value={row.unit} code={row.hs_code} country={row.conditions?.destination_country} disabled={locked} label={`${index + 1} eilutė: ${label}`} onChange={value => changeLine(index, 'unit', value)} /> : name === 'origin' ? <PreparationCodePicker bindingKey="origin" value={row.origin??''} disabled={locked} label={`${index + 1} eilutė: ${label}`} onChange={value=>changeLine(index,'origin',value)} /> : name === 'currency' ? <GoodsCurrencyPicker value={row.currency} disabled={locked} label={`${index + 1} eilutė: ${label}`} onChange={value => changeLine(index, 'currency', value)} /> : <input aria-label={`${index + 1} eilutė: ${label}`} value={row[name] ?? ''} onChange={e => changeLine(index, name, e.target.value)} style={{ ...field, width: name === 'description' ? 260 : 100, minWidth: name === 'description' ? 260 : 100 }} />}</td>)}
          <td style={cell}><GoodsCustomsDescription descriptions={descriptions} lineId={row.line_id} sources={descriptionSources(row)} label={`${index + 1} prekė`} /></td>
          <td style={{ ...cell, minWidth: 240, maxWidth: 320, overflowWrap: 'anywhere' }}>{Object.keys(row.field_provenance || {}).length ? 'Išsaugoti šaltiniai; redaguoti laukai žymimi rankiniais.' : 'Rankinis įrašas — reikalinga originalo peržiūra.'}{row.manual_reason ? <details><summary>Šaltinio pastaba</summary><p style={{ maxWidth: 320, whiteSpace: 'normal' }}>{row.manual_reason}</p></details> : null}</td>
          <td style={{ ...cell, whiteSpace: 'nowrap' }}><button type="button" style={button} onClick={() => { setLines(lines.filter((_, i) => i !== index)); changed(); }}>Pašalinti darbo eilutę</button></td></tr>)}</tbody><tfoot style={{ background: '#e5eceb', color: '#202a30', fontWeight: 700 }}><tr>
          <th scope="row" style={{ ...cell, whiteSpace: 'nowrap' }}>Iš viso</th>
          <td style={cell}>{tableTotals.count} eil.</td>
          <td style={{ ...cell, minWidth: 160 }}>{tableTotals.quantity}</td><td style={cell}>—</td>
          <td style={{ ...cell, minWidth: 180 }}>{tableTotals.amount}</td><td style={cell}>—</td>
          <td style={cell}>—</td><td style={cell}>—</td>
          <td style={{ ...cell, minWidth: 160 }}>{tableTotals.net}</td><td style={{ ...cell, minWidth: 160 }}>{tableTotals.gross}</td>
          <td style={cell}>—</td>
          <td style={{ ...cell, minWidth: 240, maxWidth: 320 }}>Rodomų darbo eilučių suma. Trūkstami duomenys — TODO.</td><td style={cell}></td>
        </tr></tfoot></table></div>
      <button type="button" style={{ ...button, marginTop: 10 }} disabled={!invoices.length || lines.length >= 200} onClick={() => { setLines([...lines, newGoodsLine(invoices[0].logical_id, () => crypto.randomUUID())]); changed(); }}>Pridėti prekės eilutę</button>
      <h4>Prekių pakuotės ir deklaravimo sąlygos</h4>
      <p>Pakuotės žymą pakartokite kitai prekei tik jei tai ta pati fizinė pakuotė ar aiškiai apibrėžtas jų rinkinys. Išorinės ir vidinės pakuotės neskaičiuojamos kartu. Nežinomo skaičiaus ar pakuotės tipo nespėkite.</p>
      {lines.map((row, index) => <details key={`packages:${row.line_id}`} style={{ border: '1px solid #94a3b8', padding: 10, margin: '8px 0' }}>
        <summary>{index + 1} prekė · {row.description || 'Aprašymas neįrašytas'} · {row.packages?.length ? `${row.packages.length} pakuočių įrašų` : 'Pakuotės TODO'}</summary>
        {row.packages?.map((item, packageIndex) => <div key={packageIndex} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0', borderBottom: '1px solid #c3ccd2', paddingBottom: 10 }}>
          {Object.entries({ package_id: 'Pakuotės žyma / bendras ID', type_code: 'Pakuotės tipas arba kodas', count: 'Pakuočių skaičius', marks: 'Ženklinimas', parent_package_id: 'Išorinės pakuotės ID (jei yra)' }).map(([name, label]) => <label key={name}>{label}{name === 'type_code' ? <GoodsPackagePicker label={`${index + 1} prekė, ${packageIndex + 1} pakuotė: ${label}`} value={item[name] ?? ''} disabled={locked} onChange={value => changePackage(index, packageIndex, name, value)} /> : <input aria-label={`${index + 1} prekė, ${packageIndex + 1} pakuotė: ${label}`} value={item[name] ?? ''} onChange={e => changePackage(index, packageIndex, name, e.target.value)} style={{ ...field, display: 'block', width: name === 'count' ? 100 : 210 }} />}</label>)}
          <button type="button" style={button} onClick={() => changeLine(index, 'packages', row.packages.length === 1 ? null : row.packages.filter((_, i) => i !== packageIndex))}>Pašalinti pakuotės ryšį</button>
        </div>)}
        <button type="button" style={button} disabled={(row.packages?.length || 0) >= 200} onClick={() => changeLine(index, 'packages', [...(row.packages || []), { package_id: crypto.randomUUID(), type_code: '', count: '', marks: null, parent_package_id: null }])}>Pridėti pakuotės ryšį</button>
        <p>Žinomos deklaravimo sąlygos grupavimui. Tuščios reikšmės lieka TODO; jų nepildo kitos prekės duomenys.</p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>{Object.entries(conditionLabels).map(([name, label]) => <label key={name}>{label}<PreparationCodePicker bindingKey={name} label={`${index + 1} prekė: ${label}`} value={row.conditions?.[name]??''} disabled={locked} context={{declaration_type:'EX',additional_declaration_type:row.conditions?.additional_declaration_type||'',requested_procedure:row.conditions?.procedure||'',previous_procedure:row.conditions?.previous_procedure||''}} onChange={value=>changeCondition(index,name,value)} /></label>)}</div>
        {row.conditions && Object.keys(row.conditions).some(name => !(name in conditionLabels)) ? <p>Yra papildomų anksčiau išsaugotų sąlygų; jos išlaikomos.</p> : null}
      </details>)}
      <h4>Sąskaitose nurodytos prekių sumos</h4><p>Perrašykite sumą iš sąskaitos. Sistema jos nesukuria iš jūsų eilučių; transportas, mokesčiai ir nuolaidos nepriskiriami automatiškai.</p>
      {totals.map((total, index) => <div key={index} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>{invoiceSelect(total.logical_document_id, value => changeTotal(index, 'logical_document_id', value))}
        <GoodsCurrencyPicker label={`${index + 1} sąskaitos valiuta`} value={total.currency} disabled={locked} onChange={value => changeTotal(index, 'currency', value)} />
        <input aria-label={`${index + 1} sąskaitos prekių suma`} placeholder="Prekių suma" value={total.goods_total} onChange={e => changeTotal(index, 'goods_total', e.target.value)} style={field} />
        <button type="button" style={button} onClick={() => { setTotals(totals.filter((_, i) => i !== index)); changed(); }}>Pašalinti sumą</button></div>)}
      <button type="button" style={button} disabled={!invoices.length || totals.length >= 200} onClick={() => { setTotals([...totals, { logical_document_id: invoices[0].logical_id, currency: '', goods_total: '', field_provenance: null, manual_reason: null }]); changed(); }}>Pridėti sąskaitos sumą</button>
      <h4>Grupavimas</h4><p>Pasirinkite tik vienodos valiutos, vienetų, kilmės, kodo ir patikrintų deklaravimo sąlygų prekes. Originalios eilutės išlieka. Grupė nepakeičia galutinio muitinės taisyklių patvirtinimo.</p>
      {groups.map((group, index) => <div key={group.group_id} style={{ padding: 10, border: '1px solid #94a3b8', marginBottom: 8 }}><strong>{index + 1} grupė</strong> · prekės {group.line_ids.map(id => lines.findIndex(row => row.line_id === id) + 1 || 'pašalinta').join(', ')}<p>{group.reason}</p><GoodsCustomsDescription descriptions={descriptions} lineIds={group.line_ids} sources={group.line_ids.flatMap(id=>lines.filter(line=>line.line_id===id).flatMap(descriptionSources))} label={`${index + 1} grupė`} /><button type="button" style={button} onClick={() => { setGroups(groups.filter(item => item.group_id !== group.group_id)); changed(); }}>Pašalinti tik grupavimą</button></div>)}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>{lines.map((row, index) => <label key={row.line_id}><input type="checkbox" checked={selectedMembers.includes(row.line_id)} disabled={groups.some(group => group.line_ids.includes(row.line_id))} onChange={e => { setSelectedMembers(e.target.checked ? [...selectedMembers, row.line_id] : selectedMembers.filter(id => id !== row.line_id)); setGroupReviewed(false); }} /> {index + 1}. {row.description || 'Prekė'}</label>)}</div>
      <label style={{ display: 'block', marginTop: 10 }}>Grupavimo pagrindimas<textarea value={groupReason} onChange={e => { setGroupReason(e.target.value); setGroupReviewed(false); }} maxLength={1000} style={{ ...field, display: 'block', width: '100%', minHeight: 50 }} /></label>
      <label style={{ display: 'block', margin: '10px 0' }}><input type="checkbox" checked={groupReviewed} onChange={e => setGroupReviewed(e.target.checked)} /> Patikrinau pasirinktų prekių aprašymų ir deklaravimo sąlygų suderinamumą.</label>
      <button type="button" style={button} disabled={!selectedMembers.length || !groupReviewed || groups.length >= 200} onClick={addGroup}>Sudaryti darbo grupę</button>
      <label style={{ display: 'block', marginTop: 16 }}>Peržiūros ir rankinių įrašų paaiškinimas<textarea value={reason} onChange={e => { setReason(e.target.value); setReviewed(false); }} maxLength={1000} style={{ ...field, display: 'block', width: '100%', minHeight: 64 }} /></label>
      <label style={{ display: 'block', margin: '12px 0' }}><input type="checkbox" checked={reviewed} onChange={e => setReviewed(e.target.checked)} /> Patikrinau originalus, eilutes ir sąskaitų sumas. Naujiems ar taisytiems rankiniams įrašams taikomas aukščiau įrašytas paaiškinimas.</label>
    </fieldset>
    <button type="button" style={button} disabled={wrongDraft || busy || descriptions.lockGoods || (!pendingState && (contextStale || !state?.can_edit || !reviewed))} onClick={save}>{pendingState ? 'P.2. Pakartoti tą pačią užklausą' : 'P.2. Išsaugoti ir sutikrinti darbo registrą'}</button>
    {state?.report ? <section aria-label="Serverio skaičiavimo rezultatas"><h4>Serverio sutikrinimas {dirty ? '(išsaugotos versijos; yra naujų pataisymų)' : ''}</h4>
      <p>{state.source_current && !contextStale ? 'Šaltiniai aktualūs paskutinės patikros metu.' : 'Šaltiniai pasikeitę — ankstesnio skaičiavimo nepatvirtinkite.'} {state.report.arithmetic_consistent ? 'Aritmetinių neatitikimų nerasta.' : 'Yra neatitikimų arba trūkstamų duomenų.'}</p>
      <table style={{ borderCollapse: 'collapse' }}><thead><tr>{['Sąskaita', 'Valiuta', 'Eilučių suma', 'Sąskaitos suma', 'Skirtumas', 'Būsena'].map(label => <th key={label} style={cell}>{label}</th>)}</tr></thead><tbody>{state.report.invoice_reconciliation?.map(row => <tr key={`${row.invoice_id}:${row.currency}`}>
        {[invoices.find(invoice => invoice.logical_id === row.invoice_id)?.document_number || row.invoice_id, row.currency, row.line_amount_sum ?? 'TODO', row.goods_total ?? 'TODO', row.difference ?? 'TODO', row.status === 'exact' ? 'Sutampa' : 'Patikrinti'].map((value, i) => <td key={i} style={cell}>{value}</td>)}</tr>)}</tbody></table>
      <p>Neto svoris: {state.report.net_weight_complete ? `${state.report.net_weight_kg} kg` : 'Ne visose eilutėse nurodytas svoris — TODO'}.</p>
      {summary(state.report)}
      {state.report.groups?.map((group, index) => <div key={group.group_id} style={{ padding: 10, border: '1px solid #94a3b8', marginTop: 8 }}><strong>{index + 1} grupės suvestinė</strong><p>Kodas {group.hs_code} · kilmė {group.origin} · suma {group.line_amount_sum} {group.currency} · kiekis {group.quantity_sum ?? 'TODO'} {group.unit}.</p>{summary(group)}</div>)}
      {state.report.warnings?.some(warning => warning.code !== 'quantity_price_differs_from_line_amount') ? <div role="alert"><p>Patikrinti: {state.report.warnings.filter(warning => warning.code !== 'quantity_price_differs_from_line_amount').length} neatitikimų.</p><ul>{state.report.warnings.filter(warning => warning.code !== 'quantity_price_differs_from_line_amount').map((warning, index) => <li key={index}>
        {warningLabels[warning.code] || 'Neužbaigta duomenų patikra'}{warning.line_id ? ` · eilutė ${state.lines.findIndex(line => line.line_id === warning.line_id) + 1}` : ''}
        {warning.invoice_id ? ` · sąskaita ${invoices.find(invoice => invoice.logical_id === warning.invoice_id)?.document_number || 'numeris nenustatytas'}` : ''}
        .</li>)}</ul></div> : null}
    </section> : null}
    {state?.history?.length ? <details><summary>Darbo registro istorija ({state.history.length})</summary><ul>{state.history.map(entry => <li key={entry.revision}>Versija {entry.revision} · darbuotojas {entry.actor_id} · {entry.recorded_at} · kvitas {entry.receipt_sha256}</li>)}</ul></details> : null}
  </section>;
}
