import test from 'node:test';import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';import {createRequire} from 'node:module';import vm from 'node:vm';
import * as contract from '../src/emJournalContract.mjs';
const require=createRequire(new URL('../package.json',import.meta.url));
const code=require('esbuild').transformSync(readFileSync(new URL('../src/MessageReading.jsx',import.meta.url),'utf8'),{loader:'jsx',format:'cjs'}).code;
const tick=async()=>{for(let i=0;i<4;i++)await new Promise(setImmediate)};
function mount(){
 const hooks=[],effects=[],calls=[],changes=[];let cursor=0,reloads=0;
 const React={createElement:(type,props,...children)=>({type,props:{...props,children}}),
  useState(initial){const i=cursor++;if(!(i in hooks))hooks[i]=typeof initial==='function'?initial():initial;return[hooks[i],v=>{hooks[i]=typeof v==='function'?v(hooks[i]):v}]},
  useEffect(f,deps){const i=cursor++,old=hooks[i];if(old&&deps.every((v,j)=>Object.is(v,old.deps[j])))return;old?.cleanup?.();effects.push(()=>hooks[i]={deps,cleanup:f()})}};
 const api=(url,options)=>new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}));const mod={exports:{}};
 vm.runInNewContext(code,{module:mod,exports:mod.exports,require:n=>n==='react'?React:n==='./api'?{api}:n==='./emJournalContract.mjs'?contract:assert.fail(n)});
 const props={session:{id:1,client_id:1},rid:10,sid:42,message:{id:52,sha256:'a'.repeat(64)},reading:{is_read:false,revision:0},onChanged:x=>changes.push(x),onReload:()=>reloads++};
 const draw=()=>{cursor=0;const tree=mod.exports.default(props);while(effects.length)effects.shift()();return tree};
 const nodes=(tree,type)=>{const out=[];function walk(n){if(Array.isArray(n))return n.forEach(walk);if(!n||typeof n!=='object')return;if(n.type===type)out.push(n);walk(n.props?.children)}walk(tree);return out};
 const unmount=()=>hooks.forEach(h=>h?.cleanup?.());
 return {draw,nodes,calls,changes,unmount,props,get reloads(){return reloads}};
}
const receipt={client_id:1,actor_user_id:1,record_id:10,submission_id:42,message_id:52,sha256:'a'.repeat(64),is_read:true,revision:1};
test('opening does not write; explicit mark sends actor/message/SHA/revision and waits for receipt',async()=>{
 const u=mount();let tree=u.draw();assert.equal(u.calls.length,0);u.nodes(tree,'button')[0].props.onClick();tree=u.draw();
 assert.equal(u.nodes(tree,'button')[0].props.disabled,true);assert.deepEqual(u.changes,[]);
 assert.equal(u.calls[0].options.method,'PUT');assert.equal(JSON.parse(u.calls[0].options.body).expected_actor_user_id,1);
 u.calls[0].resolve(receipt);await tick();assert.deepEqual(u.changes,[{is_read:true,revision:1}]);
});
test('conflict/uncertain result blocks repeat until explicit reload',async()=>{
 for(const status of [409,503]){const u=mount();u.nodes(u.draw(),'button')[0].props.onClick();u.calls[0].reject({status});await tick();const tree=u.draw();
  assert.equal(u.nodes(tree,'button')[0].props.disabled,true);assert.equal(u.nodes(tree,'p')[0].props.role,'alert');assert.deepEqual(u.changes,[]);
  u.nodes(tree,'button')[0].props.onClick();assert.equal(u.calls.length,1);u.nodes(tree,'button')[1].props.onClick();assert.equal(u.reloads,1);}
});
test('wrong actor or stale receipt is not shown as saved; late response after selection change ignored',async()=>{
 for(const patch of [{actor_user_id:2},{revision:2},{is_read:false},{message_id:50}]){const u=mount();u.nodes(u.draw(),'button')[0].props.onClick();u.calls[0].resolve({...receipt,...patch});await tick();assert.deepEqual(u.changes,[]);assert.equal(u.nodes(u.draw(),'p')[0].props.role,'alert');}
 const u=mount();u.nodes(u.draw(),'button')[0].props.onClick();u.unmount();u.calls[0].resolve(receipt);await tick();assert.deepEqual(u.changes,[]);
});
test('read marker can explicitly become unread',async()=>{
 const u=mount();u.props.reading={is_read:true,revision:1};u.nodes(u.draw(),'button')[0].props.onClick();
 assert.equal(JSON.parse(u.calls[0].options.body).is_read,false);u.calls[0].resolve({...receipt,is_read:false,revision:2});await tick();assert.deepEqual(u.changes,[{is_read:false,revision:2}]);
});
