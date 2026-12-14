const MAX_XML_BYTES = 12 * 1024 * 1024;
const IE515_NAMESPACE = 'http://lrmuitine.lt/mdas/IE515.xsd';
const XMLDSIG_NAMESPACE = 'http://www.w3.org/2000/09/xmldsig#';
const XMLNS_NAMESPACE = 'http://www.w3.org/2000/xmlns/';
const OMITTED_DECLARATION_TAGS = new Set(['lrn', 'mrn']);
const IE515_ENVELOPE = [
  {tag:'messageSender',max:1,required:true},
  {tag:'preparationDateAndTime',max:1,required:true},
  {tag:'messageIdentification',max:1,required:true},
  {tag:'Declaration',max:1,required:true},
  {tag:'Attachment',max:9},
  {tag:'Signature',max:1},
];

function elementChildren(node) { return Array.from(node.childNodes || []).filter(child => child.nodeType === 1); }
function assertPlainElement(node, namespace, path) {
  const attributes = Array.from(node.attributes || []);
  const declarationNamespace = path === 'Declaration' && namespace === '' && attributes.length === 1 && attributes[0].name === 'xmlns' && attributes[0].value === '';
  if (node.prefix || (node.namespaceURI || '') !== namespace || (attributes.length && !declarationNamespace)) {
    throw new Error(`Nepalaikoma XML vardų sritis arba atributas: ${path}.`);
  }
  for (const child of Array.from(node.childNodes || [])) {
    if (![1, 3, 4].includes(child.nodeType)) throw new Error(`Nepalaikomas XML turinys: ${path}.`);
  }
}
function directText(node) {
  return Array.from(node.childNodes || []).filter(child => child.nodeType === 3 || child.nodeType === 4).map(child => child.nodeValue ?? child.textContent ?? '').join('');
}
function assertEnvelopeElement(node, path) {
  const attributes = Array.from(node.attributes || []);
  if (node.localName === 'Signature') {
    if (node.namespaceURI !== XMLDSIG_NAMESPACE || attributes.some(attribute => attribute.namespaceURI !== XMLNS_NAMESPACE)) {
      throw new Error(`Nepalaikoma XML vardų sritis arba atributas: ${path}.`);
    }
  } else if ((node.namespaceURI || '') !== '' || node.prefix ||
             attributes.some(attribute => attribute.name !== 'xmlns' || attribute.value !== '')) {
    throw new Error(`Nepalaikoma XML vardų sritis arba atributas: ${path}.`);
  }
  if (['messageSender','preparationDateAndTime','messageIdentification'].includes(node.localName)) {
    if (elementChildren(node).length || Array.from(node.childNodes || []).some(child => ![3, 4].includes(child.nodeType))) {
      throw new Error(`Nepalaikomas XML apvalkalo turinys: ${path}.`);
    }
  }
}

// Pure projection, shared by the browser parser and node tests with DOM-shaped nodes.
export function projectIe515Declaration(declaration, schema, namespace = '') {
  if (!schema || schema.tag !== 'Declaration') throw new Error('IE515 formos schema nepasiekiama.');
  const omittedPaths = [];
  let count = 0;
  function walk(node, spec, path) {
    if (++count > 20000) throw new Error('XML deklaracijoje per daug elementų.');
    assertPlainElement(node, namespace, path);
    if (node.localName !== spec.tag) throw new Error(`Nežinomas XML laukas: ${path}.`);
    const children = elementChildren(node);
    const raw = directText(node);
    if (!spec.children?.length) {
      if (children.length) throw new Error(`Paprastas laukas turi papildomų elementų: ${path}.`);
      if (raw.length > 20000) throw new Error(`Per ilga XML lauko reikšmė: ${path}.`);
      return { tag: spec.tag, text: raw, children: [] };
    }
    if (raw.trim()) throw new Error(`Mišrus XML grupės tekstas: ${path}.`);
    const allowed = new Map(spec.children.map((child, index) => [child.tag, { spec: child, index }]));
    const rows = new Map();
    let lastIndex = -1;
    const output = [];
    for (const child of children) {
      const next = allowed.get(child.localName);
      const ordinal = (rows.get(child.localName) || 0) + 1;
      const childPath = `${path}/${child.localName}[${ordinal}]`;
      if (!next && path === 'Declaration' && OMITTED_DECLARATION_TAGS.has(child.localName)) {
        omittedPaths.push(childPath);
        continue;
      }
      if (!next) throw new Error(`Nežinomas XML laukas: ${childPath}.`);
      assertPlainElement(child, namespace, childPath);
      if (next.index < lastIndex) throw new Error(`Netaisyklinga IE515 elementų seka: ${childPath}.`);
      lastIndex = next.index;
      rows.set(child.localName, ordinal);
      if (ordinal > next.spec.max) throw new Error(`Per daug XML elementų: ${childPath}.`);
      if (next.spec.system || (path === 'Declaration' && OMITTED_DECLARATION_TAGS.has(child.localName))) {
        omittedPaths.push(childPath);
        continue;
      }
      output.push(walk(child, next.spec, childPath));
    }
    return { tag: spec.tag, text: '', children: output };
  }
  const tree = walk(declaration, schema, 'Declaration');
  return { tree, omittedPaths };
}

