export const PARTY_REGISTRY_COLUMNS=Object.freeze([
 ['eori','EORI kodas',150],['company_code','Įmonės kodas',102],['name','Pavadinimas',321],['representative_name','Atstovas',158],['certificate_number','Pažym. Nr.',85],['address','Adresas',56],['bank_account','Sąskaita',35],['bank_code','Banko kodas',76],['bank_name','Bankas',164],['passport_number','Paso nr.',76],['personal_code','Asm. kodas',115],['manager','Vadovas',107],['notes','Pastabos',230],['pm_user_code','PM vart. kodas',100],['vat_number','PVM mok. kodas',100],['trusted','Patikimas',100],['phone','Telefonas',130],['email','El. paštas',190],
].map(([key,label,defaultWidth])=>Object.freeze({key,label,defaultWidth})));
export const PARTY_REGISTRY_FILTER_OPERATORS=Object.freeze([
 {key:'contains',label:'Turi tekstą'},{key:'eq',label:'Lygu'},{key:'starts_with',label:'Prasideda'},{key:'is_empty',label:'Neužpildyta'},{key:'is_not_empty',label:'Užpildyta'},
].map(Object.freeze));
const keys=new Set(PARTY_REGISTRY_COLUMNS.map(c=>c.key));
const operators=new Set(PARTY_REGISTRY_FILTER_OPERATORS.map(c=>c.key));
const kinds=new Set(['lt','foreign','representative','unclassified']);
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const length=s=>Array.from(s).length;
function fail(message){throw new Error(message)}
function object(value,allowed,label){
 if(!value||typeof value!=='object'||Array.isArray(value)||![Object.prototype,null].includes(Object.getPrototypeOf(value))||Object.keys(value).some(k=>!allowed.includes(k)))fail(label+' turi neatpažintų duomenų.');
}
function text(value,max,label,{empty=false}={}){
 if(typeof value!=='string'||length(value)>max||(!empty&&!value.trim())||/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value))fail('Netinkamas '+label+'.');
 return value;
}
function array(value,max,label){if(!Array.isArray(value)||value.length>max)fail('Netinkamas '+label+'.');return value}
function columnKey(value){if(!keys.has(value))fail('Neatpažintas registro stulpelis.');return value}
function unique(rows,label){if(new Set(rows).size!==rows.length)fail(label+' negali kartotis.')}
function ordering(rows,label){
 const result=array(rows,3,label).map(row=>{object(row,['key','direction'],label);columnKey(row.key);if(!['asc','desc'].includes(row.direction))fail('Netinkama tvarkos kryptis.');return {key:row.key,direction:row.direction}});
 unique(result.map(r=>r.key),label);return result;
}
function checkedProfile(input){
 object(input,['id','name','columns','filters','sort','group'],'Profilis');
 if(typeof input.id!=='string'||!/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(input.id))fail('Netinkamas profilio identifikatorius.');
 const name=text(input.name,80,'profilio pavadinimas').trim();
 const columns=array(input.columns,18,'stulpelių sąrašas').map(row=>{
  object(row,['key','width','wrap','auto'],'Stulpelis');columnKey(row.key);
  if(!Number.isInteger(row.width)||row.width<32||row.width>800||typeof row.wrap!=='boolean'||(row.auto!==undefined&&typeof row.auto!=='boolean'))fail('Stulpelio plotis turi būti 32–800, o eilučių laužymas ir automatinis plotis – įjungti arba išjungti.');
  return {key:row.key,width:row.width,wrap:row.wrap,auto:row.auto??false};
 });
 if(!columns.length)fail('Palikite bent vieną matomą stulpelį.');unique(columns.map(c=>c.key),'Stulpeliai');
 if(!columns.some(c=>c.key==='eori'))fail('EORI stulpelis turi likti matomas visuose profiliuose.');
 const filters=array(input.filters??[],18,'filtrų sąrašas').map(row=>{
  object(row,['key','operator','value'],'Filtras');columnKey(row.key);if(!operators.has(row.operator))fail('Neatpažintas filtro veiksmas.');
  const value=text(row.value??'',150,'filtro tekstas',{empty:true});
  if(['is_empty','is_not_empty'].includes(row.operator)&&value!=='')fail('Tuščio lauko filtrui papildomos reikšmės nereikia.');
  if(row.key==='trusted'&&!['is_empty','is_not_empty'].includes(row.operator)&&!['true','false'].includes(value))fail('Patikimumo filtro reikšmė turi būti true arba false.');
  return {key:row.key,operator:row.operator,value};
 });
 return {id:input.id,name,columns,filters,sort:ordering(input.sort??[],'Rūšiavimo stulpeliai'),group:ordering(input.group??[],'Grupavimo stulpeliai')};
}
export function validatePartyRegistryProfile(input){try{return {valid:true,profile:checkedProfile(input),error:''}}catch(e){return {valid:false,profile:null,error:e.message}}}
export function defaultPartyRegistryProfile(){
 const visible=PARTY_REGISTRY_COLUMNS.filter(c=>!['phone','email'].includes(c.key)).map(c=>c.key);
 return {id:'standard',name:'Standartinis',columns:visible.map(key=>({key,width:PARTY_REGISTRY_COLUMNS.find(c=>c.key===key).defaultWidth,wrap:false,auto:false})),filters:[],sort:[],group:[]};
}
export function defaultRegistryProfilesState(){return {version:1,revision:0,selectedId:'standard',profiles:[defaultPartyRegistryProfile()]}}
function checkedState(input){
 object(input,['version','revision','selectedId','profiles'],'Profilių nustatymai');
 if(input.version!==1)fail('Šios profilių formato versijos dar nepalaikome.');
 if(!Number.isSafeInteger(input.revision)||input.revision<0)fail('Netinkama profilių redakcija.');
 const profiles=array(input.profiles,20,'profilių sąrašas').map(checkedProfile);if(!profiles.length)fail('Palikite bent vieną profilį.');
 unique(profiles.map(p=>p.id),'Profilių identifikatoriai');unique(profiles.map(p=>p.name.toLocaleLowerCase('lt')),'Profilių pavadinimai');
 if(!profiles.some(p=>p.id===input.selectedId))fail('Pasirinkto profilio nėra sąraše.');
 return {version:1,revision:input.revision,selectedId:input.selectedId,profiles};
}
export function validateRegistryProfilesState(input){try{return {valid:true,state:checkedState(input),error:''}}catch(e){return {valid:false,state:null,error:e.message}}}
export function activeRegistryProfile(state){return checkedState(state).profiles.find(p=>p.id===state.selectedId)}
export function selectProfile(state,id){const next=checkedState(state);if(!next.profiles.some(p=>p.id===id))fail('Profilio nėra sąraše.');return {...next,selectedId:id}}
export function updateProfile(state,profile){
 const next=checkedState(state),value=checkedProfile(profile),index=next.profiles.findIndex(p=>p.id===value.id);if(index<0)fail('Keičiamo profilio nėra sąraše.');
 next.profiles[index]=value;return checkedState(next);
}
export function createProfile(state,name,id){
 const next=checkedState(state);if(next.profiles.some(p=>p.id===id))fail('Toks profilio identifikatorius jau yra.');
 const profile={...next.profiles.find(p=>p.id===next.selectedId),id,name};
 return checkedState({...next,selectedId:id,profiles:[...next.profiles,profile]});
}
export function renameProfile(state,id,name){const next=checkedState(state),profile=next.profiles.find(p=>p.id===id);if(!profile)fail('Profilio nėra sąraše.');return updateProfile(next,{...profile,name})}
export function deleteProfile(state,id){
 const next=checkedState(state),index=next.profiles.findIndex(p=>p.id===id);if(index<0)fail('Profilio nėra sąraše.');if(next.profiles.length===1)fail('Paskutinio profilio pašalinti negalima.');
 const profiles=next.profiles.filter(p=>p.id!==id);
 return {...next,profiles,selectedId:next.selectedId===id?profiles[Math.min(index,profiles.length-1)].id:next.selectedId};
}
export function partyRegistryCell(party,key){
 columnKey(key);
 const full=(...values)=>values.map(v=>typeof v==='string'?v.trim():'').filter(Boolean).join(' ');
 if(key==='name')return full(party.name,party.details?.name2);
 if(key==='bank_name')return full(party.bank_name??party.details?.bank_name,party.details?.bank_name2);
 if(key==='address')return [party.street,party.country,party.postcode,party.city].filter(v=>v!==undefined&&v!==null&&v!=='').join(' ');
 const value=party[key]??party.details?.[key]??'';
 if(key==='trusted')return value===true?'Taip':value===false||value===''?'Ne':String(value);
 return typeof value==='string'||typeof value==='number'||typeof value==='boolean'?String(value):'';
}
// Filtering and ordering belong to the server and must cover the whole registry.
// This helper ONLY builds visible group headers for an already ordered page.
// Counts are page counts: a group can continue on the preceding/following page.
export function partyRegistryView(rows,profile){
 if(!Array.isArray(rows))fail('Registro eilutės turi būti sąrašas.');const p=checkedProfile(profile);
 function groups(items,depth,path=[]){
  if(depth>=p.group.length)return [];
  const key=p.group[depth].key,result=[];
  for(const row of items){const value=partyRegistryCell(row,key),last=result.at(-1);if(last&&last.value===value)last.rows.push(row);else result.push({key,value,label:value||'Neužpildyta',path:[...path,{key,value}],rows:[row]});}
  return result.map(g=>({...g,count:g.rows.length,pageOnly:true,children:groups(g.rows,depth+1,g.path)}));
 }
 return {rows:[...rows],groups:groups(rows,0),pageOnly:true,count:rows.length};
}
function scopeId(value,label){if(typeof value==='number'){if(!Number.isSafeInteger(value)||value<1)fail('Netinkamas '+label+'.');return String(value)}return text(value,128,label)}
function checkedScope(scope){
 if(!scope||typeof scope!=='object'||typeof scope.adminScope!=='boolean'||!kinds.has(scope.registryKind))fail('Neatpažinta registro profilių aplinka.');
 return {clientId:scope.clientId==null&&scope.adminScope?'all':scopeId(scope.clientId,'kliento identifikatorius'),userId:scopeId(scope.userId,'naudotojo identifikatorius'),registryKind:scope.registryKind,adminScope:scope.adminScope};
}
export function registryProfileScopeKey(scope){const s=checkedScope(scope);return 'assessor:party-registry-profiles:v1:'+JSON.stringify([s.clientId,s.userId,s.registryKind,s.adminScope])}
function decode(raw,scope){
 const input=JSON.parse(raw);object(input,['version','revision','selectedId','profiles','scope'],'Išsaugoti profilių nustatymai');
 if(JSON.stringify(checkedScope(input.scope))!==JSON.stringify(scope))fail('Išsaugotas profilis priklauso kitai naudotojo aplinkai.');
 const {scope:ignored,...state}=input;return checkedState(state);
}
export function readRegistryProfiles(storage,scope){
 let raw;
 try{
  const s=checkedScope(scope),key=registryProfileScopeKey(s);raw=storage.getItem(key);
  if(raw===null)return {state:defaultRegistryProfilesState(),raw,status:'empty',error:'',canSave:true};
  if(typeof raw!=='string'||raw.length>200000)fail('Išsaugoti profilių nustatymai per dideli arba netinkami.');
  return {state:decode(raw,s),raw,status:'ok',error:'',canSave:true};
 }catch(e){return {state:defaultRegistryProfilesState(),raw,status:raw===undefined?'unavailable':'invalid',error:e.message,canSave:false}}
}
export function saveRegistryProfiles(storage,scope,state,{expectedRaw,replaceInvalid=false}={}){
 if(expectedRaw!==null&&typeof expectedRaw!=='string')fail('Prieš išsaugodami įkelkite dabartinius profilių nustatymus.');
 const s=checkedScope(scope),key=registryProfileScopeKey(s),current=readRegistryProfiles(storage,s);
 if(current.status==='unavailable')fail(current.error);
 if(current.raw!==expectedRaw)fail('Profilių nustatymai pasikeitė kitame lange. Įkelkite juos iš naujo.');
 if(current.status==='invalid'&&!replaceInvalid)fail('Neatpažinti nustatymai išsaugoti nepakeisti. Jiems pakeisti būtinas aiškus atkūrimo pasirinkimas.');
 const next=checkedState(state);
 if(current.canSave&&next.revision!==current.state.revision)fail('Paseno profilių redakcija. Įkelkite nustatymus iš naujo.');
 next.revision=(current.canSave?current.state.revision:next.revision)+1;if(!Number.isSafeInteger(next.revision))fail('Profilių redakcijos numeris per didelis.');
 const raw=JSON.stringify({...next,scope:s});if(raw.length>200000)fail('Profilių nustatymai per dideli.');
 // localStorage has no cross-tab atomic CAS. Recheck immediately before writing;
 // the server preference endpoint remains authoritative when available.
 if(storage.getItem(key)!==expectedRaw)fail('Profilių nustatymai pasikeitė kitame lange. Įkelkite juos iš naujo.');
 storage.setItem(key,raw);return {state:next,raw,status:'ok',error:'',canSave:true};
}
