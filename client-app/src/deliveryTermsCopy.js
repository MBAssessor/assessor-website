// Bounded EX draft action: copy an existing party address to existing DeliveryTerms.
const childrenOf = node => Array.isArray(node?.children) ? node.children : null;
const rows = (node, tag) => childrenOf(node)?.filter(child => child?.tag === tag) || [];
const one = (node, tag, required = true) => {
  const found = rows(node, tag);
  if (found.length > 1 || (required && found.length !== 1)) throw Error(`Netinkama arba dviprasmė grupė: ${tag}.`);
  return found[0] || null;
};
const schemaChild = (node, tag) => one(node, tag);
const textOf = (node, label) => {
  if (!node || typeof node.text !== 'string' || !Array.isArray(node.children) || node.children.length) {
    throw Error(`Netinkamas laukas: ${label}.`);
  }
  return node.text;
};
const lengthOf = value => [...value].length;
function valid(value, field, label, {required = true, codes = null} = {}) {
  if (typeof value !== 'string' || (required && !value.trim())) throw Error(`Neužpildytas laukas: ${label}.`);
  const f = field?.facets;
  if (!f || f.base !== 'string' || !Number.isInteger(field.max) || field.max !== 1) throw Error(`Nepalaikomas profilio laukas: ${label}.`);
  for (const char of value) {
    const point = char.codePointAt(0);
    if (!(point === 0x9 || point === 0xA || point === 0xD || (point >= 0x20 && point <= 0xD7FF) || (point >= 0xE000 && point <= 0xFFFD) || (point >= 0x10000 && point <= 0x10FFFF))) {
      throw Error(`XML neleidžiamas simbolis: ${label}.`);
    }
  }
  const length = lengthOf(value);
  if (f.length != null && length !== Number(f.length)) throw Error(`Netinkamas lauko ilgis: ${label}.`);
  if (f.minLength != null && length < Number(f.minLength)) throw Error(`Netinkamas lauko ilgis: ${label}.`);
  if (f.maxLength != null && length > Number(f.maxLength)) throw Error(`Viršytas lauko ilgis: ${label}.`);
  if (f.enumeration != null) {
    if (!Array.isArray(f.enumeration) || !f.enumeration.includes(value)) throw Error(`Netinkama lauko reikšmė: ${label}.`);
  }
  const patterns = f.pattern == null ? [] : Array.isArray(f.pattern) ? f.pattern : typeof f.pattern === 'string' ? [f.pattern] : null;
  if (!patterns) throw Error(`Nepalaikoma profilio taisyklė: ${label}.`);
  for (const source of patterns) {
    if (typeof source !== 'string') throw Error(`Nepalaikoma profilio taisyklė: ${label}.`);
    let pattern;
    try { pattern = new RegExp(`^(?:${source})$`, 'u'); }
    catch { throw Error(`Nepalaikoma profilio taisyklė: ${label}.`); }
    if (!pattern.test(value)) throw Error(`Netinkama lauko reikšmė: ${label}.`);
  }
  if (codes && !codes.has(value)) throw Error(`Šalis neatitinka esamo kodyno: ${label}.`);
}
function profile(spec) {
  if (spec?.id !== 'ex-ie515-3.10' || spec.mode !== 'new_declaration' || spec.tree?.tag !== 'Declaration') throw Error('Šiam blankui kopijavimas nepalaikomas.');
  const root = spec.tree;
  const gs = schemaChild(root, 'GoodsShipment');
  const delivery = schemaChild(gs, 'DeliveryTerms');
  const exporter = schemaChild(schemaChild(root, 'Exporter'), 'Address');
  const consignee = schemaChild(schemaChild(schemaChild(gs, 'Consignment'), 'Consignee'), 'Address');
  for (const node of [delivery, exporter, consignee]) if (!Array.isArray(node.children)) throw Error('Nepilnas blanko profilis.');
  const targetLocation = schemaChild(delivery, 'location'), targetCountry = schemaChild(delivery, 'country');
  const addresses = {exporter, consignee};
  for (const address of Object.values(addresses)) {
    schemaChild(address, 'city'); schemaChild(address, 'country');
  }
  if (delivery.max !== 1 || targetLocation.facets?.maxLength !== '35' || targetCountry.facets?.length !== '2' || targetCountry.codelist !== '419COM') throw Error('Pakeistas DeliveryTerms profilis.');
  return {delivery, targetLocation, targetCountry, addresses};
}
function locate(tree, source) {
  if (tree?.tag !== 'Declaration' || !Array.isArray(tree.children)) throw Error('Nerastas deklaracijos medis.');
  const gs = one(tree, 'GoodsShipment');
  const delivery = one(gs, 'DeliveryTerms');
  if (!Array.isArray(delivery.children)) throw Error('Netinkama DeliveryTerms grupė.');
  const party = source === 'exporter' ? one(tree, 'Exporter') : one(one(gs, 'Consignment'), 'Consignee');
  const address = one(party, 'Address');
  if (!Array.isArray(address.children)) throw Error('Netinkamas adreso medis.');
  return {gs, delivery, address};
}
function codeSet(countryCodes) {
  if (!Array.isArray(countryCodes) && !(countryCodes instanceof Set)) throw Error('Nepateiktas šalies kodynas.');
  const codes = new Set(countryCodes);
  if (!codes.size || [...codes].some(code => typeof code !== 'string')) throw Error('Nepateiktas šalies kodynas.');
  return codes;
}
function prepare(tree, spec, source, {readOnly = false, busy = false, countryCodes = []} = {}) {
  if (readOnly) throw Error('Peržiūros režime kopijuoti negalima.');
  if (busy) throw Error('Vykstant kitam veiksmui kopijuoti negalima.');
  if (source !== 'exporter' && source !== 'consignee') throw Error('Nepalaikomas kopijavimo šaltinis.');
  const p = profile(spec), {delivery, address} = locate(tree, source);
  const a = p.addresses[source], cityNode = one(address, 'city'), countryNode = one(address, 'country');
  const city = textOf(cityNode, 'šaltinio miestas'), country = textOf(countryNode, 'šaltinio šalis');
  const codes = codeSet(countryCodes);
  valid(city, schemaChild(a, 'city'), 'šaltinio miestas');
  valid(country, schemaChild(a, 'country'), 'šaltinio šalis');
  valid(city, p.targetLocation, 'pristatymo vieta');
  valid(country, p.targetCountry, 'pristatymo šalis', {codes});
  const oldLocationNode = one(delivery, 'location', false), oldCountryNode = one(delivery, 'country', false);
  const oldLocation = oldLocationNode ? textOf(oldLocationNode, 'pristatymo vieta') : '';
  const oldCountry = oldCountryNode ? textOf(oldCountryNode, 'pristatymo šalis') : '';
  const changes = {location: {from: oldLocation, to: city}, country: {from: oldCountry, to: country}};
  const requiresConfirmation = (oldLocation !== '' && oldLocation !== city) || (oldCountry !== '' && oldCountry !== country);
  return {ok: true, source, tree, beforeTree: tree, treeSignature: JSON.stringify(tree), changes, requiresConfirmation, schemaSignature: JSON.stringify(spec.tree)};
}
export function prepareDeliveryTermsCopy(tree, spec, source, options = {}) {
  try { return prepare(tree, spec, source, options); }
  catch (error) { return {ok: false, tree, beforeTree: tree, source, error: error.message}; }
}
export function applyDeliveryTermsCopy(tree, spec, proposal, {readOnly = false, busy = false, confirmed = false, countryCodes = []} = {}) {
  try {
    if (!proposal?.ok || proposal.beforeTree !== tree || proposal.tree !== tree || proposal.treeSignature !== JSON.stringify(tree) || proposal.schemaSignature !== JSON.stringify(spec?.tree)) throw Error('Blankas arba profilis pasikeitė. Kopijuokite iš naujo.');
    const fresh = prepare(tree, spec, proposal.source, {readOnly, busy, countryCodes});
    if (JSON.stringify(fresh.changes) !== JSON.stringify(proposal.changes) || fresh.requiresConfirmation !== proposal.requiresConfirmation) throw Error('Kopijavimo sąlygos pasikeitė. Kopijuokite iš naujo.');
    if (fresh.requiresConfirmation && !confirmed) throw Error('Paskirties reikšmėms pakeisti reikia patvirtinimo.');
    const {gs, delivery} = locate(tree, proposal.source);
    const {location, country} = fresh.changes;
    if (location.from === location.to && country.from === country.to) return {ok: true, tree, changed: false};
    const newLeaves = {location: location.to, country: country.to};
    const existing = new Set(delivery.children.map(child => child.tag));
    const updated = delivery.children.map(child => Object.hasOwn(newLeaves, child.tag) ? {...child, text: newLeaves[child.tag]} : child);
    for (const field of ['location', 'country']) {
      if (existing.has(field)) continue;
      const fieldOrder = pOrder(spec.tree, field);
      let insertion = updated.findIndex(child => pOrder(spec.tree, child.tag) > fieldOrder);
      if (insertion < 0) insertion = updated.length;
      updated.splice(insertion, 0, {tag: field, text: newLeaves[field], children: []});
    }
    const nextDelivery = {...delivery, children: updated};
    const nextGs = {...gs, children: gs.children.map(child => child === delivery ? nextDelivery : child)};
    return {ok: true, tree: {...tree, children: tree.children.map(child => child === gs ? nextGs : child)}, changed: true};
  } catch (error) { return {ok: false, tree, changed: false, error: error.message}; }
}
function pOrder(root, tag) {
  const gs = schemaChild(root, 'GoodsShipment'), delivery = schemaChild(gs, 'DeliveryTerms');
  const index = delivery.children.findIndex(child => child.tag === tag);
  if (index < 0) throw Error(`Nepalaikomas DeliveryTerms laukas: ${tag}.`);
  return index;
}
