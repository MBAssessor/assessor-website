import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {transformWithEsbuild} from 'vite';
const url=new URL('../src/pages/Drafts/PreparationMassFreshness.tsx',import.meta.url);
const result=await transformWithEsbuild(fs.readFileSync(url,'utf8'),url.pathname,{loader:'tsx',format:'cjs',jsx:'automatic',target:'es2022'});
const compiled={exports:{}};vm.runInNewContext(result.code,{module:compiled,exports:compiled.exports,require:createRequire(url)});
const {default:Component,validMassFreshness}=compiled.exports;
const render=value=>renderToStaticMarkup(React.createElement(Component,{value}));
function value(){return {contract_version:1,scope:'mass_history_sources_and_structural_correspondence',state:'current',
  applies:1,reasons:[],business_rules_checked:false,ready_for_submission:false,handoff_available:false,
  items:[{goods_item_number:1,field:'net_weight',document_id:7,source_literal:'1,25',saved_literal:'+01.2500',state:'current',reasons:[]}]};}
test('current evidence shows original and preserved literal without granting approval',()=>{
  const v=value(),before=structuredClone(v),html=render(v);assert.equal(validMassFreshness(v),true);
  for(const s of ['1,25','+01.2500','Dokumentas','istorinis susiejimas','nepatvirtina'])assert.ok(html.includes(s),s);
  assert.ok(!html.includes('<button')&&!html.includes('<input'));assert.deepEqual(v,before);
});
test('stale unavailable and absent histories state distinct limits',()=>{
  const v=value();v.state='stale';v.items[0].state='stale';assert.ok(render(v).includes('Reikia naujos peržiūros'));
  v.state='unavailable';v.items=[];assert.ok(render(v).includes('blokuoja patvirtinimą'));
  v.state='not_applicable';v.applies=0;assert.ok(render(v).includes('Ranka įrašytų masių'));
  assert.equal(render(undefined),'');
});
for(const [label,change] of [['readiness',v=>v.ready_for_submission=true],['state object',v=>v.state={}],
  ['literal object',v=>v.items[0].source_literal={}],['unsafe number',v=>v.items[0].goods_item_number='1'],
  ['unknown field',v=>v.items[0].field='quantity'],['missing array',v=>v.items=null]]) {
  test(`invalid ${label} fails closed`,()=>{const v=value();change(v);assert.equal(validMassFreshness(v),false);assert.ok(render(v).includes('nepatikrintas'));});
}
