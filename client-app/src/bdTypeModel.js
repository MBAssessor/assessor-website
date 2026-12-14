import {paperField,setPaperValue} from './paperBlankModel.js';
const R='Declaration';
export const typePaths={declarationType:R+'/declarationType[1]',additionalDeclarationType:R+'/additionalDeclarationType[1]'};
export function bdGoods(tree){const shipment=tree.children.find(c=>c.tag==='GoodsShipment');return shipment?.children.filter(c=>c.tag==='GoodsItem')||[];}
export const procedurePath=(item,key)=>R+`/GoodsShipment[1]/GoodsItem[${item}]/Procedure[1]/${key}[1]`;
export function bdTypeValues(spec,tree,item=1){
 if(spec.id!=='ex-ie515-3.10')throw new Error('BD type editor supports IE515 only');
 return Object.fromEntries([...Object.entries(typePaths),...['requestedProcedure','previousProcedure'].map(k=>[k,procedurePath(item,k)])].map(([key,path])=>[key,paperField(spec,tree,path).value]));
}
export function applyBdType(spec,tree,values,{item=1,allGoods=false}={}){
 const goods=bdGoods(tree);
 if(!Number.isInteger(item)||item<1||item>goods.length)throw new Error('Prekė nerasta.');
 const current=bdTypeValues(spec,tree,item);let next=tree;
 for(const [key,path] of Object.entries(typePaths))if(values[key]!==current[key])next=setPaperValue(spec,next,path,values[key]);
 // Procedure belongs to each goods item. Do not overwrite other items implicitly.
 for(let i=1;i<=goods.length;i++)if(allGoods||i===item){
  for(const key of ['requestedProcedure','previousProcedure']){
   const path=procedurePath(i,key),old=paperField(spec,next,path).value;
   if(values[key]!==old)next=setPaperValue(spec,next,path,values[key]);
  }
 }
 return next;
}
export function bdPreferencesKey(clientId,userId){return clientId!=null&&userId!=null?`assessor:bd-type:v1:${clientId}:${userId}:ex-ie515-3.10`:null;}
export function readBdPreferences(storage,clientId,userId){
 const fallback={ask:true,defaults:null},key=bdPreferencesKey(clientId,userId);if(!key)return fallback;
 try{const p=JSON.parse(storage.getItem(key));if(!p||p.version!==1)return fallback;
  const d=p.defaults,valid=d&&/^[A-Z]{2}$/.test(d.declarationType)&&/^[A-Z]$/.test(d.additionalDeclarationType)&&/^\d{2}$/.test(d.requestedProcedure)&&/^\d{2}$/.test(d.previousProcedure);
  return {ask:typeof p.ask==='boolean'?p.ask:true,defaults:valid?Object.fromEntries(['declarationType','additionalDeclarationType','requestedProcedure','previousProcedure'].map(k=>[k,d[k]])):null};
 }catch{return fallback;}
}
export function writeBdPreferences(storage,clientId,userId,prefs){const key=bdPreferencesKey(clientId,userId);if(!key)throw new Error('Trūksta naudotojo aplinkos.');storage.setItem(key,JSON.stringify({version:1,...prefs}));}
export function initialBdTree(spec,tree,prefs){
 if(spec.id!=='ex-ie515-3.10'||!prefs.defaults||bdGoods(tree).length!==1)return tree;
 if(Object.values(bdTypeValues(spec,tree)).some(Boolean))return tree;
 return applyBdType(spec,tree,prefs.defaults);
}
// Empty prohibited fields become inactive. Existing values remain editable for correction.
export function conditionalFieldState(conditions,path,value){
 const normalized=p=>p.replace(/\[1\](?=\/|$)/g,'');
 const matches=conditions.filter(c=>normalized(c.path)===normalized(path));
 const prohibited=matches.some(c=>c.status==='prohibited');
 return {prohibited,disabled:prohibited&&!String(value||'').trim(),reason:matches.map(c=>c.reason).join(' ')};
}

export function readBrowserBdPreferences(clientId,userId){try{return readBdPreferences(window.localStorage,clientId,userId)}catch{return {ask:true,defaults:null}}}
