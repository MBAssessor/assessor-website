const validInteger = value => Number.isSafeInteger(value) && value >= 0;
const nullableText = value => value === null || typeof value === 'string';
const nullableId = value => value === null || validInteger(value);
const isoTime = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(value) && Number.isFinite(Date.parse(value));
const nullableTime = value => value === null || isoTime(value);
const states = {
  DISABLED: 'Išjungta',
  WAITING: 'Laukiama kitos patikros',
  READING: 'Tikrinamas muitinės atsakymas',
  REQUIRES_CONFIRMATION: 'Reikia žmogaus patvirtinimo',
  PAUSED: 'Sustabdyta po nesėkmingų bandymų',
  REVOKED: 'Leidimas atšauktas',
  IDLE_NO_DOCUMENTS: 'Šiuo metu nėra tikrintinų dokumentų',
};
const reasons = {
  RUNTIME_DISABLED:'Automatinis tikrinimas serveryje išjungtas.',
  NO_ELIGIBLE_DOCUMENTS:'Šiuo metu nėra tikrintinų dokumentų.',
  HELPER_OFFLINE:'Windows pagalbininkas nepasiekiamas.',
  HELPER_PAIRING_CHANGED:'Pagalbininko susiejimas pasikeitė; leidimą reikia suteikti iš naujo.',
  HELPER_PAIRING_EXPIRED:'Pagalbininko susiejimas nebegalioja.',
  CERTIFICATE_INVALID:'Sertifikatas negalioja.',
  IDENTITY_CHANGED:'Pasikeitė pasirašymo tapatybė; leidimą reikia suteikti iš naujo.',
  ACTOR_SCOPE_CHANGED:'Pasikeitė naudotojo arba kliento apimtis; leidimą reikia suteikti iš naujo.',
  AUTHORIZATION_CHANGED:'Pasikeitė teisės; leidimą reikia suteikti iš naujo.',
  SIGN_FAILED:'Pasirašyti nepavyko; reikia žmogaus veiksmų.',
  CERT_UNAVAILABLE:'Sertifikatas nepasiekiamas; reikia žmogaus veiksmų.',
  AUTHENTICATION_FAILED:'Prisijungimas nepavyko; reikia žmogaus veiksmų.',
  LOGIN_INITIATION_FAILED:'Prisijungimo pradėti nepavyko.',
  READ_NETWORK_FAILED:'Muitinės atsakymo gauti nepavyko.',
  READ_CONFLICT:'Kita atsakymo patikra jau vykdoma.',
  FAILURE_LIMIT:'Pasiekta nesėkmingų bandymų riba; automatinė patikra sustabdyta.',
  READ_IN_FLIGHT:'Atsakymo patikra jau vykdoma.',
  USER_DISABLED:'Operatorius išjungė automatinę patikrą.',
};
const outcomes = {
  AWAITING_RESPONSE:'Laukiama muitinės atsakymo',
  AUTHENTICATION_FAILED_BEFORE_SUBMIT:'Autentifikacija nepavyko iki siuntimo',
  READ_FAILED:'Skaitymas nepavyko',
  DOCUMENT_TECHNICAL_REJECTION:'Dokumentas techniškai atmestas',
  DOCUMENT_BUSINESS_REJECTION:'Dokumentas atmestas pagal verslo taisykles',
  DOCUMENT_REJECTED:'Dokumentas atmestas',
  AMBIGUOUS_RESPONSE_NO_GUESS:'Atsakymas dviprasmis; reikia peržiūros',
  RESPONSE_DOCID_MISMATCH:'Atsakymo dokumento ID nesutampa',
  OTHER_CORRELATED_CONTENT_NOT_CLASSIFIED:'Susietas atsakymas neklasifikuotas',
  UNLINKED_OR_UNCLASSIFIED_RESPONSE:'Atsakymas nesusietas arba neklasifikuotas',
  ACK_WITHOUT_DOCID_REVIEW_REQUIRED:'Patvirtinimui trūksta dokumento ID',
  CONFLICT_REVIEW_REQUIRED:'Nesutapimas; reikia peržiūros',
};

export const responseReadStatusLabel = value => typeof value === 'string' && Object.prototype.hasOwnProperty.call(states,value)
  ? states[value] : 'Būsena nežinoma';
export const responseReadReasonLabel = value => !value ? '' : Object.prototype.hasOwnProperty.call(reasons,value)
  ? reasons[value] : 'Serveris nurodė priežastį, kurios paaiškinimas dar nepasiekiamas.';
export const responseReadOutcomeLabel = value => typeof value === 'string' && Object.prototype.hasOwnProperty.call(outcomes,value)
  ? outcomes[value] : 'Atsakymo baigtis nepatvirtinta';
export const responseReadOriginLabel = value => value === 'automatic' ? 'Automatinė patikra' : value === 'manual' ? 'Rankinė patikra' : 'Patikros kilmė nežinoma';
export const responseReadTime = value => {
  const date = typeof value === 'string' && value ? new Date(value) : null;
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleString('lt-LT') : 'Nėra';
};

