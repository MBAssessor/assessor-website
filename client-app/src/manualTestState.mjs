const sha = /^[0-9a-f]{64}$/;
const positive = value => Number.isSafeInteger(value) && value > 0;
const blocks = {
  BAP_MANUAL_RETRY_NOT_PROVEN_NOT_SENT:'Ankstesnis bandymas nėra patikimai įrodytas kaip neišsiųstas.',
  BAP_MANUAL_HISTORY_REVIEW_REQUIRED:'Bandymų istorijai reikia atskiros peržiūros.',
  BAP_MANUAL_CHAIN_INVALID:'Bandymų grandinės duomenys nesutampa.',
  BAP_MANUAL_ATTEMPT_SUPERSEDED:'Pasirinktas ankstesnis bandymas nebėra naujausias.',
  BAP_MANUAL_AUTH_FAILURE_NOT_PROVEN_PRE_SUBMIT:'Neįrodyta, kad autentifikacija nutrūko iki siuntimo.',
  BAP_MANUAL_EXPLICIT_RETRY_REQUIRED:'Reikia aiškiai pasirinkti pakartojimą ir nurodyti priežastį.',
  BAP_MANUAL_PREVIOUS_ATTEMPT_CHANGED:'Ankstesnio bandymo būsena pasikeitė.',
  BAP_MANUAL_PREVIOUS_ATTEMPT_REQUIRED:'Nenurodytas ankstesnis bandymas.',
  BAP_MANUAL_PREVIOUS_ATTEMPT_NOT_SAFE:'Ankstesnis bandymas nėra saugus pakartoti.',
  BAP_ONE_XML_TEST_DISABLED:'Rankinis TEST siuntimas išjungtas.',
  BAP_ONE_XML_READ_DOCID_REQUIRED:'Nėra serverio patvirtinto DocID, kurio atsakymą būtų galima skaityti.',
  BAP_TEST_IDENTITY_AMBIGUOUS:'Rastos kelios tinkamos TEST tapatybės.',
  BAP_TEST_HELPER_NOT_PAIRED:'Nėra susieto TEST pasirašymo pagalbininko.',
  BAP_TEST_HELPER_OFFLINE:'TEST pasirašymo pagalbininkas neprisijungęs.',
  BAP_TEST_CHALLENGE_IN_PROGRESS:'Ankstesnis TEST veiksmas dar vykdomas.',
  ARCHIVE_XML_NOT_STORED:'Pasirinktos versijos XML nėra saugomas siuntimui.',
  RECORD_TRANSPORT_EX_REQUIRED:'Šiam TEST veiksmui reikia EX deklaracijos.',
  UNKNOWN:'Bandymo baigtis nežinoma; siuntimas sustabdytas.'
};

export function blockDescription(code) {
  if (!code) return '';
  return blocks[code] || `Serveris užblokavo veiksmą (${String(code)}).`;
}

const outcomes = {
  PREPARED:'Parengta', RESERVED:'Bandymas rezervuotas',
  AUTHENTICATION_FAILED_BEFORE_SUBMIT:'Autentifikacija nepavyko iki siuntimo',
  GATEWAY_REJECTED:'Vartai atmetė', UNKNOWN_DELIVERY:'Pristatymo baigtis nežinoma',
  AWAITING_RESPONSE:'Laukiama muitinės atsakymo',
  ACK_WITHOUT_DOCID_REVIEW_REQUIRED:'Patvirtinimas be dokumento ID; reikia peržiūros',
  CONFLICT_REVIEW_REQUIRED:'Nesutapimas; reikia peržiūros',
  DOCUMENT_TECHNICAL_REJECTION:'Dokumentas techniškai atmestas',
  DOCUMENT_BUSINESS_REJECTION:'Dokumentas atmestas pagal verslo taisykles',
  DOCUMENT_REJECTED:'Dokumentas atmestas',
  AMBIGUOUS_RESPONSE_NO_GUESS:'Atsakymas dviprasmis; reikia peržiūros',
  RESPONSE_DOCID_MISMATCH:'Atsakymo dokumento ID nesutampa',
  OTHER_CORRELATED_CONTENT_NOT_CLASSIFIED:'Susietas atsakymas neklasifikuotas',
  UNLINKED_OR_UNCLASSIFIED_RESPONSE:'Atsakymas nesusietas arba neklasifikuotas',
  READ_FAILED:'Skaitymas nepavyko',
  RECORDING_FAILED:'Rezultato įrašymas nepavyko',
  COMMIT_UNKNOWN:'Įrašymo baigtis nežinoma'
};

export function outcomeDescription(code) {
  return outcomes[code] || (code ? `Būsena ${String(code)}` : 'Būsena nežinoma');
}

export function selectedBinding(record, selectedId, dataset, artifact, status) {
  const id = Number(selectedId);
  const version = dataset?.version_no;
  if (!positive(record?.id) || record?.record_type !== 'EX' || !positive(id) ||
      dataset?.id !== id || dataset?.record_id !== record.id || !positive(version) ||
      !sha.test(dataset?.dataset_sha256 || '') || artifact?.record_id !== record.id ||
      artifact?.dataset_id !== id || artifact?.dataset_version !== version ||
      artifact?.dataset_sha256 !== dataset.dataset_sha256 ||
      artifact?.manual_send_available !== true || !sha.test(artifact?.xml_sha256 || '') ||
      status?.environment !== 'test' || status?.record_id !== record.id ||
      status?.dataset_id !== id || status?.dataset_version !== version) return null;
  return {recordId: record.id, datasetId: id, version,
    datasetSha: dataset.dataset_sha256, xmlSha: artifact.xml_sha256};
}

