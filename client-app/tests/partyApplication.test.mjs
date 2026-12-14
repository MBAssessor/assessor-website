import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {applyParty,partyFields} from '../src/partyApplication.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/im-ie415-3.10.json',import.meta.url),'utf8'));
const party={name:'Test Organisation',eori:'TEST123',country:'LT',city:'Vilnius',street:'Test 1',postcode:'12345'};
const find=(n,tag)=>n.tag===tag?n:n.children.map(c=>find(c,tag)).find(Boolean);
for(const tag of ['Importer','Exporter','Declarant','Representative'])test(tag+' applies only schema fields, preserving other values and original node',()=>{
 const schema=find(spec.tree,tag);assert(schema);assert(partyFields.includes(tag));
 const node={tag,text:'',children:[{tag:'status',text:'2',children:[]}]};
 const before=JSON.stringify(node),schemaBefore=JSON.stringify(schema);
 const result=applyParty(schema,node,party);
 assert.equal(JSON.stringify(node),before);assert.equal(JSON.stringify(schema),schemaBefore);
 assert.equal(result.next.children.find(c=>c.tag==='status').text,'2');
 assert.equal(result.next.children.find(c=>c.tag==='identificationNumber').text,'TEST123');
 assert(!result.changes.some(c=>c.path.endsWith('/status')));
 assert.deepEqual(applyParty(schema,result.next,party).changes,[]);
 assert.deepEqual(JSON.parse(JSON.stringify(result.next)),result.next);
});
test('empty archive fields retain existing values',()=>{
 const schema=find(spec.tree,'Importer');const original=applyParty(schema,{tag:'Importer',children:[]},party).next;
 const result=applyParty(schema,original,{...party,name:'',eori:'',city:''});
 assert.deepEqual(result.next,original);assert.equal(result.changes.length,0);
});

for (const fid of ['ex-ie515-3.10','tr-cc015c-4.00','tir-cc015c-4.00']) test(fid+' carrier uses shared organisation without injecting address fields',()=>{
 const source=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/'+fid+'.json',import.meta.url),'utf8'));
 const schema=find(source.tree,'Carrier');assert(schema);assert(partyFields.includes('Carrier'));
 const result=applyParty(schema,{tag:'Carrier',children:[]},party);
 assert.deepEqual(result.next.children,[{tag:'identificationNumber',text:party.eori,children:[]}]);
 assert.equal(result.changes.length,1);
});
for (const tag of ['Seller','Buyer']) test(tag+' uses same organisation and schema address',()=>{
 const schema=find(spec.tree,tag);assert(partyFields.includes(tag));
 const result=applyParty(schema,{tag,children:[]},party).next;
 assert.equal(result.children.find(c=>c.tag==='name').text,party.name);
 assert.equal(result.children.find(c=>c.tag==='identificationNumber').text,party.eori);
 assert.equal(result.children.find(c=>c.tag==='Address').children.find(c=>c.tag==='city').text,party.city);
});
