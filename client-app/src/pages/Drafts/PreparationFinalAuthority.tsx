import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../auth';
import { preparationGet, preparationPost } from '../../api/orderDrafts';
import { validApprovalPrerequisites } from '../../approvalPrerequisites';
import { buildFinalRequest, checkFinalAuthority, checkFinalAcknowledgement, findFinalAcknowledgement,
  finalRequestPath, retainFinalPending, validFinalActor } from '../../finalAuthorityReview';

const messages: Record<string, string> = {
  authoritative_obligation_inventory_required: 'Reikia patvirtinto pilno taikomų prievolių sąrašo.',
  case_applicability_review_required: 'Reikia įvertinti prievolių taikymą šiai deklaracijai.',
  affirmative_final_approval_writer_unavailable: 'Galutinio parengties patvirtinimo veiksmas dar neprieinamas.',
  business_rule_coverage_incomplete: 'Verslo taisyklių patikra dar neapima visų sąlygų.',
  declaration_conditions_pending: 'Yra nepatikrintų deklaracijos sąlygų.',
  clarifications_require_review: 'Yra neatsakytų arba neperžiūrėtų patikslinimų.',
  declaration_profile_issues: 'Deklaracijos formos patikroje yra klaidų ar neatitikimų.',
  declaration_classifiers_unavailable: 'Patikrai reikalingi žinynai neprieinami.',
};
function errorMessage(error: any) {
  if (error?.status === 401) return 'Seansas nebegalioja. Prisijunkite iš naujo.';
  if (error?.status === 403) return 'Šios bylos arba vardinės teisės veiksmas neleidžiamas.';
  if (error?.status === 409) return 'Teisė, šaltiniai arba deklaracijos versija pasikeitė. Atnaujinkite peržiūrą.';
  if ([422, 423].includes(error?.status)) return 'Prašymas arba šaltinių patikra atmesti. Atnaujinkite peržiūrą ir patikrinkite duomenis.';
  return 'Atsakymo patikrinti nepavyko. Atnaujinkite būseną.';
}
const acknowledgementMessage = (kind: string) => kind === 'approval_blocked'
  ? 'Peržiūros prašymas užregistruotas. Deklaracija nepatvirtinta; likusios kliūtys tebegalioja.'
  : kind === 'grant' ? 'Vardinės teisės suteikimas užregistruotas. Tai nėra deklaracijos patvirtinimas.'
  : 'Vardinės teisės atšaukimas užregistruotas.';

