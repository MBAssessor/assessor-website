import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import * as filters from '../src/emJournalFilterProfiles.mjs';
import * as selection from '../src/avildaFilterSelection.mjs';
const require=createRequire(new URL('../package.json',import.meta.url));
const code=require('esbuild').transformSync(fs.readFileSync(new URL('../src/AvildaFilterPanel.jsx',import.meta.url),'utf8'),{loader:'jsx',format:'cjs'}).code;
const plain=x=>JSON.parse(JSON.stringify(x));
function render(value=filters.defaultFilters(),busy=false){
 const changes=[],module={exports:{}},React={createElement:(type,props,...children)=>({type,props:{...props,children}})};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='react'?React:name==='./emJournalFilterProfiles.mjs'?filters:name==='./avildaFilterSelection.mjs'?selection:name.endsWith('.css')?{}:assert.fail('Unexpected dependency '+name)});
 const tree=module.exports.default({value,busy,onChange:next=>changes.push(next)});
 function nodes(type){const out=[];function walk(x){if(Array.isArray(x))return x.forEach(walk);if(!x||typeof x!=='object')return;if(x.type===type)out.push(x);walk(x.props?.children);}walk(tree);return out;}
 const text=x=>Array.isArray(x)?x.map(text).join(''):x&&typeof x==='object'?text(x.props?.children):x==null?'':String(x);
 return{tree,nodes,text,changes};
}
test('none is independent of sort/direction and clear preserves them without mutating the source',()=>{
 for(const sort of ['created_at','updated_at','lrn','mrn','last_message_at'])for(const direction of ['asc','desc']){
  const value={...filters.defaultFilters(),sort,direction};assert.equal(selection.hasFilterSelection(value),false);
  const draft={...value,q:'LRN-1',status:'draft',date_from:'2026-10-01',date_to:'2026-10-24',reading:'unread'},before=JSON.stringify(draft);
  assert.deepEqual(selection.clearFilterSelection(draft),value);assert.equal(JSON.stringify(draft),before);
 }
});
test('each of the five supported selection fields enables custom selection',()=>{
 for(const [key,value] of [['q','ABC'],['status','accepted'],['date_from','2026-10-01'],['date_to','2026-10-24'],['reading','read']])assert.equal(selection.hasFilterSelection({...filters.defaultFilters(),[key]:value}),true);
});
test('date rules remain the existing exact-date/ordered-range contract; clearing repairs invalid draft dates',()=>{
 for(const patch of [{date_from:'2026-02-30'},{date_to:'2026-13-01'},{date_from:'2026-10-24',date_to:'2026-10-01'}]){
  const value={...filters.defaultFilters(),...patch};assert.throws(()=>filters.validateFilters(value));assert.equal(selection.hasFilterSelection(value),true);assert.deepEqual(selection.clearFilterSelection(value),filters.defaultFilters());
 }
 assert.doesNotThrow(()=>filters.validateFilters({...filters.defaultFilters(),date_from:'2024-02-29',date_to:'2024-02-29'}));
 assert.throws(()=>selection.clearFilterSelection({...filters.defaultFilters(),unexpected:'field'}));
 assert.throws(()=>selection.clearFilterSelection({...filters.defaultFilters(),sort:'unsupported'}));
});
test('default dropdown shows none and both unverified Avilda options are disabled TODO',()=>{
 const h=render({...filters.defaultFilters(),sort:'mrn',direction:'asc'}),select=h.nodes('select')[0];assert.equal(select.props.value,'none');
 const options=h.nodes('option').filter(n=>['avilda_start','avilda_start_open'].includes(n.props.value));assert.equal(options.length,2);
 for(const option of options){assert.equal(option.props.disabled,true);assert.match(h.text(option),/TODO/);}
 assert.equal(h.changes.length,0);select.props.onChange({target:{value:'avilda_start'}});assert.equal(h.changes.length,0);
});
test('custom dropdown clear sends full existing-contract filter copy, preserving current order',()=>{
 const value={...filters.defaultFilters(),sort:'lrn',direction:'asc',q:'ABC',reading:'read'},h=render(value),select=h.nodes('select')[0];
 assert.equal(select.props.value,'custom');assert.ok(h.nodes('option').some(n=>h.text(n)==='Web Assessor atranka'));
 select.props.onChange({target:{value:'none'}});assert.deepEqual(plain(h.changes),[{...filters.defaultFilters(),sort:'lrn',direction:'asc'}]);assert.equal(value.q,'ABC');
});
test('each field edits only itself and carries all seven keys including sort/direction',()=>{
 const value={...filters.defaultFilters(),sort:'updated_at',direction:'asc',q:'original'};
 for(const [kind,index,key,next] of [['input',0,'q','new LRN'],['select',1,'status','submitted'],['input',1,'date_from','2026-10-01'],['input',2,'date_to','2026-10-24'],['select',2,'reading','unread']]){
  const h=render(value);h.nodes(kind)[index].props.onChange({target:{value:next}});assert.deepEqual(plain(h.changes),[{...value,[key]:next}]);assert.equal(Object.keys(h.changes[0]).length,7);
 }
});
test('busy fieldsets and explicit event guards prevent changes, including selecting no filter',()=>{
 const h=render({...filters.defaultFilters(),q:'keep'},true);assert.equal(h.nodes('fieldset').length,2);for(const n of h.nodes('fieldset'))assert.equal(n.props.disabled,true);
 for(const n of [...h.nodes('input'),...h.nodes('select')])n.props.onChange({target:{value:'none'}});assert.equal(h.changes.length,0);
});
test('Lithuanian process labels, UTC creation date explanation and invalid draft feedback are explicit',()=>{
 const h=render({...filters.defaultFilters(),date_from:'2026-10-24',date_to:'2026-10-01'}),text=h.text(h.tree);
 for(const word of ['Juodraštis','Patikrinta','Užfiksuota','Pateikta','Priimta','Atmesta','Uždaryta'])assert.ok(text.includes(word));
 assert.match(text,/deklaracijos sukūrimo laikui UTC, ne pranešimo gavimo datai/);assert.ok(h.nodes('p').some(n=>n.props.role==='alert'));
 assert.equal(h.changes.length,0);assert.equal(h.nodes('input')[0].props.maxLength,200);
});
