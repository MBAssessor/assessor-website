import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';
import {partyEditValues,partySnapshot,partyUsesIdentification} from './partyApplication.js';
import {principalValue,setPrincipal} from './exPaperData.js';
import {conditionalFieldState} from './bdTypeModel.js';

const limits={name:200,street:200,country:2,postcode:35,city:100,name2:200,aeo_type:35,certificate_number:70,representative_name:200,representative_position:100,representative_phone:50,representative_email:256};
const core=new Set(['name','street','country','postcode','city']);
const contactKeys=['representative_name','representative_phone','representative_email'];
const alternateKeys=['contact_name','phone','email'];
const carrierPath='Declaration/GoodsShipment[1]/Consignment[1]/Carrier[1]';
export function exPartyValues(ctx,path,principal=false){
 if(principal)return principalValue(ctx.spec,ctx.tree);
 const f=paperField(ctx.spec,ctx.tree,path);
 const party=partyEditValues(f.schema,f.node),snapshot=f.node?.registry_snapshot;
 // A missing canonical representative is deliberately empty. It does not
 // erase the company's separate archive contacts or make them the delegate.
 if(snapshot&&party.eori===(snapshot.eori||''))for(const key of alternateKeys){
  if(Object.hasOwn(snapshot.details||{},key))party.details[key]=snapshot.details[key];
 }
 return party;
}
export function exPartyContact(party){
 const d=party.details||{},representative=contactKeys.some(k=>Object.hasOwn(d,k));
 return {name:d[representative?'representative_name':'contact_name']||'',phone:d[representative?'representative_phone':'phone']||'',email:d[representative?'representative_email':'email']||'',position:d.representative_position||''};
}
function inactiveGroup(ctx,path){
 const state=conditionalFieldState(ctx.conditions||[],path,'');
 return state.prohibited?{...state,disabled:true}:null;
}
export function exPartyDetailState(ctx,path,key,{principal=false}={}){
 if(ctx.readOnly)return {disabled:true,prohibited:false,reason:'Blanką leidžiama tik peržiūrėti.'};
 if(!Object.hasOwn(limits,key)||ctx.spec?.id!=='ex-ie515-3.10')return {disabled:true,prohibited:false,reason:'Šis rekvizitas čia nepalaikomas.'};
 const target=principal?carrierPath:path,f=paperField(ctx.spec,ctx.tree,target);
 if(!f.available||f.ambiguous)return {disabled:true,prohibited:false,reason:'Pasirinkite vienareikšmį organizacijos įrašą.'};
 const group=inactiveGroup(ctx,target);if(group)return group;
 const local={disabled:false,prohibited:false,reason:'',canonicalPath:null};
 if(principal)return local;
 const identified=partyUsesIdentification(f.schema,exPartyValues(ctx,path).eori);
 let suffix=null;
 if((key==='name'||key==='name2')&&!identified)suffix='name[1]';
 if(['street','country','postcode','city'].includes(key)&&!identified)suffix='Address[1]/'+(key==='street'?'streetAndNumber':key)+'[1]';
 if(contactKeys.includes(key))suffix='ContactPerson[1]/'+({representative_name:'name',representative_phone:'phoneNumber',representative_email:'eMailAddress'}[key])+'[1]';
 if(!suffix)return local;
 const canonicalPath=path+'/'+suffix,leaf=paperField(ctx.spec,ctx.tree,canonicalPath);
 // Some EX parties (2/8) have no ContactPerson: those values stay local.
 if(!leaf.available)return local;
 const parent=canonicalPath.slice(0,canonicalPath.lastIndexOf('/'));
 if(parent!==path){const blocked=inactiveGroup(ctx,parent);if(blocked)return {...blocked,canonicalPath};}
 if(leaf.schema.system)return {disabled:true,prohibited:false,reason:'Šio sisteminio duomenų elemento keisti negalima.',canonicalPath};
 return {...conditionalFieldState(ctx.conditions||[],canonicalPath,leaf.value),canonicalPath};
}
export function exPartyContextProblem(opened,current){
 if(current.readOnly)return 'Blanką leidžiama tik peržiūrėti.';
 for(const key of ['recordId','userId','clientId','path','principal'])if(opened[key]!==current[key])return 'Pasikeitė deklaracija, duomenų laukas arba naudotojo aplinka. Atverkite kortelę iš naujo.';
 if(opened.spec!==current.spec||JSON.stringify(opened.tree)!==JSON.stringify(current.tree))return 'Deklaracijos duomenys pasikeitė. Atverkite kortelę iš naujo.';
 if(JSON.stringify(opened.conditions||[])!==JSON.stringify(current.conditions||[]))return 'Pasikeitė laukų pildymo sąlygos. Atverkite kortelę iš naujo.';
 return '';
}
function leaves(node,path,result={}){
 if(!node)return result;
 if(!(node.children||[]).length)result[path]=node.text||'';
 const counts={};
 for(const child of node.children||[]){counts[child.tag]=(counts[child.tag]||0)+1;leaves(child,path+'/'+child.tag+'['+counts[child.tag]+']',result)}
 return result;
}
function guardChanges(ctx,next){
 const before=leaves(ctx.tree,ctx.tree.tag),after=leaves(next,next.tag);
 for(const path of new Set([...Object.keys(before),...Object.keys(after)])){
  if((before[path]||'')===(after[path]||''))continue;
  for(let parent=path.slice(0,path.lastIndexOf('/'));parent.includes('/');parent=parent.slice(0,parent.lastIndexOf('/'))){const group=inactiveGroup(ctx,parent);if(group)throw new Error(group.reason||'Ši duomenų grupė dabar neaktyvi.');}
  const f=paperField(ctx.spec,ctx.tree,path),state=conditionalFieldState(ctx.conditions||[],path,before[path]||'');
  if(f.schema?.system||state.disabled)throw new Error(state.reason||'Šio duomenų elemento dabar keisti negalima.');
 }
 return next;
}
function patchLeaves(schema,node,values){
 const children=[...(node.children||[])];
 for(const [tag,value] of Object.entries(values)){
  const s=schema.children.find(c=>c.tag===tag);if(!s||s.system)continue;
  const i=children.findIndex(c=>c.tag===tag),text=String(value||'');
  if(i>=0){if((children[i].text||'')!==text)children[i]={...children[i],text};}
  else if(text){
   const order=schema.children.indexOf(s),at=children.findIndex(c=>schema.children.findIndex(x=>x.tag===c.tag)>order);
   children.splice(at<0?children.length:at,0,{tag,text,children:[]});
  }
 }
 return {...node,children};
}
function patchGroup(schema,node,tag,values){
 const s=schema.children.find(c=>c.tag===tag);if(!s||s.system)return node;
 const children=[...(node.children||[])],i=children.findIndex(c=>c.tag===tag),existing=i<0?null:children[i];
 if(!existing&&!Object.values(values).some(Boolean))return node;
 let next=patchLeaves(s,existing||{tag,text:'',children:[]},values);
 const otherRows=children.filter(c=>c.tag===tag).length>1;
 const hasUnmapped=Object.keys(next).some(k=>!['tag','text','children'].includes(k))||next.text||next.children.some(c=>!Object.hasOwn(values,c.tag)&&c.tag!=='sequenceNumber'||Object.keys(c).some(k=>!['tag','text','children'].includes(k))||(c.children||[]).length);
 // Do not promote another contact to primary or discard unmapped data when
 // clearing the first card. Its stable sequence and remaining rows stay put.
 if(!Object.values(values).some(Boolean)&&!otherRows&&!hasUnmapped){children.splice(i,1);return {...node,children};}
 if(tag==='ContactPerson'&&!existing&&s.children.some(c=>c.tag==='sequenceNumber'))next={...next,children:[{tag:'sequenceNumber',text:'1',children:[]},...next.children]};
 if(existing)children[i]=next;
 else {const order=schema.children.indexOf(s),at=children.findIndex(c=>schema.children.findIndex(x=>x.tag===c.tag)>order);children.splice(at<0?children.length:at,0,next);}
 return {...node,children};
}
function mappedParty(schema,node,party){
 const d=party.details||{},identified=partyUsesIdentification(schema,party.eori);
 let next=patchLeaves(schema,node,{identificationNumber:party.eori,TIRHolderIdentificationNumber:d.tir_holder_id,...(!identified?{name:[party.name,d.name2].filter(Boolean).join(' ')}:{})});
 if(identified)next={...next,children:next.children.filter(c=>!['name','Address'].includes(c.tag))};
 else next=patchGroup(schema,next,'Address',{country:party.country,city:party.city,streetAndNumber:party.street,street:party.street,postcode:party.postcode});
 const explicitRepresentative=contactKeys.some(k=>Object.hasOwn(d,k));
 const contact=explicitRepresentative?{name:d.representative_name||'',phoneNumber:d.representative_phone||'',eMailAddress:d.representative_email||''}:{name:d.contact_name||'',phoneNumber:d.phone||'',eMailAddress:d.email||''};
 next=patchGroup(schema,next,'ContactPerson',contact);
 return {...next,registry_snapshot:partySnapshot(party)};
}
export function applyExPartyCard(ctx,path,party,{principal=false}={}){
 if(ctx.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(ctx.spec.id!=='ex-ie515-3.10')throw new Error('Šis rekvizitų valdiklis skirtas EX blankui.');
 const inactive=inactiveGroup(ctx,principal?carrierPath:path);if(inactive)throw new Error(inactive.reason||'Šis dalyvis dabar neaktyvus.');
 if(principal){
  const previous=principalValue(ctx.spec,ctx.tree);
  const next=previous.eori===party.eori?{...ctx.tree,paper_data:{...(ctx.tree.paper_data||{version:1,profile:ctx.spec.id}),principal:partySnapshot(party),principal_linked:true}}:setPrincipal(ctx.spec,ctx.tree,party);
  return guardChanges(ctx,next);
 }
 const f=paperField(ctx.spec,ctx.tree,path);
 if(!f.available||f.ambiguous||!f.schema?.children?.length)throw new Error('Pasirinkite vienareikšmį organizacijos įrašą.');
 const state=conditionalFieldState(ctx.conditions||[],path,f.node?'1':'');
 if(state.disabled)throw new Error(state.reason||'Šis dalyvis dabar neaktyvus.');
 return guardChanges(ctx,replacePaperNode(ctx.spec,ctx.tree,path,mappedParty(f.schema,f.node||blankNode(f.schema),party)));
}
export function changeExPartyDetail(ctx,path,key,value,{principal=false}={}){
 if(!Object.hasOwn(limits,key)||typeof value!=='string'||Array.from(value).length>limits[key])throw new Error('Netinkamas arba per ilgas rekvizitas.');
 const state=exPartyDetailState(ctx,path,key,{principal});if(state.disabled)throw new Error(state.reason||'Šis rekvizitas dabar neaktyvus.');
 if(key==='country')value=value.toUpperCase();
 const party=exPartyValues(ctx,path,principal),d=party.details||{},contact=exPartyContact(party);
 const changed=core.has(key)?{...party,[key]:value}:{...party,details:{...d,[key]:value}};
 if(contactKeys.includes(key)){
  const details={...d,representative_name:contact.name,representative_phone:contact.phone,representative_email:contact.email,[key]:value};
  return applyExPartyCard(ctx,path,{...changed,details},{principal});
 }
 return applyExPartyCard(ctx,path,changed,{principal});
}
export function commitExPartyCard(opened,current,party){
 const problem=exPartyContextProblem(opened,current);
 if(problem)throw new Error(problem);
 // PartyCard.beforeSave carries its editable payload; the source registry ID
 // is added only to onSaved. This local card edits the opened snapshot, even
 // when its EORI is corrected, and must retain that immutable source link.
 const source=exPartyValues(opened,opened.path,opened.principal);
 const payload=!Object.hasOwn(party,'id')&&source.id!==undefined?{...party,id:source.id}:party;
 return applyExPartyCard(current,current.path,payload,{principal:current.principal});
}
