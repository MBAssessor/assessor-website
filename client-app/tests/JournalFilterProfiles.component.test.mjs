import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';import {createRequire} from 'node:module';import vm from 'node:vm';
import * as profiles from '../src/emJournalFilterProfiles.mjs';
import * as columns from '../src/emJournalColumns.mjs';
const require=createRequire(new URL('../package.json',import.meta.url));
const code=require('esbuild').transformSync(readFileSync(new URL('../src/JournalFilterProfiles.jsx',import.meta.url),'utf8'),{loader:'jsx',format:'cjs'}).code;
const id='11111111-1111-4111-8111-111111111111',session={id:1,client_id:1};
const empty=()=>({format:'em_journal_filters_v1',revision:0,client_id:1,actor_user_id:1,profiles:[],active_profile_id:null});
const tick=async()=>{for(let i=0;i<4;i++)await new Promise(setImmediate)};
function mount(document=empty()){
 const hooks=[],effects=[],calls=[],applied=[];let cursor=0;const busy=[];
 const React={createElement:(type,props,...children)=>({type,props:{...props,children}}),useState(initial){const i=cursor++;if(!(i in hooks))hooks[i]=typeof initial==='function'?initial():initial;return[hooks[i],v=>hooks[i]=typeof v==='function'?v(hooks[i]):v]},useRef(initial){const i=cursor++;return hooks[i]??={current:initial};},useEffect(f,deps){const i=cursor++,old=hooks[i];if(old&&deps&&deps.every((v,j)=>Object.is(v,old.deps[j])))return;old?.cleanup?.();effects.push(()=>hooks[i]={deps,cleanup:f()})}};
 const api=(url,options)=>new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}));const mod={exports:{}};
 vm.runInNewContext(code,{module:mod,exports:mod.exports,crypto:{randomUUID:()=>id},require:n=>n==='react'?React:n==='./api'?{api}:n==='./AvildaProfileManager'?'AvildaProfileManager':n==='./emJournalColumns.mjs'?columns:n==='./emJournalFilterProfiles.mjs'?profiles:assert.fail(n)});
 const props={session,initialDocument:document,filters:{...profiles.defaultFilters(),reading:'read'},columns:columns.defaultColumns(),settings:profiles.defaultSettings(),onApply:x=>applied.push(x),onBusy:x=>busy.push(x)};
 const draw=()=>{cursor=0;const tree=mod.exports.default(props);while(effects.length)effects.shift()();return tree};
 const nodes=(tree,type)=>{const out=[];function walk(n){if(Array.isArray(n))return n.forEach(walk);if(!n||typeof n!=='object')return;if(n.type===type)out.push(n);walk(n.props?.children)}walk(tree);return out};
 const text=n=>Array.isArray(n)?n.map(text).join(''):n&&typeof n==='object'?text(n.props?.children):n==null?'':String(n);
 const button=(tree,label)=>{const found=nodes(tree,'button').find(n=>text(n)===label);assert.ok(found,label);return found};
 return{draw,nodes,button,calls,applied,busy,props,unmount:()=>hooks.forEach(h=>h?.cleanup?.())};
}
async function beginSave(u){let tree=u.draw();u.button(tree,'Išsaugoti').props.onClick();tree=u.draw();u.nodes(tree,'AvildaProfileManager')[0].props.onSave({id:null,name:'Skaityti',filters:u.props.filters,settings:u.props.settings,columns:u.props.columns});return u.calls[0];}
const receipt=body=>({format:'em_journal_filters_v1',revision:body.expected_revision+1,client_id:1,actor_user_id:1,profiles:body.profiles,active_profile_id:body.active_profile_id});
test('explicit named save waits for bound receipt; no automatic opening writes',async()=>{
 const u=mount();u.draw();assert.equal(u.calls.length,0);const call=await beginSave(u),body=JSON.parse(call.options.body);
 assert.equal(body.expected_actor_user_id,1);assert.equal(body.profiles[0].filters.reading,'read');assert.equal(u.applied.length,0);
 assert.equal(u.nodes(u.draw(),'select')[0].props.disabled,true);call.resolve(receipt(body));await tick();const tree=u.draw();
 assert.equal(u.nodes(tree,'select')[0].props.value,id);assert.equal(u.applied[0].reading,'read');assert.deepEqual(u.busy,[true,false]);
});
test('selection persisted and applied after receipt; default reset retains named profiles',async()=>{
 const d=receipt({expected_revision:0,profiles:[{id,name:'Skaityti',filters:{...profiles.defaultFilters(),reading:'read'}}],active_profile_id:id});
 const u=mount(d);u.nodes(u.draw(),'select')[0].props.onChange({target:{value:''}});const call=u.calls[0],body=JSON.parse(call.options.body);
 assert.equal(body.active_profile_id,null);assert.equal(body.profiles.length,1);assert.equal(u.applied.length,0);call.resolve(receipt(body));await tick();assert.equal(u.applied[0].reading,'all');
});
test('uncertain/conflicting save blocks repeat; explicit reload reconciles without another PUT',async()=>{
 for(const status of [409,503]){const u=mount();const call=await beginSave(u);call.reject({status});await tick();let tree=u.draw();assert.equal(u.nodes(tree,'p')[0].props.role,'alert');
  assert.equal(u.button(tree,'Išsaugoti').props.disabled,true);assert.equal(u.applied.length,0);u.button(tree,'Profiliai').props.onClick();u.calls[1].resolve(receipt(JSON.parse(call.options.body)));await tick();tree=u.draw();assert.equal(u.nodes(tree,'select')[0].props.value,id);assert.equal(u.calls.length,2);assert.equal(u.calls[1].options,undefined);}
});
test('wrong actor and late response after unmount cannot apply a profile',async()=>{
 const u=mount();const call=await beginSave(u);call.resolve({...receipt(JSON.parse(call.options.body)),actor_user_id:2});await tick();assert.equal(u.applied.length,0);assert.equal(u.nodes(u.draw(),'p')[0].props.role,'alert');
 const old=mount();const pending=await beginSave(old);old.unmount();pending.resolve(receipt(JSON.parse(pending.options.body)));await tick();assert.equal(old.applied.length,0);
});
