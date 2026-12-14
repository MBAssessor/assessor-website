import test from 'node:test';
import assert from 'node:assert/strict';
import { preparationEvidenceErrorText as errorText } from '../src/preparationEvidenceErrors.js';

const generic = "Veiksmas nepavyko. Patikrinkite privalomus laukus, laiško ištrauką ir dokumentų atitikimą.";
const original = "Originalus laiškas nepasiekiamas arba jo patikra nepraėjo. Šios bylos patikslinimai sustabdyti; reikia patikrinti originalą.";
const codes = ['inbound_raw_eml_required', 'inbound_raw_eml_unsafe', 'inbound_raw_eml_unsafe_or_missing',
  'inbound_raw_eml_size_invalid', 'inbound_body_missing'];

test('exact single source error from parsed API JSON explains blocked clarifications', () => {
  for (const code of codes) {
    const response = JSON.parse(JSON.stringify({ detail: { errors: [code] } }));
    assert.equal(errorText({ status: 422, detail: response.detail }), original);
  }
});
test('all entries must be allowlisted source errors in a nonempty array', () => {
  assert.equal(errorText({ status: 422, detail: { errors: codes } }), original);
  assert.equal(errorText({ status: 422, detail: { errors: [codes[0], codes[0]] } }), original);
  assert.equal(errorText({ status: 422, detail: { errors: [codes[0], 'unrelated'] } }), generic);
});
test('malformed details and empty arrays retain generic error', () => {
  for (const detail of [undefined, null, '', {}, { errors: 'inbound_raw_eml_required' },
    { errors: [] }, { errors: [null] }, { errors: [{}] }, { errors: [codes[0], null] }]) {
    assert.equal(errorText({ status: 422, detail }), generic);
  }
});
test('unrelated validation errors and near-matching strings retain generic error', () => {
  for (const code of ['required', 'raw_eml_required', 'inbound_raw_eml_required ', 'inbound_raw_eml_required: details', 'INBOUND_RAW_EML_REQUIRED']) {
    assert.equal(errorText({ status: 422, detail: { errors: [code] } }), generic);
  }
});
test('permission and stale-version messages remain unchanged', () => {
  assert.equal(errorText({ status: 403, detail: { errors: [codes[0]] } }), "Šios bylos arba šaltinio peržiūra neleidžiama.");
  assert.equal(errorText({ status: 409, detail: { errors: [codes[0]] } }), "Duomenys arba jų versija pasikeitė. Atnaujinkite peržiūrą; patikrinkite atsakymo šaltinį ir deklaracijos versiją.");
});
test('401, 500 and invalid status remain generic even with known source error', () => {
  for (const status of [401, 500, '422', undefined]) assert.equal(errorText({ status, detail: { errors: [codes[0]] } }), generic);
  assert.equal(errorText(null), generic);
});
test('never parse message strings or alternative response envelopes', () => {
  const json = JSON.stringify({ detail: { errors: [codes[0]] } });
  assert.equal(errorText({ status: 422, message: json }), generic);
  assert.equal(errorText({ status: 422, detail: json }), generic);
  assert.equal(errorText({ status: 422, response: JSON.parse(json) }), generic);
});
