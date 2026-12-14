import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {transformWithEsbuild} from 'vite';

const url = new URL('../src/pages/Drafts/PreparationLineValues.tsx', import.meta.url);
const result = await transformWithEsbuild(fs.readFileSync(url, 'utf8'), url.pathname,
  {loader: 'tsx', format: 'cjs', jsx: 'automatic', target: 'es2022'});
const compiled = {exports: {}};
vm.runInNewContext(result.code, {module: compiled, exports: compiled.exports,
  require: createRequire(url)}, {filename: 'PreparationLineValues.tsx'});
const {default: Component, validLineValues} = compiled.exports;
const render = value => renderToStaticMarkup(React.createElement(Component, {value}));
function proposal() {
  return {contract_version: 1, scope: 'invoice_line_numeric_review', requires_review: true,
    eligible_for_mapping: false, ready_for_submission: false, source_issues: ['numeric_value_unparsed'],
    diagnostics: [], context: {unit: 'pcs', currency: 'EUR', mass_unit: null},
    numeric_observations: [{id: 'a'.repeat(64), field: 'quantity', raw_value: '1,234', column: 2,
      coordinate: 'B2', cell_kind: 'literal', status: 'notation_review_required', diagnostics: [],
      source: {document_id: 1, original_sha256: 'b'.repeat(64), artifact_sha256: 'c'.repeat(64)},
      options: [{notation: 'decimal_comma', decimal_value: '1.234'}]}]};
}
test('literal, notation alternative and units remain visible with no write controls or default choice', () => {
  const value = proposal(), before = structuredClone(value), html = render(value);
  assert.equal(validLineValues(value), true);
  for (const text of ['1,234', '1.234', 'B2', 'EUR', 'pcs', 'Kablelis kaip dešimtainis skirtukas',
    'Skirtuko reikšmė nepasirinkta', 'į deklaraciją neperkeliami']) assert.ok(html.includes(text), text);
  assert.ok(!html.includes('<button') && !html.includes('<input') && !html.includes('bbbbbbbb'));
  assert.deepEqual(value, before);
});
test('unresolved numeric value and missing mass unit show limits rather than an invented number', () => {
  const value = proposal(); Object.assign(value.numeric_observations[0], {
    field: 'gross_weight', raw_value: null, options: [], diagnostics: ['formula_value_unresolved']});
  value.diagnostics = ['formula_value_unresolved'];
  const html = render(value);
  assert.ok(html.includes('Bruto masė') && html.includes('Patikimas skaitinis variantas nepateiktas'));
  assert.ok(html.includes('masės vienetas: nenurodytas') && !html.includes('→'));
});
test('older server without optional proposals renders unchanged', () => assert.equal(render(undefined), ''));
test('recording mode initially requires a separate review and reason and never adds declaration Apply', () => {
  const html = renderToStaticMarkup(React.createElement(Component, {value: proposal(), onRecord: () => {}, disabled: false}));
  assert.ok(html.includes('Užfiksuoti šį užrašą') && html.includes('disabled=""'));
  assert.ok(html.includes('Pagrindimas šiam pasirinkimui') && html.includes('Sutikrinau originalą'));
  assert.ok(!html.includes('Taikyti deklaracijai'));
});
const mutations = [
  value => {value.ready_for_submission = true;},
  value => {value.eligible_for_mapping = true;},
  value => {value.numeric_observations[0].field = {toString: 'quantity'};},
  value => {value.numeric_observations[0].raw_value = {};},
  value => {value.numeric_observations[0].options[0].notation = ['decimal_comma'];},
  value => {value.numeric_observations[0].options[0].decimal_value = '1e3';},
  value => {value.numeric_observations.push(structuredClone(value.numeric_observations[0]));},
  value => {value.context.mass_unit = {};},
  value => {value.numeric_observations[0].source.original_sha256 = 'bad';},
  value => {value.numeric_observations[0].options[0].decimal_value = '1234';},
  value => {value.numeric_observations[0].cell_kind = 'cached_or_literal';},
  value => {value.numeric_observations[0].status = 'approved';},
];
for (const [index, mutate] of mutations.entries()) test(`invalid proposal ${index} fails closed`, () => {
  const value = proposal(); mutate(value);
  assert.equal(validLineValues(value), false);
  assert.ok(render(value).includes('patikimai parodyti nepavyko'));
});
