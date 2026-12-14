import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {projectIe515Declaration, readDeclarationXml} from '../src/declarationXml.js';

const profile = JSON.parse(readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json', import.meta.url), 'utf8'));
const schema = profile.tree;
function element(name, children = [], {text = null, namespaceURI = '', attributes = []} = {}) {
  const nodes = [...(text === null ? [] : [{nodeType: 3, nodeValue: text}]), ...children];
  return {nodeType: 1, localName: name, prefix: null, namespaceURI, attributes, childNodes: nodes};
}
function leaf(name, text) { return element(name, [], {text}); }
function declaration(children) { return element('Declaration', children, {attributes:[{name:'xmlns',value:''}]}); }
function tags(node) {return node.children.map(child => child.tag);}
function dom(node) {
  node.children = node.childNodes.filter(child=>child.nodeType===1).map(dom);
  node.textContent = node.childNodes.map(child=>child.nodeType===1?child.textContent:child.nodeValue||'').join('');
  node.getAttribute = name => node.attributes.find(attribute=>attribute.name===name)?.value ?? null;
  return node;
}
function envelope(children = [], {prefixed = false} = {}) {
  const namespace = 'http://lrmuitine.lt/mdas/IE515.xsd';
  const root = element('IE515',[
    leaf('messageSender','SYNTHETIC'),
    leaf('preparationDateAndTime','2026-10-01T12:00:00Z'),
    leaf('messageIdentification','SYNTHETIC-ID'),
    declaration([leaf('declarationType','EX')]),
    ...children,
  ],{namespaceURI:namespace,attributes:[{name:prefixed?'xmlns:ie':'xmlns',value:namespace,namespaceURI:'http://www.w3.org/2000/xmlns/'}]});
  root.prefix = prefixed?'ie':null;
  return dom(root);
}
function readFake(root, outside = []) {
  const original = globalThis.DOMParser;
  const doc = {documentElement:root,childNodes:[...outside,root],doctype:null,getElementsByTagName:()=>[]};
  globalThis.DOMParser = class {parseFromString(){return doc;}};
  try{return readDeclarationXml('<IE515/>','synthetic.xml',schema);}
  finally{globalThis.DOMParser=original;}
}

test('IE515 projection keeps repeated nested rows in source order and lexical text', () => {
  const shipment = element('GoodsShipment', [
    element('PreviousDocument', [leaf('sequenceNumber', '01'), leaf('referenceNumber', '000123'), leaf('type', 'N325')]),
    element('PreviousDocument', [leaf('sequenceNumber', '02'), leaf('referenceNumber', '000456'), leaf('type', 'N325')]),
  ]);
  const result = projectIe515Declaration(declaration([leaf('lrn','OLD-001'),leaf('mrn','SOURCE-MRN-001'),leaf('declarationType','EX'),shipment]), schema);
  assert.deepEqual(tags(result.tree), ['declarationType','GoodsShipment']);
  assert.deepEqual(result.omittedPaths, ['Declaration/lrn[1]','Declaration/mrn[1]']);
  const rows = result.tree.children[1].children;
  assert.deepEqual(rows.map(row => row.children[1].text), ['000123','000456']);
  assert.deepEqual(rows.map(row => row.children[0].text), ['01','02']);
});

test('IE515 projection retains CDATA and surrounding leaf spaces', () => {
  const cdata = {nodeType:4,nodeValue:'0007 & more'};
  const name = element('declarationType', [], {text:'  '});
  name.childNodes.push(cdata);
  const result = projectIe515Declaration(declaration([name]), schema);
  assert.equal(result.tree.children[0].text, '  0007 & more');
});

test('unqualified browser DOM nodes have null namespace and remain supported', () => {
  const root = declaration([leaf('declarationType','EX')]);
  root.namespaceURI = null;
  root.childNodes[0].namespaceURI = null;
  const result = projectIe515Declaration(root,schema);
  assert.equal(result.tree.children[0].text,'EX');
});

test('IE515 projection rejects unknown, attributed, mixed, foreign namespace and wrong sequence', () => {
  const cases = [
    [declaration([leaf('unknown','x')]), /Nežinomas/],
    [declaration([element('declarationType',[],{text:'EX',attributes:[{name:'bogus',value:'1'}]})]), /atributas/],
    [declaration([element('GoodsShipment',[],{text:'not whitespace'})]), /Mišrus/],
    [declaration([element('declarationType',[],{text:'EX',namespaceURI:'urn:foreign'})]), /vardų sritis/],
    [declaration([element('GoodsShipment'),leaf('declarationType','EX')]), /seka/],
  ];
  for(const [node,message] of cases) assert.throws(()=>projectIe515Declaration(node,schema),message);
});

test('IE515 projection rejects too many occurrences without merging documents', () => {
  const field = schema.children.find(child=>child.tag==='declarationType');
  assert.equal(field.max,1);
  assert.throws(()=>projectIe515Declaration(declaration([leaf('declarationType','EX'),leaf('declarationType','EX')]),schema),/Per daug/);
});

test('DTD and entity declarations are refused before DOM parsing', () => {
  assert.throws(()=>readDeclarationXml('<!DOCTYPE IE515 [<!ENTITY x "x">]><IE515/>','x.xml',schema),/DTD/);
});

test('IE515 requires exactly one Declaration element', () => {
  const original = globalThis.DOMParser;
  const root = element('IE515',[declaration([]),declaration([])],{namespaceURI:'http://lrmuitine.lt/mdas/IE515.xsd',attributes:[{name:'xmlns',value:'http://lrmuitine.lt/mdas/IE515.xsd'}]});
  root.children = root.childNodes;
  const doc = {documentElement:root,doctype:null,getElementsByTagName:()=>[]};
  globalThis.DOMParser = class {parseFromString(){return doc;}};
  try{assert.throws(()=>readDeclarationXml('<IE515/>','x.xml',schema),/vieną Declaration/);}
  finally{globalThis.DOMParser=original;}
});

test('IE515 envelope accepts exact known sequence and records omitted paths', () => {
  const attachment = element('Attachment');
  const signature = element('Signature',[],{namespaceURI:'http://www.w3.org/2000/09/xmldsig#'});
  const result = readFake(envelope([attachment,signature],{prefixed:true}));
  assert.deepEqual(result.omitted_paths,[
    'IE515/messageSender[1]','IE515/preparationDateAndTime[1]','IE515/messageIdentification[1]',
    'IE515/Attachment[1]','IE515/Signature[1]',
  ]);
  assert.equal(result.template.children[0].text,'EX');
});

test('IE515 envelope rejects unsupported tags, namespaces, order and counts', () => {
  const attempts = [
    [envelope([element('messageRecipient')]),/Nežinomas/],
    [envelope([element('Attachments')]),/Nežinomas/],
    [envelope([element('Signature',[],{namespaceURI:'urn:spoof'})]),/vardų sritis/],
    [envelope([element('Attachment',[],{namespaceURI:'urn:spoof'})]),/vardų sritis/],
    [envelope([element('Attachment'),element('Attachment'),element('Attachment'),element('Attachment'),
      element('Attachment'),element('Attachment'),element('Attachment'),element('Attachment'),element('Attachment'),element('Attachment')]),/Per daug/],
  ];
  for(const [root,message] of attempts)assert.throws(()=>readFake(root),message);
  const wrongMeta = envelope();
  wrongMeta.children[0].namespaceURI='urn:spoof';
  assert.throws(()=>readFake(wrongMeta),/vardų sritis/);
  const wrongOrder = envelope();
  wrongOrder.childNodes.unshift(wrongOrder.childNodes.splice(2,1)[0]);
  dom(wrongOrder);
  assert.throws(()=>readFake(wrongOrder),/seka/);
  const duplicate = envelope();
  duplicate.childNodes.splice(1,0,leaf('messageSender','OTHER'));
  dom(duplicate);
  assert.throws(()=>readFake(duplicate),/Per daug/);
});

test('IE515 rejects document-level comments and processing instructions', () => {
  for(const nodeType of [7,8])assert.throws(()=>readFake(envelope(),[{nodeType,nodeValue:'outside'}]),/už IE515 elemento ribų/);
});