export function readDeclarationXml(text, filename = '', ie515Schema = null) {
  if (new TextEncoder().encode(text).length > MAX_XML_BYTES) throw new Error('XML failas per didelis (iki 12 MB).');
  if (/<!DOCTYPE|<!ENTITY/i.test(text)) throw new Error('XML su DTD ar esybėmis nepriimamas.');
  const doc = new DOMParser().parseFromString(text, 'application/xml');
  if (doc.getElementsByTagName('parsererror').length || doc.doctype) throw new Error('Netaisyklingas XML dokumentas.');
  const root = doc.documentElement;
  if (!['IE413', 'IE513', 'IE515'].includes(root.localName)) throw new Error('Ši peržiūra skirta Avildos IE413, IE513 ir IE515 dokumentams.');
  const child = (node, name) => Array.from(node?.children || []).find(x => x.localName === name);
  const path = (node, names) => names.split('/').reduce((n, name) => child(n, name), node);
  const value = (node, names) => path(node, names)?.textContent?.trim() || null;
  const declarations = Array.from(root.children).filter(x => x.localName === 'Declaration');
  if (declarations.length !== 1) throw new Error('XML turi turėti vieną Declaration elementą.');
  const d = declarations[0];
  const party = name => ({name: value(d, name + '/name'), eori: value(d, name + '/identificationNumber')});
  const lrn = value(d, 'lrn');
  const suggestedLrn = filename.match(/^(\d{2}L[A-Z0-9]{5,19})(?=[\s._-]|$)/i)?.[1] || null;
  let template, omittedPaths = [];
  if (root.localName === 'IE515') {
    if (!ie515Schema) throw new Error('IE515 formos schema nepasiekiama.');
    const rootAttributes = Array.from(root.attributes || []);
    if (root.namespaceURI !== IE515_NAMESPACE ||
        !rootAttributes.some(attribute => attribute.namespaceURI === XMLNS_NAMESPACE && attribute.value === IE515_NAMESPACE) ||
        rootAttributes.some(attribute => attribute.namespaceURI !== XMLNS_NAMESPACE)) {
      throw new Error('Nepalaikoma IE515 apvalkalo vardų sritis arba atributai.');
    }
    if (Array.from(doc.childNodes || []).some(node => node.nodeType === 7 || node.nodeType === 8 ||
        (node.nodeType === 3 && node.nodeValue?.trim()) || ![1, 3].includes(node.nodeType))) {
      throw new Error('Nepalaikomas XML turinys už IE515 elemento ribų.');
    }
    if (directText(root).trim() || Array.from(root.childNodes).some(child => ![1, 3, 4].includes(child.nodeType))) throw new Error('Nepalaikomas IE515 apvalkalo turinys.');
    const envelopeCounts = new Map();
    let lastEnvelopeIndex = -1;
    for (const item of elementChildren(root)) {
      const itemPath = `IE515/${item.localName}`;
      const index = IE515_ENVELOPE.findIndex(entry => entry.tag === item.localName);
      if (index < 0) throw new Error(`Nežinomas XML apvalkalo elementas: ${itemPath}.`);
      if (index < lastEnvelopeIndex) throw new Error(`Netaisyklinga IE515 apvalkalo elementų seka: ${itemPath}.`);
      lastEnvelopeIndex = index;
      const entry = IE515_ENVELOPE[index];
      const count = (envelopeCounts.get(item.localName) || 0) + 1;
      if (count > entry.max) throw new Error(`Per daug IE515 apvalkalo elementų: ${itemPath}.`);
      envelopeCounts.set(item.localName, count);
      if (item.localName === 'Declaration') {
        const declarationAttributes = Array.from(item.attributes || []);
        if ((item.namespaceURI || '') !== '' || item.prefix || declarationAttributes.length > 1 ||
            (declarationAttributes.length && (declarationAttributes[0].name !== 'xmlns' || declarationAttributes[0].value !== ''))) {
          throw new Error('Nepalaikomi Declaration atributai arba vardų sritis.');
        }
        continue;
      }
      assertEnvelopeElement(item,itemPath);
      omittedPaths.push(`${itemPath}[${count}]`);
    }
    for (const entry of IE515_ENVELOPE) {
      if (entry.required && envelopeCounts.get(entry.tag) !== 1) throw new Error(`IE515 apvalkale trūksta elemento: ${entry.tag}.`);
    }
    const projected = projectIe515Declaration(d, ie515Schema, '');
    template = projected.tree;
    omittedPaths.push(...projected.omittedPaths);
    if (omittedPaths.length > 100) throw new Error('Per daug praleidžiamų XML šaltinio elementų.');
  } else {
    const omitted = new Set(['mrn','lrn','signature','attachment','attachments','messageidentification','preparationdateandtime']);
    const copyNode = node => ({tag:node.localName, text:Array.from(node.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim(), children:Array.from(node.children).filter(n=>!omitted.has(n.localName.toLowerCase())).map(copyNode)});
    template = copyNode(d);
  }
  return {
    template, source: filename, message_type: root.localName, record_type: root.localName === 'IE413' ? 'IM' : 'EX', omitted_paths: omittedPaths,
    mrn: value(d, 'mrn'), lrn, suggested_lrn: lrn ? null : suggestedLrn,
    declaration_type: value(d, 'declarationType'),
    declarant: party('Declarant'), representative: party('Representative'),
    representation_status: value(d, 'Representative/status'),
    message_id: value(root, 'messageIdentification'), prepared_at: value(root, 'preparationDateAndTime'),
    client_id: null, order_id: null,
  };
}
