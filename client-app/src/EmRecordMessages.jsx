import React, {useEffect, useState} from 'react';
import {api} from './api';
import EmArchiveOriginal from './EmArchiveOriginal';

const positiveId = value => Number.isSafeInteger(value) && value > 0;
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const directionLabel = value => value === 'inbound' || value === 'incoming' ? 'Gautas' : value === 'outbound' || value === 'outgoing' ? 'Išsiųstas' : value;
function displayTime(value, label) {
  return <time dateTime={value} title={value} aria-label={`${label} (UTC): ${value}`}>
    {new Date(value).toLocaleString('lt-LT')}<span className="em-sr-only"> · UTC: {value}</span>
  </time>;
}
const invalid = () => { throw new Error('INVALID_ARCHIVE_RESPONSE'); };
function text(value, limit, nullable = false) {
  if (nullable && value === null) return value;
  if (typeof value !== 'string' || value.length > limit || (!nullable && !value.trim())) invalid();
  return value;
}
function timestamp(value, nullable = false) {
  if (nullable && value === null) return null;
  if (typeof value !== 'string' || value.length > 64) invalid();
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,9})?(Z|[+-]\d{2}:\d{2})?$/.exec(value);
  if (!match) invalid();
  const [year, month, day, hour, minute, second] = match.slice(1, 7).map(Number);
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  if (year < 1 || month < 1 || month > 12 || day < 1 || day > days[month - 1] || hour > 23 || minute > 59 || second > 59) invalid();
  if (match[7] && match[7] !== 'Z' && (Number(match[7].slice(1, 3)) > 23 || Number(match[7].slice(4)) > 59)) invalid();
  const parsed = new Date(match[7] ? value : value + 'Z');
  if (!Number.isFinite(parsed.getTime())) invalid();
  return parsed.toISOString();
}
function summary(value, budget) {
  if (value === null) return null;
  if (!object(value)) invalid();
  function visit(node, depth) {
    if (depth > 12 || --budget.nodes < 0) invalid();
    if (node === null || typeof node === 'boolean') return;
    if (typeof node === 'string') { budget.characters -= node.length; if (budget.characters < 0) invalid(); return; }
    if (typeof node === 'number') { if (!Number.isFinite(node)) invalid(); return; }
    if (typeof node !== 'object') invalid();
    for (const [key, child] of Object.entries(node)) {
      budget.characters -= key.length;
      if (budget.characters < 0) invalid();
      visit(child, depth + 1);
    }
  }
  visit(value, 0);
  return JSON.stringify(value, null, 2);
}
function messages(value) {
  if (!Array.isArray(value) || value.length > 1000) invalid();
  const seen = new Set(), budget = {nodes: 50000, characters: 1000000};
  return value.map(row => {
    if (!object(row) || !positiveId(row.id) || seen.has(row.id)) invalid();
    seen.add(row.id);
    // Storage keys are metadata only: never turn them into a URL or request.
    text(row.storage_key, 4096, true);
    return {id: row.id, direction: text(row.direction, 64), messageType: text(row.message_type, 128),
      createdAt: timestamp(row.created_at), receivedAt: timestamp(row.received_at, true),
      rawHash: text(row.raw_hash, 256, true), summary: summary(row.summary_json, budget),
      transportSource: row.summary_json?.original_source === 'transport_copy'
        && row.summary_json?.provenance === 'verified_stored_transport_copy_TEST'
        && object(row.summary_json?.verified_source) ? row.summary_json.verified_source : null};
  });
}

function isVerifiedTransportCopy(row, receipts, recordId, clientId, actorId) {
  const source = row?.transportSource;
  if (!source || source.source_kind !== 'transport_copy' || source.environment !== 'TEST' || source.record_id !== recordId
    || !positiveId(source.submission_id) || !positiveId(source.source_message_id)
    || !Array.isArray(receipts) || receipts.length > 1000) return false;
  return receipts.some(receipt => object(receipt) && receipt.client_id === clientId && receipt.actor_user_id === actorId
    && receipt.record_id === recordId && receipt.submission_id === source.submission_id
    && receipt.source_message_id === source.source_message_id && receipt.archive_message_id === row.id
    && typeof receipt.sha256 === 'string' && /^[a-f0-9]{64}$/.test(receipt.sha256) && receipt.sha256 === row.rawHash
    && receipt.environment === 'TEST' && receipt.provenance === 'server_bound_transport_copy');
}

const box = {background: '#fff', color: '#172b43', border: '1px solid #ccd7e2', borderRadius: 6, padding: 12};
const button = {background: '#f2f6fa', color: '#172b43', border: '1px solid #b9c9da', borderRadius: 4, padding: '8px 10px', cursor: 'pointer', textAlign: 'left', width: '100%'};