export default function PreparationFinalAuthority({ draftId, clientId, draftStatus, artifact, pendingRequests }: any) {
  const { me, loading: authLoading } = useAuth();
  const scope = { draftId, clientId, me };
  const allowedActor = validFinalActor(me, clientId) && draftStatus === 'draft';
  const scopeKey = `${clientId}:${draftId}:${me?.id ?? 'unknown'}`;
  const identity = `${scopeKey}:${draftStatus}:${artifact?.binding_fingerprint ?? 'no-artifact'}:${artifact?.xml_sha256 ?? ''}`;
  const active = useRef(identity); active.current = identity;
  const generation = useRef(0);
  const [loaded, setLoaded] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState<any>(null);
  const [reason, setReason] = useState('');
  const [consent, setConsent] = useState(false);
  const [action, setAction] = useState('');
  const state = loaded?.identity === identity ? loaded.state : null;
  const report = loaded?.identity === identity ? loaded.report : null;
  const projection = state?.approval_prerequisites;
  const bound = !!(projection && artifact && projection.binding_fingerprint === artifact.binding_fingerprint &&
    projection.record_id === artifact.binding?.record_id && projection.dataset_id === artifact.binding?.dataset_id);

  function remember(value: any) {
    if (value) pendingRequests.current.set(scopeKey, value);
    else pendingRequests.current.delete(scopeKey);
    if (active.current === identity) setPending(value);
  }

  async function reload() {
    if (!allowedActor) return;
    const request = ++generation.current;
    setBusy(true); setLoaded(null); setError(''); setConsent(false);
    try {
      const value = checkFinalAuthority(await preparationGet(draftId, 'final_authority'), scope);
      // Receipt acknowledgement is independent of whether its old version is current.
      const waiting = pendingRequests.current.get(scopeKey);
      if (waiting && findFinalAcknowledgement(value, waiting, scope)) {
        remember(null);
        if (active.current === identity) setNotice(acknowledgementMessage(waiting.kind));
      }
      let details = null;
      const p = value.approval_prerequisites;
      if (value.enabled && p && artifact?.binding_fingerprint === p.binding_fingerprint &&
          artifact.binding?.record_id === p.record_id && artifact.binding?.dataset_id === p.dataset_id) {
        const [history, currentReport] = await Promise.all([
          preparationGet(draftId, 'business_assessments'), preparationGet(draftId, 'business_review'),
        ]);
        if (!validApprovalPrerequisites(p, history, currentReport) ||
            history.approval_prerequisites?.fingerprint !== p.fingerprint ||
            !Array.isArray(currentReport.gaps) || currentReport.gaps.some((g: any) =>
              typeof g.reason !== 'string' || g.reason.length > 2000 || !Array.isArray(g.rules) ||
              g.rules.some((r: any) => typeof r !== 'string') ||
              (g.label !== undefined && typeof g.label !== 'string') ||
              (g.classifier_list !== undefined && typeof g.classifier_list !== 'string'))) {
          throw Error('final_review_details_changed');
        }
        details = currentReport;
      }
      if (request === generation.current && active.current === identity) setLoaded({ identity, state: value, report: details });
    } catch (err) {
      if (request === generation.current && active.current === identity) setError(errorMessage(err));
    } finally {
      if (request === generation.current && active.current === identity) setBusy(false);
    }
  }

  useEffect(() => {
    setLoaded(null); setError(''); setNotice(''); setReason(''); setConsent(false); setAction('');
    setPending(pendingRequests.current.get(scopeKey) ?? null);
    if (allowedActor) reload();
    return () => { ++generation.current; };
  }, [identity, allowedActor, me?.role_name, me?.is_active]);

  async function send(waiting: any) {
    const request = ++generation.current;
    setBusy(true); setLoaded(null); setError(''); setNotice('');
    try {
      const value = await preparationPost(draftId, finalRequestPath(waiting.kind), waiting.payload);
      checkFinalAcknowledgement(value, waiting, scope);
      remember(null);
      if (active.current !== identity) return;
      setNotice(acknowledgementMessage(waiting.kind)); setConsent(false); setReason(''); setAction('');
      await reload();
    } catch (err) {
      const keep = retainFinalPending(waiting, err);
      if (keep) remember({ ...waiting, uncertain: true });
      else remember(null);
      if (active.current === identity) {
        setError(keep ? 'Įrašymo baigtis nepatvirtinta. Išsaugotas tas pats prašymas; pakartokite jį arba tikrinkite istoriją.' : errorMessage(err));
        setConsent(false);
      }
    } finally {
      if (active.current === identity && request <= generation.current) setBusy(false);
    }
  }

  function submit() {
    if (!state || busy || pending || !consent || !action || (action === 'approval_blocked' && (!bound || !report))) return;
    try {
      const payload = buildFinalRequest(action, state, scope, reason, consent, crypto.randomUUID());
      const waiting = { kind: action, payload, uncertain: false };
      remember(waiting); send(waiting);
    } catch { setError('Patikrinkite veiksmą, pagrindimą ir aiškų sutikimą.'); }
  }

  const formDisabled = busy || !!pending || !state?.enabled || !allowedActor || state.revision >= 500;
  const hasAction = state?.can_record_request && bound && report;
  useWorkWindowGuard({dirty: !!reason.trim() || consent || !!action, pending: !!pending, busy: busy && !!pending, label: 'Parengimo teisės patvirtinimas'});
  return <section aria-label="Vardinė teisė ir parengimo peržiūra" style={{ borderTop: '1px solid #64748b', marginTop: 18, paddingTop: 12, overflowWrap: 'anywhere' }}>
    <h4>Vardinė teisė ir parengimo peržiūra</h4>
    <p>Čia registruojama konkrečios versijos peržiūra. Galutinis parengties patvirtinimas ir siuntimas muitinei neprieinami.</p>
    {authLoading ? <p role="status">Tikrinama prisijungusi paskyra…</p> : !allowedActor ? <p role="alert">Paskyros ryšio su šia byla patikrinti nepavyko. Veiksmai neprieinami.</p> :
      <p>Prisijungusi paskyra: {me.email}. {state ? state.active_for_actor ? 'Vardinė teisė šiai bylai suteikta.' : 'Aktyvios vardinės teisės šiai bylai nėra.' : ''}</p>}
    {busy ? <p role="status">Tikrinama teisė ir peržiūros būsena…</p> : null}
    {notice ? <p role="status">{notice}</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {pending ? <p role="status">Yra nepatvirtintos baigties prašymas. Nauji veiksmai užrakinti. Šis prašymas saugomas iki kvito gavimo, kol šis puslapis lieka atidarytas.</p> : null}
    <button type="button" disabled={busy || !allowedActor} onClick={reload}>Atnaujinti teisę ir peržiūrą</button>
    {pending ? <button type="button" disabled={busy || !allowedActor} onClick={() => send(pending)}>Pakartoti išsaugotą prašymą</button> : null}
    {state && !state.enabled ? <p role="status">Teisių ir peržiūros funkcija išjungta. Šiame režime teisių istorija negrąžinama.</p> : null}
    {state?.projection_issue === 'final_review_not_current' || (projection && !bound) ?
      <p role="alert">Peržiūros versija pasenusi arba šaltiniai nebeaktualūs. Atnaujinkite šaltinius ir deklaracijos peržiūros įrodymus.</p> : null}
    {projection ? <div><h5>Likę parengimo ribojimai</h5><ul>
      {[...projection.hard_blockers, ...projection.prerequisites, 'affirmative_final_approval_writer_unavailable'].map((code: string) =>
        <li key={code}>{messages[code] || 'Yra papildoma neišspręsta patikra.'}<details><summary>Patikros žymuo</summary>{code}</details></li>)}
    </ul></div> : null}
    {report?.gaps?.length ? <details><summary>Konkrečios neužbaigtos patikros ({report.gaps.length})</summary><ul>
      {report.gaps.map((gap: any) => <li key={gap.gap_id}>{gap.label || gap.classifier_list || 'Neužbaigta sąlyga'} · {gap.rules.join(', ')}: {gap.reason}</li>)}
    </ul></details> : null}
    {state?.events.length ? <details><summary>Teisių ir peržiūrų istorija ({state.events.length})</summary><ol>
      {state.events.map((item: any) => { const r = item.receipt; return <li key={r.request_id}>
        {r.kind === 'grant' ? 'Teisė suteikta' : r.kind === 'revoke' ? 'Teisė atšaukta' : 'Peržiūra užregistruota, deklaracija nepatvirtinta'}.
        {r.kind === 'approval_blocked' ? <strong> {item.historical_request_current ? 'Peržiūrėta ši versija; kliūtys liko.' : 'Istorinė arba pasenusi peržiūra.'}</strong> : null}
        <div>{r.recorded_at} · atlikęs naudotojas {r.actor_id} · paskyra {r.target_user_id}.</div>
        <p>Pagrindimas: {r.request.reason}</p>
      </li>; })}
    </ol></details> : null}
    {state?.enabled ? <>
      {me?.role_name === 'admin' ? <p>Galima aiškiai paskirti tik prisijungusią paskyrą. Kitų darbuotojų saugaus pasirinkimo šiame lange nėra.</p> : null}
      <fieldset disabled={formDisabled} style={{ minWidth: 0 }}><legend>Aiškiai užregistruoti veiksmą</legend>
        <label>Veiksmas <select value={action} onChange={e => { setAction(e.target.value); setConsent(false); }}>
          <option value="">Pasirinkite veiksmą</option>
          {me?.role_name === 'admin' && !state.active_for_actor ? <option value="grant">Paskirti vardinę teisę savo paskyrai</option> : null}
          {me?.role_name === 'admin' && state.active_for_actor ? <option value="revoke">Atšaukti savo vardinę teisę</option> : null}
          {hasAction ? <option value="approval_blocked">Užregistruoti šios versijos peržiūrą</option> : null}
        </select></label>
        <label style={{ display: 'block' }}>Veiksmo pagrindimas <textarea value={reason} maxLength={1000} onChange={e => { setReason(e.target.value); setConsent(false); }} /></label>
        <label><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} />
          Patvirtinu pasirinktą veiksmą ir jo pagrindimą{action === 'approval_blocked' ? '; peržiūrėjau šią deklaracijos versiją ir likusias kliūtis' : ''}.</label>
        <div><button type="button" disabled={!action || !consent || reason.trim().length < 3} onClick={submit}>Užregistruoti pasirinktą veiksmą</button></div>
      </fieldset>
    </> : null}
  </section>;
}