const validCheck = check => check !== null && typeof check === 'object' && !Array.isArray(check) &&
  nullableId(check.submission_id) && nullableId(check.record_id) && nullableId(check.dataset_id) &&
  nullableId(check.dataset_version) && nullableText(check.doc_id) && nullableText(check.read_intent_ref) &&
  (check.origin === null || check.origin === 'manual' || check.origin === 'automatic') &&
  nullableTime(check.checked_at_utc) && nullableTime(check.last_network_check_at) &&
  nullableText(check.state) && nullableText(check.message_type) && nullableText(check.error) && nullableText(check.mrn);
const validInflight = value => value === null ||
  (typeof value === 'object' && !Array.isArray(value) && nullableId(value.submission_id) &&
   nullableText(value.read_intent_ref) && nullableText(value.phase) && value.origin === 'automatic');
const validNotification = value => value === null ||
  (typeof value === 'object' && !Array.isArray(value) && typeof value.id === 'string' && value.id.length > 0 &&
   isoTime(value.at) && ['info','warning','error'].includes(value.level) && typeof value.message === 'string');
const cycleStates={ACTIVE:'Vykdomas',COMPLETE:'Baigtas',CANCELLED:'Atšauktas',PAUSED:'Sustabdytas'};
export const responseReadCycleStatusLabel = value => typeof value === 'string' && Object.prototype.hasOwnProperty.call(cycleStates,value)
  ? cycleStates[value] : 'Būsena nežinoma';
const boundedCount=(value,max)=>validInteger(value)&&value<=max;
const validCycle = value => value === undefined || value === null ||
  (typeof value === 'object' && !Array.isArray(value) &&
   typeof value.id === 'string' && value.id.length > 0 &&
   typeof value.status === 'string' && Object.prototype.hasOwnProperty.call(cycleStates,value.status) &&
   isoTime(value.started_at) && nullableTime(value.completed_at) && nullableTime(value.next_start_at) &&
   nullableTime(value.retry_after) && boundedCount(value.total_count,100) &&
   boundedCount(value.primary_count,50) && boundedCount(value.primary_eligible_count,50) &&
   boundedCount(value.older_count,50) && boundedCount(value.processed_count,100) &&
   boundedCount(value.read_count,100) && boundedCount(value.skipped_count,100) &&
   (value.active_submission_id === null || Number.isSafeInteger(value.active_submission_id) && value.active_submission_id > 0) &&
   value.primary_eligible_count <= value.primary_count &&
   value.total_count === value.primary_eligible_count + value.older_count &&
   value.processed_count <= value.total_count &&
   value.read_count + value.skipped_count <= value.processed_count &&
   (value.completed_at === null || Date.parse(value.completed_at) >= Date.parse(value.started_at)));

export function parseResponseReadSettings(raw) {
  if (!raw || typeof raw !== 'object' || !validInteger(raw.revision) ||
      typeof raw.enabled !== 'boolean' || !Number.isSafeInteger(raw.interval_seconds) ||
      raw.interval_seconds < 60 || raw.interval_seconds > 3600 ||
      typeof raw.runtime_enabled !== 'boolean' || typeof raw.status !== 'string' ||
      !Object.prototype.hasOwnProperty.call(states, raw.status) || nullableText(raw.reason) === false ||
      !nullableTime(raw.authorization_expires_at) || !nullableTime(raw.next_check_at) ||
      !nullableTime(raw.last_attempt_at) || !nullableTime(raw.last_network_check_at) ||
      !validInteger(raw.consecutive_failures) || !validInflight(raw.inflight) ||
      (raw.latest_read !== null && !validCheck(raw.latest_read)) ||
      !Array.isArray(raw.recent_checks) || raw.recent_checks.length > 20 ||
      !raw.recent_checks.every(validCheck) || !validNotification(raw.notification) || !validCycle(raw.cycle))
    throw new Error('Serveris grąžino netinkamą automatinės patikros būseną.');
  return raw;
}

export function chooseResponseReadSettings(previous,incoming) {
  if (!previous) return incoming;
  if (incoming.revision < previous.revision) return previous;
  if (incoming.revision > previous.revision) return incoming;
  const prior=previous.cycle,current=incoming.cycle;
  if (prior && !current) return previous;
  if (prior && current) {
    if (Date.parse(current.started_at) < Date.parse(prior.started_at)) return previous;
    if (current.id === prior.id &&
        (current.processed_count < prior.processed_count ||
         (prior.status !== 'ACTIVE' && current.status === 'ACTIVE'))) return previous;
  }
  if (previous.last_network_check_at && (!incoming.last_network_check_at ||
      Date.parse(incoming.last_network_check_at) < Date.parse(previous.last_network_check_at))) return previous;
  return incoming;
}

export function settingsDraft(settings) {
  return {enabled:settings.enabled,interval:String(settings.interval_seconds),expectedRevision:settings.revision,dirty:false};
}

export function settingsUpdate(draft) {
  if (!draft || typeof draft.enabled !== 'boolean' || !validInteger(draft.expectedRevision) ||
      typeof draft.interval !== 'string' || !/^[1-9]\d*$/.test(draft.interval))
    throw new Error('Intervalas turi būti sveikas skaičius nuo 60 iki 3600 sekundžių.');
  const interval=Number(draft.interval);
  if (!Number.isSafeInteger(interval) || interval < 60 || interval > 3600)
    throw new Error('Intervalas turi būti sveikas skaičius nuo 60 iki 3600 sekundžių.');
  return {expected_revision:draft.expectedRevision,enabled:draft.enabled,interval_seconds:interval};
}
