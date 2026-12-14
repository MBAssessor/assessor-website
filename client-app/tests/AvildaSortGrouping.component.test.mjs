import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import * as reference from '../src/avildaEmReference.mjs';
const require=createRequire(new URL('../package.json',import.meta.url));
const code=require('esbuild').transformSync(fs.readFileSync(new URL('../src/AvildaSortGrouping.jsx',import.meta.url),'utf8'),{loader:'jsx',format:'cjs'}).code;
function mount(filters={sort:'last_message_at',direction:'desc'}) {
 const hooks=[],effects=[],changes=[],popup=[];let cursor=0;
 const React={
  createElement(type,props,...children){if(props?.ref)props.ref.current={focus(){}};return {type,props:{...props,children}};},
  useState(initial){const i=cursor++;if(!(i in hooks))hooks[i]=initial;return [hooks[i],v=>{hooks[i]=typeof v==='function'?v(hooks[i]):v;}];},
  useRef(initial){const i=cursor++;if(!(i in hooks))hooks[i]={current:initial};return hooks[i];},
  useId(){cursor++;return 'sort-test';},
  useEffect(fn,deps){const i=cursor++,old=hooks[i];if(old&&deps.every((v,j)=>Object.is(v,old.deps[j])))return;old?.cleanup?.();effects.push(()=>{hooks[i]={deps,cleanup:fn()};});}
 };
 const mod={exports:{}};
 vm.runInNewContext(code,{module:mod,exports:mod.exports,require:n=>n==='react'?React:n==='./avildaEmReference.mjs'?reference:n.endsWith('.css')?{}:assert.fail(n)});
 const props={filters,onChange:(...v)=>changes.push(v),onPickerOpenChange:v=>popup.push(v)};
 const draw=()=>{cursor=0;const t=mod.exports.default(props);while(effects.length)effects.shift()();return t;};
 const nodes=(t,type)=>{const found=[];function walk(n){if(Array.isArray(n))return n.forEach(walk);if(!n||typeof n!=='object')return;if(n.type===type)found.push(n);walk(n.props?.children);}walk(t);return found;};
 const text=n=>Array.isArray(n)?n.map(text).join(''):n&&typeof n==='object'?text(n.props?.children):n==null||typeof n==='boolean'?'':String(n);
 const button=(t,label)=>{const n=nodes(t,'button').find(n=>n.props['aria-label']===label||text(n)===label);assert.ok(n,label);return n;};
 return {props,draw,nodes,text,button,changes,popup,unmount:()=>hooks.forEach(h=>h?.cleanup?.())};
}
test('existing rule is rendered unchanged, grouping and all unconfirmed actions remain disabled TODO',()=>{
 const u=mount({sort:'mrn',direction:'asc'}),t=u.draw();assert.match(u.text(t),/MRNDidėjimo/);assert.match(u.text(t),/TODO · Dar neprijungta/);
 for(const name of ['Grupavimo laukas — TODO','Patvirtinti grupavimą — TODO','Pridėti grupavimo antraštę — TODO','Pašalinti grupavimo antraštę — TODO'])assert.equal(u.button(t,name).props.disabled,true);
 assert.equal(u.nodes(t,'input').find(n=>n.props.type==='checkbox').props.disabled,true);assert.equal(u.changes.length,0);
 assert.equal(u.button(t,'Patvirtinti rūšiavimo taisyklę').props.disabled,true);
});
test('field and direction remain staged until checkmark; only the two existing values are emitted',()=>{
 const original={sort:'mrn',direction:'desc'},u=mount(original);let t=u.draw();u.button(t,'Rūšiavimo laukas').props.onClick();t=u.draw();
 const options=u.nodes(t,'button').filter(n=>n.props.role==='option');assert.equal(options.length,22);assert.equal(options.filter(n=>!n.props.disabled).length,5);
 u.button(t,'Numeris (LRN)').props.onClick();t=u.draw();assert.equal(u.changes.length,0);
 u.nodes(t,'select').find(n=>n.props['aria-label']==='Rūšiavimo kryptis').props.onChange({target:{value:'asc'}});t=u.draw();
 assert.equal(original.sort,'mrn');u.button(t,'Patvirtinti rūšiavimo taisyklę').props.onClick();
 assert.deepEqual(u.changes,[['lrn','asc']]);assert.deepEqual(original,{sort:'mrn',direction:'desc'});
});
test('search shows disabled unknown dates, does not save a rule, and Escape closes only the picker',()=>{
 const u=mount();let t=u.draw();u.button(t,'Rūšiavimo laukas').props.onClick();t=u.draw();
 u.nodes(t,'input').find(n=>n.props.type==='search').props.onChange({target:{value:'data'}});t=u.draw();
 const options=u.nodes(t,'button').filter(n=>n.props.role==='option');assert.equal(options.length,4);
 assert.equal(options.find(n=>u.text(n).startsWith('Termino data')).props.disabled,true);
 const field=u.nodes(t,'div').find(n=>n.props.className==='avsg-field');field.props.onKeyDown({key:'Escape',preventDefault(){},stopPropagation(){}});t=u.draw();
 assert.equal(u.nodes(t,'button').filter(n=>n.props.role==='option').length,0);assert.equal(u.changes.length,0);assert.equal(u.popup.at(-1),false);
 u.unmount();assert.equal(u.popup.at(-1),false);
});
test('cross restores explicit default without adding unsupported profile parameters',()=>{
 const u=mount({sort:'lrn',direction:'asc'}),t=u.draw();u.button(t,'Atkurti numatytą rūšiavimą').props.onClick();
 assert.deepEqual(u.changes,[['last_message_at','desc']]);const d=mount();assert.equal(d.button(d.draw(),'Atkurti numatytą rūšiavimą').props.disabled,true);
});
test('empty search and busy state do not confirm or emit changes',()=>{
 const u=mount();let t=u.draw();u.button(t,'Rūšiavimo laukas').props.onClick();t=u.draw();
 u.nodes(t,'input').find(n=>n.props.type==='search').props.onChange({target:{value:'nothing-found'}});t=u.draw();assert.match(u.text(t),/Laukų nerasta/);
 u.props.busy=true;t=u.draw();assert.equal(u.button(t,'Rūšiavimo laukas').props.disabled,true);u.button(t,'Patvirtinti rūšiavimo taisyklę').props.onClick();assert.equal(u.changes.length,0);
});
