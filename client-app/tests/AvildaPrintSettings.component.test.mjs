import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import vm from 'node:vm';import {createRequire} from 'node:module';import * as print from '../src/emJournalPrint.mjs';import * as scope from '../src/emJournalPrintScope.mjs';
const require=createRequire(new URL('../package.json',import.meta.url));const code=require('esbuild').transformSync(fs.readFileSync(new URL('../src/AvildaPrintSettings.jsx',import.meta.url),'utf8'),{loader:'jsx',format:'cjs'}).code;
function mount(collect){
 let cursor=0;const hooks=[],effects=[];
 const React={createElement:(type,props,...children)=>({type,props:{...props,children}}),useState(initial){const i=cursor++;if(!(i in hooks))hooks[i]=initial;return [hooks[i],v=>hooks[i]=typeof v==='function'?v(hooks[i]):v];},useRef(initial){const i=cursor++;if(!(i in hooks))hooks[i]={current:initial};return hooks[i];},useEffect(fn,deps){const i=cursor++,old=hooks[i];if(old&&deps.every((v,j)=>Object.is(v,old.deps[j])))return;old?.cleanup?.();effects.push(()=>hooks[i]={deps,cleanup:fn()});}};
 const mod={exports:{}};vm.runInNewContext(code,{module:mod,exports:mod.exports,AbortController,document:{},require:n=>n==='react'?React:n==='./emJournalPrint.mjs'?print:n==='./emJournalPrintScope.mjs'?scope:assert.fail(n)});
 const props={onCollect:collect,onChange(){},value:print.defaultPrintSettings()},draw=()=>{cursor=0;const tree=mod.exports.default(props);while(effects.length)effects.shift()();return tree;};
 const nodes=(tree,type)=>{const out=[];function walk(n){if(Array.isArray(n))return n.forEach(walk);if(!n||typeof n!=='object')return;if(n.type===type)out.push(n);walk(n.props?.children);}walk(tree);return out;};
 const text=n=>Array.isArray(n)?n.map(text).join(''):n&&typeof n==='object'?text(n.props?.children):n==null||typeof n==='boolean'?'':String(n);
 const button=(tree,name)=>{const found=nodes(tree,'button').find(n=>text(n)===name);assert.ok(found,name);return found;};
 return {draw,nodes,text,button,props,unmount:()=>hooks.forEach(h=>h?.cleanup?.())};
}
test('full print uses A3 without modifying saved A4 preference and reports exact prepared count',async()=>{
 const u=mount(async()=>({headers:['LRN'],rows:[['1'],['2'],['3']],total:3}));let t=u.draw();await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();
 assert.match(u.text(t),/Spaudiniui paruošta įrašų: 3/);const html=u.nodes(t,'iframe')[0].props.srcDoc;
 assert.ok(decodeURIComponent(html).includes('"paper":"A3"'));assert.equal(u.props.value.paper,'A4');
});
test('unmount cancels collection and late response does not create a print preview',async()=>{
 let resolve,signal;const wait=new Promise(r=>resolve=r),u=mount(s=>{signal=s;return wait;});let t=u.draw();const pending=u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.equal(u.button(t,'Visi pagal filtrą · A3').props.disabled,true);
 u.unmount();assert.equal(signal.aborted,true);resolve({headers:['X'],rows:[['late']],total:1});await pending;t=u.draw();assert.equal(u.nodes(t,'iframe').length,0);
});
test('server limit error yields no partial printable content',async()=>{
 const u=mount(async()=>{throw new Error('Dalinis rezultatas nespausdinamas.');});let t=u.draw();await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.match(u.text(t),/Dalinis rezultatas nespausdinamas/);assert.equal(u.nodes(t,'iframe').length,0);
});
test('an over-limit collection clears an earlier successful preview and cannot leave a stale print button',async()=>{
 let attempt=0;const u=mount(async()=>{if(attempt++===0)return {headers:['LRN'],rows:[['previous']],total:1};throw Error('Dalinis rezultatas nespausdinamas.');});
 const saved=JSON.stringify(u.props.value);let t=u.draw();await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.equal(u.nodes(t,'iframe').length,1);
 await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.equal(u.nodes(t,'iframe').length,0);assert.equal(u.nodes(t,'button').filter(b=>u.text(b)==='Spausdinti').length,0);assert.equal(JSON.stringify(u.props.value),saved);
});

test('large daily selection requires review before any request; continuing is explicit and profiles remain unchanged',async()=>{
 let calls=0,allow;const u=mount(async(s,p,options)=>{calls++;allow=options.allowLarge;return {headers:['X'],rows:[['ok']],total:1};});u.props.printScope={filters:{q:'',status:'',date_from:'2026-10-20',date_to:'2026-10-22',reading:'all',sort:'lrn',direction:'asc'},total:600};const before=JSON.stringify(u.props.value);
 let t=u.draw();await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.equal(calls,0);assert.match(u.text(t),/Patikrinkite spaudinio apimtį/);await u.button(t,'Grįžti prie filtrų').props.onClick();t=u.draw();assert.equal(calls,0);
 await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();await u.button(t,'Suprantu apimtį – ruošti A3').props.onClick();assert.equal(calls,1);assert.equal(allow,true);assert.equal(JSON.stringify(u.props.value),before);
});
test('unbounded dates need review and a changed scope invalidates approval and old preview',async()=>{
 let calls=0;const u=mount(async()=>{calls++;return {headers:['X'],rows:[['old']],total:1};});u.props.printScope={filters:{q:'ABC',status:'',date_from:'',date_to:'',reading:'all',sort:'lrn',direction:'asc'},total:4};let t=u.draw();await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.equal(calls,0);assert.match(u.text(t),/Laikotarpis neapribotas/);
 u.props.printScope={...u.props.printScope,total:null};t=u.draw();t=u.draw();assert.equal(u.button(t,'Visi pagal filtrą · A3').props.disabled,true);assert.equal(u.nodes(t,'iframe').length,0);
});
test('fresh snapshot count growth asks for review without creating a stale or partial preview',async()=>{
 const u=mount(async()=>{throw Object.assign(Error('padaugėjo'),{printTotal:700});});u.props.printScope={filters:{q:'',status:'',date_from:'2026-10-20',date_to:'2026-10-20',reading:'all',sort:'lrn',direction:'asc'},total:400};let t=u.draw();await u.button(t,'Visi pagal filtrą · A3').props.onClick();t=u.draw();assert.match(u.text(t),/700/);assert.match(u.text(t),/Patikrinkite spaudinio apimtį/);assert.equal(u.nodes(t,'iframe').length,0);
});
