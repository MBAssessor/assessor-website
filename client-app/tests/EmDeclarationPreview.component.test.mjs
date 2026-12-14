import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
const require=createRequire(new URL('../package.json',import.meta.url));
const code=require('esbuild').transformSync(fs.readFileSync(new URL('../src/EmDeclarationPreview.jsx',import.meta.url),'utf8'),{loader:'jsx',format:'cjs'}).code;
const session={id:7,client_id:3},record={id:11,client_id:3,record_type:'EX',lrn:'LRN-11',mrn:null};
const detail=(extra={})=>({...record,status:'draft',reference_no:null,customs_office_code:null,procedure_code:null,created_at:null,updated_at:null,
 consignor_snapshot_json:{name:'Siuntėjas A',eori:'LT123'},consignee_snapshot_json:null,declarant_snapshot_json:{},carrier_snapshot_json:{name:'Vežėjas A'},...extra});
const versions=()=>[{id:81,version_no:1,status:'draft'},{id:83,version_no:3,status:'frozen'},{id:82,version_no:2,status:'validated'}];
const tick=async()=>{for(let i=0;i<4;i++)await new Promise(setImmediate);};
function mount(extra={}){
 const hooks=[],effects=[],calls=[];let cursor=0;
 const React={Fragment:'Fragment',createElement:(type,props,...children)=>({type,props:{...props,children}}),
  useState(initial){const i=cursor++;if(!(i in hooks))hooks[i]=typeof initial==='function'?initial():initial;return[hooks[i],v=>hooks[i]=typeof v==='function'?v(hooks[i]):v];},
  useEffect(f,deps){const i=cursor++,old=hooks[i];if(old&&deps.every((value,j)=>Object.is(value,old.deps[j])))return;effects.push(()=>{old?.cleanup?.();hooks[i]={deps,cleanup:f()};});}};
 const module={exports:{}};
 vm.runInNewContext(code,{module,exports:module.exports,AbortController,require:n=>n==='react'?React:n==='./api'?{api:(url,options)=>new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}))}:n==='./TemplateVersionView'?'VersionView':assert.fail(n)});
 const props={session,record,...extra},flush=()=>{while(effects.length)effects.shift()();};
 const draw=(runEffects=true)=>{cursor=0;const tree=module.exports.default(props);if(runEffects)flush();return tree;};
 const nodes=(tree,type)=>{const out=[];function walk(x){if(Array.isArray(x))return x.forEach(walk);if(!x||typeof x!=='object')return;if(x.type===type)out.push(x);if(typeof x.type==='function')walk(x.type(x.props));else walk(x.props?.children);}walk(tree);return out;};
 const text=x=>Array.isArray(x)?x.map(text).join(''):x&&typeof x==='object'?typeof x.type==='function'?text(x.type(x.props)):text(x.props?.children):x==null?'':String(x);
 return{props,draw,flush,calls,nodes,text,unmount:()=>hooks.forEach(h=>h?.cleanup?.())};
}
async function load(h,d=detail(),v=versions(),start=0){h.calls[start].resolve(d);h.calls[start+1].resolve(v);await tick();return h.draw();}

