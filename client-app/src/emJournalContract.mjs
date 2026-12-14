const positive = x => Number.isSafeInteger(x) && x > 0;
const object = x => !!x && typeof x === 'object' && !Array.isArray(x);
const fail = () => { throw new Error('Žurnalo atsakymo ryšys arba struktūra nepatvirtinti.'); };
const dateOrNull = x => x === null || (typeof x === 'string' && Number.isFinite(Date.parse(x)));
export function readingState(value) {
  if (!object(value) || Object.keys(value).sort().join(',')!=='is_read,revision' ||
      typeof value.is_read!=='boolean' || !Number.isSafeInteger(value.revision) ||
      value.revision<0 || value.revision>2147483647 || (value.revision===0&&value.is_read)) fail();
  return value;
}
export function readingReceipt(value,session,rid,sid,msg,previous,wanted) {
  scope(value,session);
  if(value.record_id!==rid||value.submission_id!==sid||value.message_id!==msg.id||
     value.sha256!==msg.sha256||value.revision!==previous+1||value.is_read!==wanted) fail();
  return readingState({is_read:value.is_read,revision:value.revision});
}
function scope(value, session) {
  if (!object(value) || !positive(session?.id) || !positive(session?.client_id) ||
      value.client_id !== session.client_id || value.actor_user_id !== session.id) fail();
}
function transport(t) {
  if (!object(t) || !['absent','coherent','unverified'].includes(t.binding) ||
      !['no_transport','stored_transport_columns','committed_manual_checkpoint_and_attempt'].includes(t.source)) fail();
  if (t.submission_id === null) {
    if (t.record_submission_id !== null || t.dataset_id !== null || t.status !== null ||
        t.delivery !== null || t.binding !== 'absent' || t.source !== 'no_transport') fail();
  } else if (![t.submission_id,t.record_submission_id,t.dataset_id].every(positive) ||
      typeof t.status !== 'string' || !t.status || t.status.length > 100 ||
      ![null,'UNKNOWN','REPOSITORY_ACKNOWLEDGED','PROVEN_NOT_SENT'].includes(t.delivery) ||
      (t.delivery !== null && t.binding !== 'coherent')) fail();
}
function message(m, sid) {
  if (!object(m) || !positive(m.id) || m.submission_id !== sid ||
      !['inbound','outbound'].includes(m.direction) || !dateOrNull(m.created_at) ||
      !(m.message_type === null || typeof m.message_type === 'string') ||
      !(m.sha256 === null || /^[a-f0-9]{64}$/.test(m.sha256)) ||
      !(m.size_bytes === null || Number.isSafeInteger(m.size_bytes) && m.size_bytes >= 0)) fail();
}
export function journalList(value, session, expectedReading='all',expectedWindow='first') {
  scope(value,session);
  if(!['all','unread','read'].includes(expectedReading)||value.reading!==expectedReading) fail();
  if(!['first','last'].includes(expectedWindow)||value.record_window!==expectedWindow)fail();
  if (!Array.isArray(value.items) || value.items.length > 100 ||
      !Number.isSafeInteger(value.total) || value.total < value.items.length ||
      !Number.isSafeInteger(value.offset) || value.offset < 0 ||
      !Number.isSafeInteger(value.limit) || value.limit < 1 || value.limit > 100) fail();
  const ids = new Set();
  for (const r of value.items) {
    if (!object(r) || !positive(r.id) || ids.has(r.id) || r.client_id !== session.client_id ||
        r.record_type !== 'EX' || typeof r.process_status !== 'string' ||
        !dateOrNull(r.created_at) || !dateOrNull(r.updated_at)) fail();
    for (const key of ['lrn','mrn','consignor','consignee','declarant','customs_office_code'])
      if (!(r[key] === null || r[key] === undefined || typeof r[key] === 'string')) fail();
    if(r.carrier!==undefined||r.carrier_source!==undefined){
      if(![null,'record_snapshot','schema_unavailable'].includes(r.carrier_source)||r.carrier_source===null||
        !(r.carrier===null||typeof r.carrier==='string'&&r.carrier.length<=500)||
        (r.carrier_source==='schema_unavailable'&&r.carrier!==null))fail();
    }
    ids.add(r.id); transport(r.transport);
    const m=r.response;
    if (!object(m) || !dateOrNull(m.created_at)) fail();
    if (m.id === null) {
      if (m.source !== 'no_bound_response' || m.message_type !== null || m.created_at !== null) fail();
    } else if (!positive(m.id) || r.transport.submission_id === null ||
        m.source !== 'order_submission_messages' || !(m.message_type === null || typeof m.message_type === 'string')) fail();
    if(m.id!==null) readingState(m.reading);
    if(expectedReading!=='all'&&(m.id===null||m.reading.is_read!==(expectedReading==='read'))) fail();
  }
  return value;
}
export function journalHistory(value,session,rid) {
  scope(value,session);
  if (value.record_id !== rid || !Array.isArray(value.items) || value.items.length > 128) fail();
  const ids=new Set(), mids=new Set();
  for (const t of value.items) {
    transport(t);
    if (!positive(t.submission_id) || ids.has(t.submission_id) || !Array.isArray(t.messages) ||
        mids.size+t.messages.length>1000) fail();
    ids.add(t.submission_id);
    for (const m of t.messages) {
      message(m,t.submission_id);
      readingState(m.reading);
      if (mids.has(m.id)) fail();
      mids.add(m.id);
    }
  }
  return value;
}
export function journalContent(value,session,rid,sid,selected) {
  scope(value,session); message(value,sid);
  if (value.record_id !== rid || value.id !== selected.id ||
      value.sha256 !== selected.sha256 || value.size_bytes !== selected.size_bytes ||
      typeof value.payload_text !== 'string') fail();
  return value;
}
export function transportLabel(t) {
  if (t.delivery === 'UNKNOWN') return 'Pristatymas neaiškus — nekartoti';
  if (t.delivery === 'REPOSITORY_ACKNOWLEDGED') return 'Užfiksuotas saugyklos gavimo patvirtinimas';
  if (t.delivery === 'PROVEN_NOT_SENT') return 'Užfiksuota: neišsiųsta';
  return ({queued:'Laukia eilėje',sending:'Siunčiama',submitted:'Užfiksuotas pateikimas',
    awaiting_response:'Laukiama atsakymo',failed:'Transporto klaida',draft:'Siuntimo ruošinys'})[t.status]
    || (t.status ? 'Transporto būsena: '+t.status : 'Siuntimo duomenų nėra');
}
export const processLabel = r => r.process_status ? 'Proceso įrašas: '+r.process_status : 'Proceso būsena nežinoma';
export const responseLabel = r => r.response.id === null ? 'Susieto atsakymo nėra'
  : r.response.message_type ? 'Gautas '+r.response.message_type : 'Gautas pranešimas, tipas nežinomas';
export const sourceLabel = t => ({no_transport:'siuntimo nėra',stored_transport_columns:'saugomas siuntimo įrašas',
  committed_manual_checkpoint_and_attempt:'patvarus gavimo kvitas ir bandymas'})[t.source]||'šaltinis nepatvirtintas';
