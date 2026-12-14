import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {prepareDeliveryTermsCopy, applyDeliveryTermsCopy} from '../src/deliveryTermsCopy.js';

const spec = JSON.parse(readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json', import.meta.url), 'utf8'));
const leaf = (tag, text) => ({tag, text, children: []});
const group = (tag, ...children) => ({tag, text: '', children});
const rows = (parent, tag) => parent.children.filter(child => child.tag === tag);
const one = (parent, tag) => rows(parent, tag)[0];
const codes = ['LT', 'DE', 'FR'];
const address = (city, country) => group('Address', leaf('city', city), leaf('country', country));
function fixture({location = 'Old port', country = 'FR', hasLocation = true, hasCountry = true} = {}) {
  const terms = group('DeliveryTerms', leaf('incotermCode', 'FCA'), leaf('unLocode', 'LTKUN'), ...(hasCountry ? [leaf('country', country)] : []), ...(hasLocation ? [leaf('location', location)] : []), leaf('text', 'KEEP-TEXT'));
  return group('Declaration', group('Exporter', leaf('name', 'EX'), address('Vilnius', 'LT')), group('GoodsShipment', terms, group('Consignment', group('Consignor', address('Wrong consignor', 'FR')), group('Consignee', address('Berlin', 'DE'))), leaf('countryOfDestination', 'SE')));
}
const terms = tree => one(one(tree, 'GoodsShipment'), 'DeliveryTerms');
const value = (tree, tag) => one(terms(tree), tag)?.text;
const prepare = (tree, source = 'exporter', options = {}) => prepareDeliveryTermsCopy(tree, spec, source, {countryCodes: codes, ...options});
const apply = (tree, proposal, options = {}) => applyDeliveryTermsCopy(tree, spec, proposal, {countryCodes: codes, ...options});
const blocked = (tree, source, options = {}) => {
  const before = JSON.stringify(tree), result = prepare(tree, source, options);
  assert.equal(result.ok, false); assert.strictEqual(result.tree, tree); assert.equal(JSON.stringify(tree), before);
  return result;
};

test('Exporter copies exact city and country atomically after confirmation, preserving all other nodes', () => {
  const tree = fixture(), before = JSON.stringify(tree), proposal = prepare(tree);
  assert.equal(proposal.ok, true, proposal.error); assert.equal(proposal.source, 'exporter');
  assert.deepEqual(proposal.changes, {location: {from: 'Old port', to: 'Vilnius'}, country: {from: 'FR', to: 'LT'}});
  assert.equal(proposal.requiresConfirmation, true); assert.equal(JSON.stringify(tree), before);
  const cancelled = apply(tree, proposal); assert.equal(cancelled.ok, false); assert.strictEqual(cancelled.tree, tree); assert.equal(JSON.stringify(tree), before);
  const applied = apply(tree, proposal, {confirmed: true}); assert.equal(applied.ok, true, applied.error); assert.equal(applied.changed, true);
  assert.equal(value(applied.tree, 'location'), 'Vilnius'); assert.equal(value(applied.tree, 'country'), 'LT');
  assert.equal(value(applied.tree, 'incotermCode'), 'FCA'); assert.equal(value(applied.tree, 'unLocode'), 'LTKUN'); assert.equal(value(applied.tree, 'text'), 'KEEP-TEXT');
  assert.strictEqual(one(applied.tree, 'Exporter'), one(tree, 'Exporter'));
  assert.strictEqual(one(one(applied.tree, 'GoodsShipment'), 'Consignment'), one(one(tree, 'GoodsShipment'), 'Consignment'));
  assert.strictEqual(one(one(applied.tree, 'GoodsShipment'), 'countryOfDestination'), one(one(tree, 'GoodsShipment'), 'countryOfDestination'));
});

test('Consignee is the actual GS Consignment party, never Consignor or GI party', () => {
  const tree = fixture(), proposal = prepare(tree, 'consignee'); assert.equal(proposal.ok, true, proposal.error);
  const result = apply(tree, proposal, {confirmed: true}); assert.equal(result.ok, true, result.error);
  assert.equal(value(result.tree, 'location'), 'Berlin'); assert.equal(value(result.tree, 'country'), 'DE');
  assert.equal(one(one(one(one(result.tree, 'GoodsShipment'), 'Consignment'), 'Consignor'), 'Address').children[0].text, 'Wrong consignor');
});

test('missing destination leaves are inserted in profile order inside existing DeliveryTerms only', () => {
  const tree = fixture({hasLocation: false, hasCountry: false}), proposal = prepare(tree);
  assert.equal(proposal.ok, true, proposal.error); assert.equal(proposal.requiresConfirmation, false);
  const result = apply(tree, proposal); assert.equal(result.ok, true, result.error);
  assert.deepEqual(terms(result.tree).children.map(n => n.tag), ['incotermCode', 'unLocode', 'country', 'location', 'text']);
  assert.equal(value(result.tree, 'country'), 'LT'); assert.equal(value(result.tree, 'location'), 'Vilnius');
  assert.equal(rows(one(result.tree, 'GoodsShipment'), 'DeliveryTerms').length, 1);
  assert.equal(rows(terms(tree), 'country').length, 0); assert.equal(rows(terms(tree), 'location').length, 0);
});

test('equal values are a no-op with the same tree identity and no confirmation', () => {
  const tree = fixture({location: 'Vilnius', country: 'LT'}), proposal = prepare(tree);
  assert.equal(proposal.ok, true, proposal.error); assert.equal(proposal.requiresConfirmation, false);
  const result = apply(tree, proposal); assert.equal(result.ok, true, result.error);
  assert.equal(result.changed, false); assert.strictEqual(result.tree, tree);
});

test('missing groups, duplicate groups or leaves, invalid source selector, and malformed trees block before mutation', () => {
  for (const [alter, source] of [
    [tree => {one(tree, 'GoodsShipment').children = one(tree, 'GoodsShipment').children.filter(n => n.tag !== 'DeliveryTerms');}, 'exporter'],
    [tree => {one(tree, 'GoodsShipment').children.push(group('DeliveryTerms'));}, 'exporter'],
    [tree => {terms(tree).children.push(leaf('country', 'LT'));}, 'exporter'],
    [tree => {one(tree, 'GoodsShipment').children.push(group('Consignment'));}, 'consignee'],
    [tree => {one(one(tree, 'GoodsShipment'), 'Consignment').children = [];}, 'consignee'],
    [tree => {one(tree, 'Exporter').children.push(address('Other', 'LT'));}, 'exporter'],
    [tree => {one(one(tree, 'Exporter'), 'Address').children.push(leaf('city', 'Other'));}, 'exporter'],
    [tree => {one(tree, 'GoodsShipment').children = one(tree, 'GoodsShipment').children.filter(n => n.tag !== 'Consignment');}, 'consignee'],
  ]) { const tree = fixture(); alter(tree); blocked(tree, source); }
  blocked(fixture(), 'consignor');
  const noConsignee = fixture(); one(one(noConsignee, 'GoodsShipment'), 'Consignment').children = rows(one(one(noConsignee, 'GoodsShipment'), 'Consignment'), 'Consignor');
  blocked(noConsignee, 'consignee');
});

test('source values must be nonempty, untrimmed, legal in both source and destination, and in current country list', () => {
  for (const city of ['', '   ', ' X', 'X ', 'X'.repeat(36)]) {
    const tree = fixture(); one(one(one(tree, 'Exporter'), 'Address'), 'city').text = city; blocked(tree, 'exporter');
  }
  for (const country of ['', 'L', 'LTT', 'ZZ', 'lt']) {
    const tree = fixture(); one(one(one(tree, 'Exporter'), 'Address'), 'country').text = country; blocked(tree, 'exporter');
  }
  const nullTree = fixture(); one(one(one(nullTree, 'Exporter'), 'Address'), 'city').text = null; blocked(nullTree, 'exporter');
  const legal = fixture(); one(one(one(legal, 'Exporter'), 'Address'), 'city').text = '😀'.repeat(35);
  assert.equal(prepare(legal).ok, true);
  one(one(one(legal, 'Exporter'), 'Address'), 'city').text = '😀'.repeat(36); blocked(legal, 'exporter');
  blocked(fixture(), 'exporter', {countryCodes: []});
});

test('XML-illegal controls and unpaired surrogates block while legal supplementary characters remain exact', () => {
  for (const city of ['A\u0001B', 'A\u0000B', 'A\uD800B', 'A\uDC00B', 'A\uFFFEB']) {
    const tree = fixture(); one(one(one(tree, 'Exporter'), 'Address'), 'city').text = city;
    const result = blocked(tree, 'exporter'); assert.match(result.error, /XML neleidžiamas simbolis/);
  }
  const tree = fixture(); one(one(one(tree, 'Exporter'), 'Address'), 'city').text = '😀';
  const proposal = prepare(tree); assert.equal(proposal.ok, true, proposal.error);
  const result = apply(tree, proposal, {confirmed: true}); assert.equal(result.ok, true, result.error);
  assert.equal(value(result.tree, 'location'), '😀');
});

test('profile enumeration and scalar pattern facets are enforced on source and destination', () => {
  const modified = structuredClone(spec);
  const exporter = modified.tree.children.find(n => n.tag === 'Exporter');
  const sourceCity = exporter.children.find(n => n.tag === 'Address').children.find(n => n.tag === 'city');
  const sourceCountry = exporter.children.find(n => n.tag === 'Address').children.find(n => n.tag === 'country');
  const delivery = modified.tree.children.find(n => n.tag === 'GoodsShipment').children.find(n => n.tag === 'DeliveryTerms');
  const targetLocation = delivery.children.find(n => n.tag === 'location');
  const targetCountry = delivery.children.find(n => n.tag === 'country');
  sourceCity.facets.pattern = '\\S+'; sourceCity.facets.enumeration = ['Vilnius'];
  sourceCountry.facets.enumeration = ['LT'];
  targetLocation.facets.enumeration = ['Vilnius']; targetCountry.facets.enumeration = ['LT'];
  const tree = fixture();
  assert.equal(prepareDeliveryTermsCopy(tree, modified, 'exporter', {countryCodes: codes}).ok, true);
  sourceCity.facets.enumeration = ['Berlin'];
  assert.equal(prepareDeliveryTermsCopy(tree, modified, 'exporter', {countryCodes: codes}).ok, false);
  sourceCity.facets.enumeration = ['Vilnius']; targetCountry.facets.enumeration = ['DE'];
  assert.equal(prepareDeliveryTermsCopy(tree, modified, 'exporter', {countryCodes: codes}).ok, false);
  targetCountry.facets.enumeration = ['LT']; sourceCity.facets.pattern = '^Berlin$';
  assert.equal(prepareDeliveryTermsCopy(tree, modified, 'exporter', {countryCodes: codes}).ok, false);
});

test('readOnly and busy reject before mutation at prepare and apply; cancel preserves full tree', () => {
  const tree = fixture(); blocked(tree, 'exporter', {readOnly: true}); blocked(tree, 'exporter', {busy: true});
  const proposal = prepare(tree); assert.equal(proposal.ok, true);
  for (const flags of [{readOnly: true, confirmed: true}, {busy: true, confirmed: true}, {confirmed: false}]) {
    const before = JSON.stringify(tree), result = apply(tree, proposal, flags);
    assert.equal(result.ok, false); assert.strictEqual(result.tree, tree); assert.equal(JSON.stringify(tree), before);
  }
});

test('stale tree and changed profile or current country list reject; proposal cannot be reused after edit', () => {
  const tree = fixture(), proposal = prepare(tree); assert.equal(proposal.ok, true);
  const changedTree = structuredClone(tree); one(changedTree, 'Exporter').children.push(leaf('newField', 'LATER'));
  const stale = apply(changedTree, proposal, {confirmed: true}); assert.equal(stale.ok, false); assert.strictEqual(stale.tree, changedTree);
  const changedSpec = structuredClone(spec); const dt = changedSpec.tree.children.find(n => n.tag === 'GoodsShipment').children.find(n => n.tag === 'DeliveryTerms');
  dt.children.find(n => n.tag === 'location').facets.maxLength = '34';
  const byProfile = applyDeliveryTermsCopy(tree, changedSpec, proposal, {countryCodes: codes, confirmed: true}); assert.equal(byProfile.ok, false); assert.strictEqual(byProfile.tree, tree);
  const byList = apply(tree, proposal, {countryCodes: ['FR'], confirmed: true}); assert.equal(byList.ok, false); assert.strictEqual(byList.tree, tree);
  assert.equal(JSON.stringify(tree), JSON.stringify(fixture()));
  const inPlace = fixture(), inPlaceProposal = prepare(inPlace);
  one(inPlace, 'Exporter').children.push(leaf('laterUnrelatedField', 'CHANGED'));
  const byInPlaceEdit = apply(inPlace, inPlaceProposal, {confirmed: true}); assert.equal(byInPlaceEdit.ok, false); assert.strictEqual(byInPlaceEdit.tree, inPlace);
});
