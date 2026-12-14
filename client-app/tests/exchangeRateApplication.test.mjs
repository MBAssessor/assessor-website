import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {prepareExchangeRate,applyExchangeRate} from '../src/exchangeRateApplication.js';

const profile=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
const leaf=(tag,text)=>({tag,text,children:[]});
const tree=()=>({tag:'Declaration',text:'',children:[leaf('invoiceCurrency','AFN'),leaf('exchangeRate','1.23456'),leaf('unrelated','RAW-KEEP')]});
const response=()=>({available:true,server_date:'2026-10-16',on:'2026-10-16',currency:'AFN',rate:'75.50519',quote_direction:'FOREIGN_CURRENCY_UNITS_PER_EUR',valid_from:'2026-10-01',valid_to:'2026-10-31',version:'FX-SYNTHETIC',source:{url:'https://www.lrmuitine.lt/official-fixture.html',sha256:'a'.repeat(64)},checked_at:'2026-10-16T07:00:00Z',notice:''});
const legacyProposal=(t,s=profile,r=response())=>({ok:true,beforeTree:t,treeSignature:JSON.stringify(t),schemaSignature:JSON.stringify(s.tree),response:structuredClone(r),on:r.on,currency:r.currency,from:t.children.find(n=>n.tag==='exchangeRate')?.text||'',to:r.rate,requiresConfirmation:true});
function blocked(t,r=response(),s=profile){
 const before=structuredClone(t),source=structuredClone(r),p=prepareExchangeRate(t,s,r);
 assert.equal(p.ok,false);assert.match(p.error,/sutartyje/);assert.strictEqual(p.beforeTree,t);
 assert.deepEqual(t,before);assert.deepEqual(r,source);return p;
}

test('official customs rate cannot replace the actual EX contractual-rate field',()=>{
 const field=profile.tree.children.find(n=>n.tag==='exchangeRate');
 assert.equal(field.de,'14 09 000 000');assert.equal(field.path,'IE515.Declaration.exchangeRate');
 const t=tree(),p=blocked(t);const result=applyExchangeRate(t,profile,p,{confirmed:true});
 assert.equal(result.ok,false);assert.equal(result.changed,false);assert.strictEqual(result.tree,t);
 assert.equal(t.children[1].text,'1.23456');
});
test('absent optional contract rate is not silently created from the official reference',()=>{
 const t=tree();t.children=t.children.filter(n=>n.tag!=='exchangeRate');blocked(t);
 assert.equal(t.children.filter(n=>n.tag==='exchangeRate').length,0);
});
test('explicitly empty contract rate remains raw empty rather than an official FX default',()=>{
 const t=tree();t.children[1].text='';blocked(t);assert.equal(t.children[1].text,'');
});
test('a numerically identical official rate still cannot certify contractual provenance',()=>{
 const t=tree();t.children[1].text=response().rate;blocked(t);
});
test('EUR identity is not authority to populate a contractual-rate field',()=>{
 const t=tree();t.children[0].text='EUR';
 blocked(t,{...response(),currency:'EUR',rate:'1',source:{url:null,sha256:null,rule:'EUR=1 identity'}});
});
test('a pre-fix valid proposal is rechecked and cannot bypass the new guard by confirming',()=>{
 const t=tree(),before=structuredClone(t),p=legacyProposal(t);
 const result=applyExchangeRate(t,profile,p,{confirmed:true});
 assert.equal(result.ok,false);assert.equal(result.changed,false);assert.match(result.error,/sutartyje/);
 assert.strictEqual(result.tree,t);assert.deepEqual(t,before);
});
test('unavailable current-day check or missing currency retains its precise blocking diagnostic',()=>{
 for(const notice of ['Šiandienos patikra nepavyko','Šiai datai kurso nėra']){
  const t=tree(),before=structuredClone(t),p=prepareExchangeRate(t,profile,{...response(),available:false,rate:null,notice});
  assert.equal(p.ok,false);assert.equal(p.error,notice);assert.deepEqual(t,before);
 }
});
test('changing the receiver DE/path cannot disguise the same XML target as a valuation field',()=>{
 for(const property of ['de','path']){
  const s=structuredClone(profile);s.tree.children.find(n=>n.tag==='exchangeRate')[property]='FORGED';
  const t=tree(),before=structuredClone(t),p=prepareExchangeRate(t,s,response());
  assert.equal(p.ok,false);assert.match(p.error,/profilis/);assert.deepEqual(t,before);
 }
});
test('readOnly, busy and stale pre-fix proposals remain nonmutating with the current guard',()=>{
 for(const options of [{readOnly:true},{busy:true}]){
  const t=tree(),before=structuredClone(t),r=applyExchangeRate(t,profile,legacyProposal(t),{...options,confirmed:true});
  assert.equal(r.ok,false);assert.strictEqual(r.tree,t);assert.deepEqual(t,before);
 }
 const t=tree(),p=legacyProposal(t);t.children[2].text='LATER';const before=structuredClone(t);
 const r=applyExchangeRate(t,profile,p,{confirmed:true});assert.equal(r.ok,false);assert.strictEqual(r.tree,t);assert.deepEqual(t,before);
});
