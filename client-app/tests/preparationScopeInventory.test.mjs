import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {transformWithEsbuild} from 'vite';

// Compile the actual TSX component in memory with the project's existing Vite
// dependency. No generated source, .local fixture, browser or server is needed.
const componentUrl = new URL('../src/pages/Drafts/PreparationScopeInventory.tsx', import.meta.url);
const result = await transformWithEsbuild(fs.readFileSync(componentUrl, 'utf8'), componentUrl.pathname,
  {loader: 'tsx', format: 'cjs', jsx: 'automatic', target: 'es2022'});
const compiled = {exports: {}};
vm.runInNewContext(result.code, {module: compiled, exports: compiled.exports,
  require: createRequire(componentUrl)}, {filename: 'PreparationScopeInventory.tsx'});
const {default: Component, validScopeInventory} = compiled.exports;
const render = value => renderToStaticMarkup(React.createElement(Component, {value}));

function catalog() {
  const pairs = [
    ['local_implementation', 'implementation_present'],
    ['authoritative_external_fact', 'external_evidence_needed'],
    ['human_policy', 'business_decision_needed'],
    ['source_quality', 'source_examples_needed'],
    ['excluded', 'excluded'],
  ];
  return {contract_version: '1', catalog_version: '1', scope: 'preparation_scope_dimensions',
    catalog_sha256: 'a'.repeat(64), inventory_exhaustive: false, case_applicability_assessed: false,
    dimensions: Array.from({length: 8}, (_, index) => ({
      id: `synthetic_${index}`, title: `Sintetinė sritis ${index}`, limit: 'Sintetinė apimties riba.',
      scope_kind: pairs[index % pairs.length][0], state: pairs[index % pairs.length][1],
      evidence_refs: ['backend/app/domain/preparation/scope_inventory.py'],
    }))};
}

test('valid scope renders eight descriptive dimensions without write actions or internal paths', () => {
  const value = catalog(), before = structuredClone(value);
  assert.equal(validScopeInventory(value), true);
  const html = render(value);
  assert.equal((html.match(/<li>/g) || []).length, 8);
  assert.ok(html.includes('Modulio ribos ir likusios priklausomybės'));
  assert.ok(html.includes('Tai nėra šios deklaracijos patikrų rezultatas'));
  assert.ok(!html.includes('<button'));
  assert.ok(!html.includes('backend/app'));
  assert.deepEqual(value, before);
});

test('older report without optional scope has no new UI section', () => {
  assert.equal(render(undefined), '');
});

const malformedCases = [
  ['exhaustive claim', value => {value.inventory_exhaustive = true;}],
  ['case applicability claim', value => {value.case_applicability_assessed = true;}],
  ['unknown catalog version', value => {value.catalog_version = '2';}],
  ['invalid digest', value => {value.catalog_sha256 = 'bad';}],
  ['oversized dimension list', value => {value.dimensions.push(value.dimensions[0]);}],
  ['duplicate dimension ID', value => {value.dimensions[0].id = value.dimensions[1].id;}],
  ['unsupported success state', value => {value.dimensions[0].state = 'passed';}],
  ['unknown scope kind', value => {value.dimensions[0].scope_kind = 'unknown';}],
  ['object scope kind cannot trigger property-key conversion', value => {value.dimensions[0].scope_kind = {toString: 'x'};}],
  ['array scope kind cannot masquerade as a string', value => {value.dimensions[0].scope_kind = ['local_implementation'];}],
  ['object state is rejected', value => {value.dimensions[0].state = {toString: 'x'};}],
  ['array state cannot masquerade as a string', value => {value.dimensions[0].state = ['implementation_present'];}],
  ['unsafe evidence path', value => {value.dimensions[0].evidence_refs = ['../outside'];}],
];

for (const [name, mutate] of malformedCases) {
  test(`malformed scope: ${name}`, () => {
    const value = catalog(); mutate(value);
    const before = structuredClone(value);
    assert.equal(validScopeInventory(value), false);
    assert.ok(render(value).includes('Modulio ribų sąrašo parodyti nepavyko'));
    assert.deepEqual(value, before);
  });
}
