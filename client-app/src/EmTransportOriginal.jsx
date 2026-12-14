import React, {useEffect, useRef, useState} from 'react';
import {api} from './api';
import EmArchiveOriginal from './EmArchiveOriginal';

const positiveId = value => Number.isSafeInteger(value) && value > 0;
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
function verifiedReceipt(value, binding) {
  if (!value || typeof value !== 'object' || Array.isArray(value)
    || value.record_id !== binding.recordId || value.submission_id !== binding.submissionId
    || value.source_message_id !== binding.messageId || !positiveId(value.archive_message_id)
    || !hash(value.sha256) || value.environment !== 'TEST' || value.provenance !== 'server_bound_transport_copy'
    || (value.client_id !== undefined && value.client_id !== binding.clientId)
    || (value.actor_user_id !== undefined && value.actor_user_id !== binding.actorId)) {
    throw new Error('INVALID_TRANSPORT_ARCHIVE_RECEIPT');
  }
  return {record_id: value.record_id, submission_id: value.submission_id, source_message_id: value.source_message_id,
    archive_message_id: value.archive_message_id, sha256: value.sha256, environment: value.environment,
    provenance: value.provenance, client_id: binding.clientId, actor_user_id: binding.actorId};
}

const buttonStyle = {background: '#eef4fa', color: '#17324f', border: '1px solid #b8c9db', borderRadius: 4, padding: '7px 12px', cursor: 'pointer'};

export default function EmTransportOriginal({recordId, submissionId, messageId, direction, session, onLinked}) {
  const clientId = session?.client_id, actorId = session?.id;
  const valid = direction === 'inbound' && [recordId, submissionId, messageId, clientId, actorId].every(positiveId);
  const scope = valid ? JSON.stringify([recordId, submissionId, messageId, clientId, actorId, direction]) : 'invalid';
  const latestScope = useRef(scope);
  latestScope.current = scope;
  const callback = useRef(onLinked);
  callback.current = onLinked;
  const operation = useRef({generation: 0, controller: null, busy: false});
  const [state, setState] = useState(null);
  const cancel = () => {
    operation.current.generation++;
    operation.current.controller?.abort();
    operation.current.controller = null;
    operation.current.busy = false;
  };
  const request = async (write = false) => {
    if (!valid || latestScope.current !== scope || operation.current.busy) return;
    if (write && (state?.scope !== scope || state.status !== 'missing')) return;
    cancel();
    const controller = new AbortController(), generation = operation.current.generation;
    operation.current.controller = controller;
    operation.current.busy = true;
    const current = () => !controller.signal.aborted && latestScope.current === scope && operation.current.generation === generation;
    setState({scope, status: write ? 'linking' : 'loading'});
    try {
      const path = '/api/v1/admin/em_journal/' + recordId + '/submissions/' + submissionId + '/messages/' + messageId + '/archive_original';
      const response = await api(path, write ? {method: 'POST', signal: controller.signal} : {signal: controller.signal});
      if (!current()) return;
      const receipt = verifiedReceipt(response, {recordId, submissionId, messageId, clientId, actorId});
      setState({scope, status: 'linked', receipt});
      // The optional parent notification never triggers another write.
      if (typeof callback.current === 'function') {
        try { callback.current(receipt); } catch { /* The verified reader remains available. */ }
      }
    } catch (error) {
      if (!current()) return;
      if (!write && error?.status === 404) setState({scope, status: 'missing'});
      else setState({scope, status: 'error', error: write
        ? 'Susiejimo baigtis nepatvirtinta. Patikrinkite susiejimo būseną prieš kartodami veiksmą.'
        : 'Archyvo kopijos susiejimo nepavyko patikimai patvirtinti. Pakartokite būsenos patikrą.'});
    } finally {
      if (current()) operation.current.busy = false;
    }
  };
  useEffect(() => {
    setState(null);
    if (valid) request();
    return cancel;
  }, [scope]);

  const shown = valid && state?.scope === scope ? state : null;
  if (!valid) return null;
  return <section className="em-transport-original" aria-label="Transporto atsakymo archyvo originalas" style={{marginTop: 12, padding: 12, background: '#fff', color: '#172b43', border: '1px solid #ccd7e2'}}>
    {(!shown || shown.status === 'loading') && <p role="status">Tikrinamas originalo susiejimas…</p>}
    {shown?.status === 'missing' && <div>
      <p>Šio transporto atsakymo patikrinta archyvo kopija dar nesusieta.</p>
      <button type="button" style={buttonStyle} onClick={() => request(true)}>Patikrinti ir susieti originalą</button>
    </div>}
    {shown?.status === 'linking' && <p role="status">Tikrinamas ir susiejamas originalas…</p>}
    {shown?.status === 'error' && <div><p role="alert">{shown.error}</p>
      <button type="button" style={buttonStyle} onClick={() => request()}>Patikrinti susiejimo būseną</button></div>}
    {shown?.status === 'linked' && <div>
      <p><strong>Patikrinta archyvo kopija · TEST</strong></p>
      <p>To paties transporto atsakymo archyvo kopija. Tai nėra naujas muitinės atsakymas ar deklaracijos priėmimo patvirtinimas.</p>
      <EmArchiveOriginal key={scope + ':' + shown.receipt.archive_message_id} recordId={recordId}
        messageId={shown.receipt.archive_message_id} session={session} expectedHash={shown.receipt.sha256}/>
    </div>}
  </section>;
}
