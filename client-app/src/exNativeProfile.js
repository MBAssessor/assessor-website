import {nativeExProfile} from './exNativeProfileData.js';
import {paperField,replacePaperNode} from './paperBlankModel.js';
import {bdGoods,bdTypeValues,typePaths,procedurePath,conditionalFieldState} from './bdTypeModel.js';

export const EX_PROFILE_ID='avilda-user51-ek-type1-v15';
export const EX_ADDITIONAL_TYPES=Object.freeze(['A','B','C','D','E','F','R','X','Y','Z']);
export const EX_BD_GROUPS=Object.freeze({standard:Object.freeze(['A','D']),simplified:Object.freeze(['B','C','E','F']),eidr:Object.freeze(['Z'])});
export const EX_UNSUPPORTED_FLAGS=Object.freeze([
 Object.freeze({id:'continuity',label:'Veiklos tęstinumo procedūra',reason:'Avildos parinktis keičia elektroninės eigos būseną. Šios tęstinumo eigos EX langas nepalaiko.'}),
 Object.freeze({id:'D005',label:'BŽŪP išankstinis pranešimas',reason:'Išankstinio pranešimo eiga nepalaikoma. Vietinis BŽŪP kodų sąrašas šios būsenos nekeičia.'}),
 Object.freeze({id:'D004',label:'Supaprastinta proced. asmens pageid. vietoje',reason:'Parinktis turi atskiras procedūros ir blanko priklausomybes. 30 „suder.“ žyma ir vietos leidimas nėra jos pakaitalas.'}),
 Object.freeze({id:'recapitulative',label:'Apibendrintoji papildoma deklaracija',reason:'Avildos parinktis perjungia kitą blanką su tipu U. Dabartinis EX 3.10 profilis U nepalaiko; EIDR tipas Z pasirenkamas atskirai.'}),
]);

function requireProfile(spec,layout){
 if(spec?.id!=='ex-ie515-3.10'||layout!=='ordinary-bis')throw new Error('Ši lauko būsena aprašyta tik įprastam EX blankui su papildomais lapais.');
}
export function exProfileRows(){return nativeExProfile.fields.map(row=>({...row}));}

// Native editable and printable are independent. This is a scoped UI contract,
// never an XML prohibition or permission to erase data in another editor.
export function exProfileControlState(spec,id,{layout='ordinary-bis',readOnly=false,action=null}={}){
 requireProfile(spec,layout);
 const row=nativeExProfile.fields.find(row=>row.id===id);
 if(!row)throw new Error('Neaprašytas Avildos langelis: '+id);
 const mif=(id==='D12'&&action==='mifHeader')||(id==='D45'&&action==='mifGoods');
 if(action&&!mif)throw new Error('Neaprašytas šio lauko pagalbinis veiksmas.');
 return {id,editable:!readOnly&&(mif||row.editable),printable:row.printable,
  nativeEditable:row.editable,visible:true,
  reason:readOnly?'Blankas atvertas tik peržiūrai.':mif?'MĮF veiksmas nepriklauso nuo neaktyvios duomenų celės.':row.editable?'':'Šio Avildos blanko profilyje duomenų celė neaktyvi; išsaugoti duomenys nešalinami.'};
}

export function bdContextProblem(opened,current){
 if(current.readOnly)return 'Blankas atvertas tik peržiūrai.';
 if(opened.tree!==current.tree||opened.spec!==current.spec||opened.item!==current.item||opened.recordId!==current.recordId||opened.clientId!==current.clientId||opened.userId!==current.userId)return 'Pasikeitė deklaracija, prekė arba naudotojo aplinka. Atverkite BD tipą iš naujo.';
 return '';
}

export function bdDraftChanged(original,values,openedTree,preview){
 return preview!==openedTree||Object.keys(original).some(key=>values[key]!==original[key]);
}

function assertCanonicalChange(spec,tree,path,after,conditions){
 const field=paperField(spec,tree,path);
 if(!field.available||field.ambiguous||!field.schema||field.schema.children.length||field.schema.system)throw new Error('BD laukas nerastas, sisteminis arba nevienareikšmis.');
 if(field.value===after)return;
 const parts=path.split('/');
 for(let i=1;i<=parts.length;i++){
  const state=conditionalFieldState(conditions,parts.slice(0,i).join('/'),field.value);
  // A prohibited existing value can be explicitly cleared, never replaced by
  // another nonempty value. No dependent fields are automatically cleared.
  if((state.prohibited||state.disabled)&&after!=='')throw new Error(state.reason||'Šis laukas pagal procedūrą neaktyvus.');
 }
}

export function previewExBdType(spec,tree,values,{item=1,allGoods=false,readOnly=false,conditions=[],layout='ordinary-bis'}={}){
 requireProfile(spec,layout);
 const allowed=['declarationType','additionalDeclarationType','requestedProcedure','previousProcedure'];
 if(!values||Object.keys(values).length!==allowed.length||allowed.some(key=>typeof values[key]!=='string')||Object.keys(values).some(key=>!allowed.includes(key)))throw new Error('Šiame lange keičiami tik deklaracijos tipai ir 37 laukelio procedūra.');
 if(typeof allGoods!=='boolean')throw new Error('Aiškiai pasirinkite procedūros taikymo apimtį.');
 const goods=bdGoods(tree);
 if(!Number.isSafeInteger(item)||item<1||item>goods.length)throw new Error('Prekė nerasta.');
 const previous=bdTypeValues(spec,tree,item);
 if(values.additionalDeclarationType!==previous.additionalDeclarationType&&values.additionalDeclarationType!==''&&!EX_ADDITIONAL_TYPES.includes(values.additionalDeclarationType))throw new Error('Šis papildomas deklaracijos tipas EX 3.10 profilyje nepalaikomas.');
 const changes=[...Object.entries(typePaths).map(([key,path])=>({id:key==='declarationType'?'D011':'D012',path,value:values[key]}))];
 for(let i=1;i<=goods.length;i++)if(allGoods||i===item)for(const key of ['requestedProcedure','previousProcedure'])changes.push({id:'D37',path:procedurePath(i,key),value:values[key]});
 for(const change of changes){
  const before=paperField(spec,tree,change.path).value;
  if(before===change.value)continue;
  if(!exProfileControlState(spec,change.id,{layout,readOnly}).editable)throw new Error('BD laukas šioje formoje nekeičiamas.');
  assertCanonicalChange(spec,tree,change.path,change.value,conditions);
 }
 let next=tree;
 for(const change of changes){
  const field=paperField(spec,next,change.path);
  if(field.value===change.value)continue;
  next=replacePaperNode(spec,next,change.path,{...(field.node||{}),tag:field.schema.tag,text:change.value,children:[]});
 }
 return next;
}

export function commitExBdType(opened,current,values,options={}){
 const problem=bdContextProblem(opened,current);if(problem)throw new Error(problem);
 return previewExBdType(current.spec,current.tree,values,{...options,item:current.item,readOnly:current.readOnly,conditions:current.conditions||[]});
}

export function exBdModeChoices(mode,items){
 const supported=EX_BD_GROUPS[mode];if(!supported)throw new Error('Nežinoma EX tipo grupė.');
 return (Array.isArray(items)?items:[]).filter(row=>supported.includes(row.code));
}