test('loads exactly two read-only scoped endpoints; renders saved fields and four party snapshots',async()=>{
 const h=mount();h.draw();assert.deepEqual(h.calls.map(c=>c.url),['/api/records/11','/api/records/11/dataset']);
 for(const call of h.calls){assert.equal(call.options.method,'GET');assert.equal(call.options.body,undefined);assert.ok(call.options.signal);}
 const view=await load(h),text=h.text(view);assert.match(text,/LRN-11/);assert.match(text,/Siuntėjas A/);assert.match(text,/Vežėjas A/);assert.match(text,/Nenurodyta/);assert.match(text,/Duomenys neišsaugoti/);
 for(const name of ['Siuntėjas','Gavėjas','Deklarantas','Vežėjas'])assert.ok(h.nodes(view,'section').some(n=>n.props['aria-label']===name+' · išsaugoti duomenys'));
 assert.equal(h.calls.length,2);assert.equal(h.nodes(view,'form').length,0);
});
test('uses highest version number, keeps selection local, mounts readonly version view and rejects unknown version IDs',async()=>{
 const h=mount();h.draw();let view=await load(h);let child=h.nodes(view,'VersionView')[0];assert.equal(child.props.datasetId,83);assert.equal(child.props.latestId,83);assert.equal(child.props.canCopy,false);assert.equal(child.props.record.id,record.id);
 h.nodes(view,'select')[0].props.onChange({target:{value:'81'}});view=h.draw();child=h.nodes(view,'VersionView')[0];assert.equal(child.props.datasetId,81);assert.equal(child.props.latestId,83);
 h.nodes(view,'select')[0].props.onChange({target:{value:'999'}});assert.equal(h.nodes(h.draw(),'VersionView')[0].props.datasetId,81);assert.equal(h.calls.length,2);
});
test('empty versions produce an explicit empty state without mounting any version fetcher',async()=>{
 const h=mount();h.draw();const view=await load(h,detail(),[]);assert.match(h.text(view),/Išsaugotų duomenų versijų nėra/);assert.equal(h.nodes(view,'VersionView').length,0);
});
test('cross-client, record ID/type, malformed snapshots and invalid or duplicate versions expose no returned data',async()=>{
 const cases=[{d:detail({client_id:9})},{d:detail({id:12})},{d:detail({record_type:'IM'})},{d:detail({carrier_snapshot_json:['BAD']})},
  {v:[{id:81,version_no:1,status:'draft',record_id:12}]},{v:[{id:81,version_no:1,status:'draft',client_id:9}]},
  {v:[{id:-1,version_no:1,status:'draft'}]},{v:[...versions(),versions()[0]]},{v:[{id:80,version_no:0,status:'draft'}]},{v:{items:versions()}}];
 for(const item of cases){const h=mount();h.draw();const view=await load(h,{...(item.d||detail()),lrn:'SECRET_MISMATCH'},item.v??versions());assert.equal(h.nodes(view,'VersionView').length,0);assert.doesNotMatch(h.text(view),/SECRET_MISMATCH/);assert.match(h.text(view),/Nepavyko patikrinti/);}
});
test('missing/wrong session scope prevents both requests',()=>{
 for(const extra of [{session:null},{session:{id:7,client_id:9}},{record:{...record,id:'11'}},{session:{id:0,client_id:3}}]){
  const h=mount(extra),view=h.draw();assert.equal(h.calls.length,0);assert.equal(view.props.role,'alert');
 }
});
test('record change hides previous detail before effect cleanup and aborts prior requests',async()=>{
 const h=mount();h.draw();let view=await load(h);assert.match(h.text(view),/Siuntėjas A/);
 h.props.record={...record,id:12};view=h.draw(false);assert.doesNotMatch(h.text(view),/Siuntėjas A/);assert.equal(h.nodes(view,'VersionView').length,0);h.flush();assert.equal(h.calls[0].options.signal.aborted,true);assert.equal(h.calls.length,4);
 view=await load(h,detail({id:12,lrn:'LRN-12'}),[{id:84,record_id:12,version_no:1,status:'draft'}],2);assert.match(h.text(view),/LRN-12/);
});
test('late responses from an aborted record and late unmounted responses cannot paint data',async()=>{
 const h=mount();h.draw();h.props.record={...record,id:12};h.draw();assert.equal(h.calls[0].options.signal.aborted,true);
 await load(h,detail({id:12,lrn:'CURRENT'}),[],2);h.calls[0].resolve(detail({lrn:'STALE_SECRET'}));h.calls[1].resolve(versions());await tick();assert.doesNotMatch(h.text(h.draw()),/STALE_SECRET/);assert.match(h.text(h.draw()),/CURRENT/);
 const closed=mount();closed.draw();closed.unmount();assert.equal(closed.calls[0].options.signal.aborted,true);closed.calls[0].resolve(detail({lrn:'LATE_SECRET'}));closed.calls[1].resolve(versions());await tick();assert.doesNotMatch(closed.text(closed.draw(false)),/LATE_SECRET/);
});
test('401/403 render safe session errors, abort companion request, and never render server message content',async()=>{
 for(const status of [401,403]){const h=mount();h.draw();h.calls[0].reject({status,message:'SERVER_SECRET'});await tick();let view=h.draw();assert.match(h.text(view),/Seansas pasibaigė/);assert.doesNotMatch(h.text(view),/SERVER_SECRET/);assert.equal(h.calls[1].options.signal.aborted,true);h.calls[1].resolve(versions());await tick();view=h.draw();assert.equal(h.nodes(view,'VersionView').length,0);}
});
test('changing the worker remount scope hides existing detail immediately and fetches fresh data',async()=>{
 const h=mount();h.draw();await load(h);h.props.session={...session,id:8};const view=h.draw(false);assert.equal(h.nodes(view,'VersionView').length,0);assert.doesNotMatch(h.text(view),/Siuntėjas A/);h.flush();assert.equal(h.calls.length,4);assert.equal(h.calls[0].options.signal.aborted,true);
});
test('explicit retry requests both sources again with no automatic retry or writes',async()=>{
 const h=mount();h.draw();h.calls[1].reject({status:500,message:'SERVER_SECRET'});await tick();let view=h.draw();assert.equal(h.calls.length,2);assert.doesNotMatch(h.text(view),/SERVER_SECRET/);h.nodes(view,'button')[0].props.onClick();h.draw();assert.equal(h.calls.length,4);view=await load(h,detail(),[],2);assert.match(h.text(view),/LRN-11/);for(const call of h.calls)assert.equal(call.options.method,'GET');
});