export function actionState({record, selectedId, dataset, artifact, status, helper, busy=false, uncertain=false, retryReason=''}) {
  const binding = selectedBinding(record, selectedId, dataset, artifact, status);
  const root = positive(status?.bap_request_id) ? `/api/admin/bap-cert-requests/${status.bap_request_id}` : null;
  const common = !selectedId ? 'Pasirinkite išsaugotą versiją.'
    : !binding ? 'Tikrinama pasirinkta versija, XML ir serverio TEST būsena.'
    : !root ? 'Nėra aktyvios šio kliento TEST pasirašymo tapatybės.'
    : helper?.connected !== true ? 'Laukiama pasirašymo pagalbininko ryšio.'
    : busy ? 'Vykdomas vienas bandymas. Automatiškai nekartojama.'
    : uncertain ? 'Bandymo būsena nepatvirtinta. Patikrinkite istoriją; pakartotinai nesiųskite.' : '';
  const serverReason = blockDescription(status?.block_reason);
  const first = common || (!status?.can_start ? serverReason || 'Serveris neleidžia pradėti bandymo.' : '');
  const previous = status?.retry_previous_submission_id;
  const retry = common || (!status?.can_retry ? serverReason || 'Serveris neleidžia kartoti bandymo.'
    : !positive(previous) ? 'Serveris nenurodė ankstesnio bandymo.'
    : retryReason.trim().length < 3 || retryReason.trim().length > 500 ? 'Pakartojimo priežastis turi būti 3–500 simbolių.' : '');
  return {binding, root, startReason:first, retryReason:retry};
}

export function buildIntent(binding, uuid, retry=null) {
  if (!binding || typeof uuid !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(uuid)) throw Error('Neteisinga bandymo tapatybė.');
  const intent = {source:'archive_artifact',record_id:binding.recordId,dataset_id:binding.datasetId,
    dataset_version:binding.version,expected_dataset_sha256:binding.datasetSha,
    expected_xml_sha256:binding.xmlSha,idempotency_key:uuid,acknowledge_one_send:true};
  if (retry) {
    if (!positive(retry.previous_submission_id) || typeof retry.reason !== 'string' || retry.reason.trim().length < 3 || retry.reason.trim().length > 500) throw Error('Pakartojimo priežastis turi būti 3–500 simbolių.');
    intent.retry = {previous_submission_id:retry.previous_submission_id,reason:retry.reason.trim()};
  }
  return intent;
}

export function selectedAttempts(status, binding) {
  if (!Array.isArray(status?.selected_attempts)) return [];
  const recordId = binding?.recordId ?? status.record_id;
  const datasetId = binding?.datasetId ?? status.dataset_id;
  const version = binding?.version ?? status.dataset_version;
  return status.selected_attempts.filter(a => a?.record_id === recordId &&
    a?.dataset_id === datasetId && a?.dataset_version === version &&
    (!binding || a?.xml_sha256 === binding.xmlSha));
}

export function readActionState({record,selectedId,status,helper,busy=false,uncertain=false}) {
  const id=Number(selectedId),target=status?.read_target;
  const selected=positive(record?.id) && record.record_type==='EX' && positive(id) &&
    status?.environment==='test' && status.record_id===record.id && status.dataset_id===id &&
    positive(status.dataset_version) && target?.record_id===record.id &&
    target?.dataset_id===id && target?.dataset_version===status.dataset_version &&
    positive(target?.transport_submission_id) && sha.test(target?.submission_binding_sha256||'') &&
    typeof target?.doc_id==='string' && target.doc_id.trim().length>0;
  const root=positive(status?.bap_request_id)?`/api/admin/bap-cert-requests/${status.bap_request_id}`:null;
  const reason=!selectedId?'Pasirinkite išsaugotą versiją.'
    : !selected?'Nėra serverio patvirtinto pasirinktos versijos DocID skaitymo taikinio.'
    : !root?'Nėra aktyvios šio kliento TEST pasirašymo tapatybės.'
    : helper?.connected!==true?'Laukiama pasirašymo pagalbininko ryšio.'
    : busy?'Vykdoma viena muitinės atsakymo užklausa.'
    : uncertain?'Ankstesnės skaitymo užklausos baigtis nepatvirtinta.'
    : status.can_read!==true?(status.read_block_reason?blockDescription(status.read_block_reason):'Serveris neleidžia tikrinti atsakymo.') : '';
  return {root,target:selected?target:null,reason};
}

export function buildReadIntent(target,uuid) {
  if (!target || !positive(target.transport_submission_id) || !sha.test(target.submission_binding_sha256||'') ||
      typeof target.doc_id!=='string' || !target.doc_id.trim() ||
      typeof uuid!=='string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(uuid))
    throw Error('Neteisinga muitinės atsakymo skaitymo tapatybė.');
  return {submission_id:target.transport_submission_id,idempotency_key:uuid,
    expected_submission_binding_sha256:target.submission_binding_sha256,acknowledge_read_only:true};
}