export default function EmRecordMessages({recordId, session, verifiedTransportCopies = []}) {
  const clientId = session?.client_id, actorId = session?.id;
  const valid = positiveId(recordId) && positiveId(clientId) && positiveId(actorId);
  const [state, setState] = useState(null);
  const matches = value => value?.recordId === recordId && value.clientId === clientId && value.actorId === actorId;
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const binding = {recordId, clientId, actorId};
    setState({...binding, status: 'loading', rows: [], selectedId: null});
    if (valid) {
      (async () => {
        try {
          const record = await api('/api/records/' + recordId, {signal: controller.signal});
          if (!active || controller.signal.aborted) return;
          if (!object(record) || record.id !== recordId || record.client_id !== clientId || record.record_type !== 'EX') invalid();
          const response = await api('/api/records/' + recordId + '/messages', {signal: controller.signal});
          if (!active || controller.signal.aborted) return;
          const rows = messages(response);
          setState({...binding, status: 'ready', rows, selectedId: rows[0]?.id ?? null});
        } catch {
          if (active && !controller.signal.aborted) setState({...binding, status: 'error', rows: [], selectedId: null});
        }
      })();
    }
    return () => { active = false; controller.abort(); };
  }, [recordId, clientId, actorId, valid]);
  // Hide the previous selection during render, before effect cleanup runs.
  const current = valid && matches(state) ? state : null;
  const selected = current?.status === 'ready' ? current.rows.find(row => row.id === current.selectedId) : null;
  return <section className="em-record-messages" aria-label="Deklaracijos archyvo pranešimai" style={box}>
    <h3>Deklaracijos archyvo pranešimai</h3>
    <p>Šaltinis: deklaracijos pranešimų archyvas. Čia rodomos išsaugotos pranešimų suvestinės.</p>
    {!valid ? <p>Pasirinkite savo įmonės EX deklaraciją.</p> : !current || current.status === 'loading' ? <p role="status">Įkeliami archyvo pranešimai…</p> :
      current.status === 'error' ? <p role="alert">Pranešimų nepavyko patikimai įkelti. Pasirinkite deklaraciją iš naujo.</p> :
      current.rows.length === 0 ? <p>Deklaracijos archyvo pranešimų nėra.</p> :
      <div style={{display: 'flex', flexWrap: 'wrap', gap: 16}}>
        <ul aria-label="Archyvo pranešimų sąrašas" style={{listStyle: 'none', margin: 0, padding: 0, flex: '1 1 240px', maxHeight: 420, overflow: 'auto'}}>
          {current.rows.map(row => <li key={row.id} style={{marginBottom: 6}}><button type="button" aria-pressed={row.id === current.selectedId}
            style={{...button, background: row.id === current.selectedId ? '#deecfa' : button.background}}
            onClick={() => setState(previous => matches(previous) && previous.status === 'ready' ? {...previous, selectedId: row.id} : previous)}>
            #{row.id} · {row.messageType} · {directionLabel(row.direction)}<br/><small>{row.receivedAt ? 'Gauta' : 'Sukurta'} (vietos laiku): {displayTime(row.receivedAt || row.createdAt, row.receivedAt ? 'Gauta' : 'Sukurta')}</small>
          </button></li>)}
        </ul>
        {selected && <article aria-label="Pasirinkto archyvo pranešimo suvestinė" style={{...box, flex: '2 1 320px', minWidth: 0}}>
          <h4>Pranešimas #{selected.id} · {selected.messageType}</h4>
          {isVerifiedTransportCopy(selected, verifiedTransportCopies, recordId, clientId, actorId)
            && <p>To paties transporto atsakymo archyvo kopija · TEST</p>}
          <p>Kryptis: {directionLabel(selected.direction)}</p><p>Sukurta (vietos laiku): {displayTime(selected.createdAt, 'Sukurta')}</p>
          {selected.receivedAt && <p>Gauta (vietos laiku): {displayTime(selected.receivedAt, 'Gauta')}</p>}
          {selected.rawHash && <p style={{overflowWrap: 'anywhere'}}>Originalo kontrolinė suma: {selected.rawHash}</p>}
          {selected.transportSource ? (!isVerifiedTransportCopy(selected, verifiedTransportCopies, recordId, clientId, actorId) && <p>Archyvo kopijos ryšys dar tikrinamas.</p>) : selected.summary === null ? <p>Išsaugotos suvestinės nėra.</p> : <pre style={{whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxHeight: 360, overflow: 'auto'}}>{selected.summary}</pre>}
          <EmArchiveOriginal key={[actorId,clientId,recordId,selected.id].join(':')} recordId={recordId} messageId={selected.id} session={session} expectedHash={selected.rawHash?.toLowerCase()}/>
        </article>}
      </div>}
    <p>Originalas rodomas tik patvirtinus tos pačios deklaracijos failo susiejimą, kontrolinę sumą ir saugumo patikrą. Neužregistruotiems originalams — TODO.</p>
  </section>;
}
