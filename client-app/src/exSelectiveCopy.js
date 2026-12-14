import {paperField,replacePaperNode} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';
import {exPackagingState,applyExPackaging,nativeInnerPackaging,setNativeInnerPackaging} from './exPackaging.js';
import {additionalProcedureState,applyAdditionalProcedures} from './exAdditionalProcedures.js';
import {commitSupplementDraft} from './supplementLayout.js';

const PROFILE='ex-ie515-3.10',SHIPMENT='Declaration/GoodsShipment[1]';
export const exCopyActions=[
 {mode:2,label:'Iš pirmos prekės pagal šabloną'},
 {mode:4,label:'Iš ankstesnės prekės pagal šabloną'},
 {mode:5,label:'Pagal šabloną į visas kitas prekes'},
 {mode:6,label:'Į visas kitas pagal „visoms“ taisykles'},
];
// Confirmed installed user51 preset. False native choices are not silently enabled.
export const exCopySections=[
 {id:'D311',label:'31 · Pirma pakuotė ir vietiniai jos duomenys',template:true,all:true},
 {id:'D34',label:'34 · Kilmės šalis ir išsiuntimo regionas',template:true,all:false},
 {id:'D372',label:'37 · Trys papildomų procedūrų požymiai',template:true,all:true},
 {id:'D40',label:'40 · Prekės pirminių dokumentų sąrašas',template:true,all:true},
];
export const exCopyLimits=[
 'Prekės kodas, aprašas, masė, vertė, matavimo vienetai, konteineriai ir organizacijos nekopijuojami.',
 'Kopijuojami tik pasirinkti ir peržiūroje parodyti laukai. Importo preferencija ir vertės nustatymo metodas šiam EX blankui netaikomi.',
 'Pakuotės nuo antros, papildomos procedūrų eilutės ir bendri siuntos dokumentai išsaugomi. N830 dokumentai apsaugoti.',
 'Tai peržiūrimas veiksmas dabartinėje deklaracijoje. Automatinis kopijavimas redaguojant lauką ir archyvo deklaracijos šablonas yra atskiri veiksmai.',
];
export function exCopyDefaults(mode){if(!exCopyActions.some(a=>a.mode===mode))throw new Error('Nežinomas kopijavimo veiksmas.');return exCopySections.filter(s=>mode===6?s.all:s.template).map(s=>s.id)}
export function exCopyContextProblem(opened,current){
 if(!opened||!current||['spec','tree','path','recordId','clientId','userId'].some(key=>opened[key]!==current[key]))return 'Deklaracija, prekė arba naudotojo aplinka pasikeitė. Atverkite kopijavimą iš naujo.';
 if(current.readOnly)return 'Blanką leidžiama tik peržiūrėti.';
 return '';
}
const children=(node,tag)=>(node?.children||[]).filter(n=>n.tag===tag);
function value(node,tag){const found=children(node,tag);if(found.length>1)throw new Error('Kartojasi duomenų laukas '+tag+'.');if(found[0]&&typeof found[0].text!=='string')throw new Error('Netinkamas tekstinis laukas '+tag+'.');return found[0]?.text||''}
function selectedSections(mode,sections){const allowed=exCopyDefaults(mode),selected=sections??allowed;if(!Array.isArray(selected)||!selected.length||selected.some(s=>!allowed.includes(s))||new Set(selected).size!==selected.length)throw new Error('Pasirinkite leidžiamas kopijavimo dalis.');return selected}
export function exCopyScope(spec,tree,path,mode){
 if(spec.id!==PROFILE||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(path))throw new Error('Pasirinkite EX prekės įrašą.');
 exCopyDefaults(mode);
 const shipment=paperField(spec,tree,SHIPMENT),current=paperField(spec,tree,path);
 if(!shipment.node||shipment.ambiguous||!current.node||current.ambiguous)throw new Error('Prekių duomenys nevienareikšmiai.');
 const nodes=children(shipment.node,'GoodsItem');if(nodes.length>1000)throw new Error('Vienu peržiūrimu veiksmu galima apdoroti iki 1000 prekių.');
 const used=new Set(),goods=nodes.map((node,index)=>{const number=value(node,'goodsItemNumber');if(!/^\d{1,5}$/.test(number)||BigInt(number)===0n||used.has(BigInt(number).toString()))throw new Error('Prekių numeriai turi būti teigiami ir unikalūs.');used.add(BigInt(number).toString());return {node,number,path:SHIPMENT+`/GoodsItem[${index+1}]`}});
 const active=goods.find(g=>g.path===path);let source=mode===2?goods[0]:mode===4?goods.find(g=>Number(g.number)===Number(active.number)-1):active;
 if(!source)throw new Error('Ankstesnės prekės numeriu '+(Number(active.number)-1)+' nėra.');
 const targets=(mode===5||mode===6?goods.filter(g=>g!==source):source===active?[]:[active]);
 return {source,targets,active};
}
function guard(conditions,path,before,after){
 if(before===after)return;
 let part=path;
 while(part){const state=conditionalFieldState(conditions,part,before);if(state.disabled||state.prohibited)throw new Error(state.reason||'Kopijuojamas laukas šiuo metu neaktyvus: '+part);const at=part.lastIndexOf('/');if(at<0)break;part=part.slice(0,at)}
}
function checkChangedPaths(before,after,path,conditions){
 if(before===after||JSON.stringify(before)===JSON.stringify(after))return;
 guard(conditions,path,JSON.stringify(before||''),JSON.stringify(after||''));
 const tags=new Set([...(before?.children||[]),...(after?.children||[])].map(n=>n.tag));
 for(const tag of tags){const old=children(before,tag),next=children(after,tag);for(let i=0;i<Math.max(old.length,next.length);i++)checkChangedPaths(old[i],next[i],path+'/'+tag+`[${i+1}]`,conditions)}
}
function scalar(spec,tree,path,text,conditions){
 const field=paperField(spec,tree,path);
 if(!field.available||field.ambiguous||field.schema.system||field.schema.children.length)throw new Error('Lauko kopijuoti negalima: '+path);
 if(field.value===text)return tree;
 guard(conditions,path,field.value,text);
 return replacePaperNode(spec,tree,path,{...(field.node||{tag:field.schema.tag,children:[]}),text});
}
function local(spec,tree,path,key,text,conditions){
 const goods=paperField(spec,tree,path),before=goods.node.paper_data?.values?.[key]||'';if(before===text)return tree;
 guard(conditions,path+'/Packaging',before,text);guard(conditions,path,before,text);
 const data=goods.node.paper_data||{version:1,profile:PROFILE};
 return replacePaperNode(spec,tree,path,{...goods.node,paper_data:{...data,values:{...data.values,[key]:text}}});
}
function diff(changes,target,section,label,before,after){if(JSON.stringify(before)!==JSON.stringify(after))changes.push({target:target.number,section,label,before,after})}
function copyPackages(spec,tree,initial,source,target,mode,conditions,changes){
 const from=exPackagingState(spec,initial,source.path),to=exPackagingState(spec,tree,target.path);
 if(!from.rows.length||!to.rows.length)throw new Error('Pirma pakuotė nepasiekiama. Atverkite visų pakuočių sąrašą.');
 const rows=to.rows.map(r=>({...r})),keys=mode===6?['type','marks']:['type','count','marks'];
 for(const key of keys){const before=rows[0][key],after=from.rows[0][key];diff(changes,target,'D311','Pirma pakuotė: '+({type:'rūšis',count:'skaičius',marks:'ženklai'}[key]),before,after);rows[0][key]=after}
 let next=applyExPackaging(spec,tree,target.path,rows,{conditions});
 const inner=nativeInnerPackaging(spec,initial,source.path),old=nativeInnerPackaging(spec,tree,target.path);
 diff(changes,target,'D311','Vidinė pakuotė: skaičius',old.count,inner.count);diff(changes,target,'D311','Vidinė pakuotė: rūšis',old.type,inner.type);
 next=setNativeInnerPackaging(spec,next,target.path,inner,{conditions});
 for(const [key,label,max] of [['packaging_description','Pakuočių aprašymas',200],['package_marks_second_line','Ženklų antra eilutė',512]]){
  const text=source.node.paper_data?.values?.[key]||'',before=target.node.paper_data?.values?.[key]||'';
  if(typeof text!=='string'||text.length>max)throw new Error(label+': šaltinio reikšmė netinkama.');
  diff(changes,target,'D311',label,before,text);next=local(spec,next,target.path,key,text,conditions);
 }
 return next;
}
function copyOrigin(spec,tree,source,target,conditions,changes){
 let next=tree;
 for(const [tag,label] of [['countryOfOrigin','Kilmės šalis'],['regionOfDispatch','Išsiuntimo regionas']]){
  const text=value(source.node,tag),before=value(target.node,tag);
  if(text&&(tag==='countryOfOrigin'?!/^[A-Z]{2}$/.test(text):!/^[!-~]{1,9}$/.test(text)))throw new Error(label+': patikslinkite šaltinio reikšmę.');
  diff(changes,target,'D34',label,before,text);next=scalar(spec,next,target.path+'/'+tag+'[1]',text,conditions);
 }return next;
}
function assertRows(schema,rows,validate=false){
 const ids=new Set();
 if(rows.length>schema.max)throw new Error('Viršytas pirminių dokumentų skaičius.');
 for(const row of rows){
  if(row.tag!==schema.tag||!Array.isArray(row.children))throw new Error('Netinkama dokumentų struktūra.');
  const seq=value(row,'sequenceNumber');if(!/^\d{1,5}$/.test(seq)||BigInt(seq)===0n||ids.has(BigInt(seq).toString()))throw new Error('Dokumentų eilių numeriai netinkami arba kartojasi.');ids.add(BigInt(seq).toString());
  for(const child of row.children){const field=schema.children.find(s=>s.tag===child.tag);if(!field||children(row,child.tag).length>1||typeof child.text!=='string'||!Array.isArray(child.children)||child.children.length)throw new Error('Dokumento laukas nevienareikšmis.');if(!validate||!child.text)continue;
   const f=field.facets||{},text=child.text;
   if((f.length&&text.length!==Number(f.length))||(f.maxLength&&text.length>Number(f.maxLength)))throw new Error('Dokumento '+child.tag+': netinkamas ilgis.');
   if((child.tag==='type'&&!/^[A-Z0-9]{4}$/.test(text))||(child.tag==='referenceNumber'&&text.trim()!==text))throw new Error('Dokumento '+child.tag+': netinkama reikšmė.');
   if(['integer','decimal'].includes(f.base)){
    const match=/^([0-9]+)(?:\.([0-9]+))?$/.exec(text);
    if(!match||(f.base==='integer'&&match[2])||(match[2]||'').length>Number(f.fractionDigits||0)||(match[1].replace(/^0+/,'')+(match[2]||'')).length>Number(f.totalDigits||100)||(f.minExclusive==='0'&&!/[1-9]/.test(text)))throw new Error('Dokumento '+child.tag+': netinkamas skaičius.');
   }
  }
 }
}
function documentSummary(rows){return rows.map(row=>({type:value(row,'type'),number:value(row,'referenceNumber'),goods:value(row,'goodsItemIdentifier'),quantity:value(row,'quantity'),unit:value(row,'measurementUnitAndQualifier'),packages:value(row,'numberOfPackages'),packageType:value(row,'typeOfPackages')}))}
function copyPrevious(spec,tree,source,target,conditions,changes,warnings){
 const targetField=paperField(spec,tree,target.path+'/PreviousDocument'),schema=targetField.schema;
 if(!schema||targetField.ambiguous)throw new Error('Pirminių dokumentų laukas nepasiekiamas.');
 const sourceRows=children(source.node,'PreviousDocument'),before=children(target.node,'PreviousDocument');assertRows(schema,sourceRows);assertRows(schema,before);
 const protectedRows=before.filter(r=>value(r,'type')==='N830'),allowed=sourceRows.filter(r=>value(r,'type')!=='N830');assertRows(schema,allowed,true);
 if(protectedRows.length||allowed.length!==sourceRows.length)warnings.push(`Prekė ${target.number}: N830 šaltinio eilutės nekopijuojamos; tikslinės N830 eilutės išsaugomos.`);
 const used=new Set(protectedRows.map(r=>BigInt(value(r,'sequenceNumber')).toString())),copied=allowed.map(row=>{let seq=value(row,'sequenceNumber');if(used.has(BigInt(seq).toString())){let n=1;while(used.has(String(n)))n++;seq=String(n)}used.add(BigInt(seq).toString());return {...structuredClone(row),children:row.children.map(n=>n.tag==='sequenceNumber'?{...structuredClone(n),text:seq}:structuredClone(n))}});
 const after=[...protectedRows,...copied];if(after.length>schema.max)throw new Error(`Prekė ${target.number}: su apsaugotais N830 viršijamas ${schema.max} dokumentų limitas.`);
 const sourceList=Boolean(source.node.paper_data?.previous_documents_list)||after.length>1,beforeList=Boolean(target.node.paper_data?.previous_documents_list);
 // Equal displayed data must not silently replace row/leaf provenance or renumber rows.
 const sameData=JSON.stringify(documentSummary(before))===JSON.stringify(documentSummary(after));
 if(sameData&&sourceList===beforeList)return tree;
 guard(conditions,target.path+'/PreviousDocument',JSON.stringify(before),JSON.stringify(after));
 // Check every leaf on both the removed and inserted side. Protected rows never change.
 if(!sameData)for(const [rows,isOld] of [[before,true],[after,false]])rows.forEach((row,index)=>{if(protectedRows.includes(row))return;for(const n of row.children)guard(conditions,target.path+`/PreviousDocument[${index+1}]/${n.tag}[1]`,isOld?n.text:'',isOld?'':n.text)});
 diff(changes,target,'D40','Pirminiai dokumentai',documentSummary(before),documentSummary(after));diff(changes,target,'D40','Sąrašo požymis',beforeList,sourceList);
 const node=paperField(spec,tree,target.path).node,kids=node.children.filter(n=>n.tag!=='PreviousDocument'),order=paperField(spec,tree,target.path).schema.children.findIndex(s=>s.tag==='PreviousDocument'),at=kids.findIndex(n=>paperField(spec,tree,target.path).schema.children.findIndex(s=>s.tag===n.tag)>order);
 kids.splice(at<0?kids.length:at,0,...(sameData?before:after));
 return replacePaperNode(spec,tree,target.path,{...node,children:kids,paper_data:{...(node.paper_data||{version:1,profile:PROFILE}),previous_documents_list:sourceList}});
}
export const EX_COPY_PENDING_DATE_REASON='Užbaikite 50 arba 54 laukelio datos įvedimą arba jį atšaukite (Esc).';
export function planExSelectiveCopy(spec,tree,path,mode,{sections,catalog,date,conditions=[],pendingDates=false}={}){
 if(pendingDates)throw new Error(EX_COPY_PENDING_DATE_REASON);
 const selected=selectedSections(mode,sections),scope=exCopyScope(spec,tree,path,mode),{source,targets}=scope,changes=[],warnings=[];
 let next=tree;
 let procedureSource=null;
 if(selected.includes('D372')){
  if(!catalog||!date)throw new Error('Papildomų procedūrų kopijavimui reikia žinyno ir datos.');
  procedureSource=additionalProcedureState(spec,tree,source.path,catalog,date);
  if(procedureSource.warnings.length)throw new Error('Šaltinio papildomi procedūrų kodai neatitinka procedūros / datos arba jų rūšis nežinoma. Patikslinkite 37 laukelį arba išjunkite jo kopijavimą.');
  if(procedureSource.extras.length)warnings.push('Šaltinio papildomos procedūros po trijų native požymių nekopijuojamos.');
 }
 for(const target of targets){
  if(selected.includes('D311'))next=copyPackages(spec,next,tree,source,target,mode,conditions,changes);
  if(selected.includes('D34'))next=copyOrigin(spec,next,source,target,conditions,changes);
  if(selected.includes('D372')){
   const before=additionalProcedureState(spec,next,target.path,catalog,date),old=next;
   if(before.extras.length)warnings.push(`Prekė ${target.number}: papildomos procedūrų eilutės po trijų požymių paliekamos.`);
   if(before.warnings.length)warnings.push(`Prekė ${target.number}: peržiūrėkite esamus papildomų procedūrų kodus ${[...new Set(before.warnings.map(w=>w.code))].join(', ')}; jų taikymas šiai procedūrai / datai nepatvirtintas.`);
   next=applyAdditionalProcedures(spec,next,next,target.path,procedureSource.slots,catalog,date,{conditions,reviewed:true});
   const summary=rows=>rows.map(row=>({sequence:value(row,'sequenceNumber'),code:value(row,'additionalProcedure')}));
   if(next!==old)diff(changes,target,'D372','Visi papildomų procedūrų požymiai',summary(before.rows),summary(additionalProcedureState(spec,next,target.path,catalog,date).rows));
  }
  if(selected.includes('D40'))next=copyPrevious(spec,next,source,target,conditions,changes,warnings);
 }
 if(mode===6&&selected.includes('D311'))warnings.push('„Visoms“ veiksmas išsaugo kiekvienos prekės pirmos pakuotės skaičių.');
 if(!targets.length)warnings.push('Šaltinis yra ta pati prekė; pakeitimų nėra.');
 checkChangedPaths(tree,next,'Declaration',conditions);
 return {source:{number:source.number,path:source.path},targets:targets.map(t=>({number:t.number,path:t.path})),changes,warnings:[...new Set(warnings)],sections:selected,mode,tree:next};
}
export function applyExSelectiveCopy(spec,initial,current,initialPath,currentPath,mode,options={}){
 if(options.openedContext||options.currentContext){const problem=exCopyContextProblem(options.openedContext,options.currentContext);if(problem)throw new Error(problem)}
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(current!==initial||currentPath!==initialPath)throw new Error('Deklaracija arba pasirinkta prekė pasikeitė. Atverkite kopijavimą iš naujo.');
 const plan=planExSelectiveCopy(spec,current,currentPath,mode,options);
 return commitSupplementDraft(initial,current,plan.tree);
}

