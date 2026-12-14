import {blankNode,paperField,paperPaths,replacePaperNode} from './paperBlankModel.js';

export const ex44Kinds=Object.freeze([
 ['SupportingDocument','Pridedami dokumentai'],['TransportDocument','Transporto dokumentai'],
 ['AdditionalReference','Papildomos nuorodos'],['Authorisation','Leidimai'],
]);
export const ex44Layouts=Object.freeze({
 // Generic native list fallback: max(300,sum(column width+4)+25) × 1.25;
 // minimum height400 × 1.25. Saved user bounds need scale-wrapper verification.
 documents:{title:'Pateikiamų dokumentų (L44) sąrašas',width:819,laterWidth:689,height:500,columns:[75,250,125,125,188]},
 additional:{title:'Papildoma informacija',width:496,laterWidth:375,height:500,columns:[75,250,125]},
});
const fail=message=>{throw new Error(message)};
export function ex44DocumentDate(node){
 const archive=node?.paper_data?.archive_contract_date;
 if(archive&&archive.type==='9L32'&&archive.reference_number===ex44Value(node,'referenceNumber')&&ex44Value(node,'type')==='9L32'
  &&archive.party_id&&Number.isInteger(archive.party_version)&&archive.party_version>=0
  &&/^\d{4}-\d{2}-\d{2}$/.test(archive.value)&&Number.isFinite(Date.parse(archive.value))
  &&new Date(archive.value).toISOString().slice(0,10)===archive.value)return {...archive,role:'issue',label:'Sutarties'};
 const receipt=node?.paper_data?.document_reference_date;
 if(!receipt||receipt.reference_number!==ex44Value(node,'referenceNumber')||receipt.type!==ex44Value(node,'type')
  ||!['issue','loading'].includes(receipt.role)||!/^\d{4}-\d{2}-\d{2}$/.test(receipt.value)
  ||!Number.isFinite(Date.parse(receipt.value))||new Date(receipt.value).toISOString().slice(0,10)!==receipt.value)return null;
 return {...receipt,label:receipt.role==='loading'?'Pakrovimo':'Išdavimo'};
}
// Apply only recomputed source-bound local-date proposals; canonical XML
// values (including dateOfValidity) and other pending edits are retained.
export function applyEx44SourceDates(spec,tree,entries){
 let next=tree;
 for(const entry of entries||[]){
  if(!/^Declaration\/GoodsShipment\[1\]\/(?:SupportingDocument\[[1-9]\d?\]|Consignment\[1\]\/TransportDocument\[[1-9]\d?\]|GoodsItem\[[1-9]\d*\]\/SupportingDocument\[[1-9]\d?\])$/.test(entry.path))throw Error('Netinkamas dokumento datos kelias.');
  const field=paperField(spec,next,entry.path),node=field.node,receipt=entry.value;
  if(!node||field.ambiguous||!ex44DocumentDate({...node,paper_data:{document_reference_date:receipt}}))throw Error('Dokumento datos šaltinis nesutampa su dokumentu.');
  const old=node.paper_data?.document_reference_date;
  if(old&&JSON.stringify(old)!==JSON.stringify(receipt))throw Error('Dokumento data jau pakeista; reikalinga peržiūra.');
  next=replacePaperNode(spec,next,entry.path,{...node,paper_data:{...(node.paper_data||{version:1,profile:spec.id}),document_reference_date:structuredClone(receipt)}});
 }
 return next;
}
export function ex44Value(node,tag){
 const values=node.children.filter(child=>child.tag===tag);
 if(values.length>1)fail('Dviprasmiškas dokumento laukas: '+tag+'.');
 return values[0]?.text||'';
}
function context(spec,tree,item,mode){
 if(spec.id!=='ex-ie515-3.10'||!['documents','additional'].includes(mode)||!Number.isInteger(item)||item<1)fail('Nepasiekiamas EX 44 laukelio sąrašas.');
 const paths=paperPaths(spec,item),goods=paperField(spec,tree,paths.goods);
 if(!goods.available||goods.ambiguous||!goods.node)fail('Pasirinkta prekė nerasta arba dviprasmiška.');
 return paths;
}
function parentPath(paths,kind,scope){
 if(scope==='goods')return paths.goods;
 if(scope!=='shipment')fail('Nežinomas dokumento lygmuo.');
 return kind==='Authorisation'?paths.root:kind==='TransportDocument'?paths.consignment:paths.shipment;
}
export function ex44Targets(spec,tree,item=1,mode='documents'){
 const paths=context(spec,tree,item,mode),kinds=mode==='additional'?[['AdditionalInformation','Papildoma informacija']]:ex44Kinds;
 return kinds.flatMap(([kind,label])=>(item===1?['goods','shipment']:['goods']).flatMap(scope=>{
  const path=parentPath(paths,kind,scope),parent=paperField(spec,tree,path),schema=parent.schema?.children.find(child=>child.tag===kind);
  if(parent.ambiguous)fail('Dviprasmiškas dokumentų lygmuo.');
  if(!schema)return [];
  return [{kind,label,scope,parentPath:path,schema}];
 }));
}
export function ex44Rows(spec,tree,item=1,mode='documents'){
 const targets=ex44Targets(spec,tree,item,mode),result=[];
 // Native first-goods list includes declaration-wide rows; later goods do not.
 for(const scope of ['shipment','goods'])for(const target of targets.filter(t=>t.scope===scope)){
  const parent=paperField(spec,tree,target.parentPath);
  (parent.node?.children||[]).filter(node=>node.tag===target.kind).forEach((node,index)=>{
   for(const child of target.schema.children)ex44Value(node,child.tag);
   result.push({...target,path:target.parentPath+'/'+target.kind+`[${index+1}]`,node,
    code:ex44Value(node,mode==='additional'?'code':'type'),reference:ex44Value(node,'referenceNumber'),
    date:ex44Value(node,'dateOfValidity'),text:ex44Value(node,'text'),sequence:ex44Value(node,'sequenceNumber')});
  });
 }
 return result;
}
function rowAt(spec,tree,path,item,mode){return ex44Rows(spec,tree,item,mode).find(row=>row.path===path)||fail('Dokumento eilutė nepasiekiama šiame lange.');}
function nextSequence(rows){
 const used=new Set(rows.map(row=>ex44Value(row,'sequenceNumber')).filter(value=>/^\d+$/.test(value)).map(value=>BigInt(value).toString()));
 let number=1;while(used.has(String(number)))number++;
 if(number>99999)fail('Nebėra laisvo eilutės numerio.');
 return String(number);
}
function withSequence(node,value){return {...node,children:node.children.some(child=>child.tag==='sequenceNumber')?node.children.map(child=>child.tag==='sequenceNumber'?{...child,text:value}:child):[{tag:'sequenceNumber',text:value,children:[]},...node.children]};}
const normalizedPath=path=>path.replace(/\[1\](?=\/|$)/g,'');
export function ex44PathState(conditions=[],path){
 const current=normalizedPath(path),matches=conditions.filter(condition=>{
  const target=normalizedPath(condition.path);
  return condition.status==='prohibited'&&(current===target||current.startsWith(target+'/')||current.startsWith(target+'['));
 });
 return {prohibited:matches.length>0,reason:matches.map(condition=>condition.reason).filter(Boolean).join(' ')};
}
function conditionNodes(tree,path){
 const parts=path.split('/');if(parts.shift()!==tree.tag)return [];
 let nodes=[tree];
 for(const part of parts){
  const match=/^([A-Za-z][A-Za-z0-9]*)(?:\[([1-9]\d*)\])?$/.exec(part);
  if(!match)return [];
  nodes=nodes.flatMap(node=>{const children=node.children.filter(child=>child.tag===match[1]);return match[2]?children.slice(Number(match[2])-1,Number(match[2])):children});
 }
 return nodes;
}
function correctionOnly(before,after){
 if(!before)return !meaningful(after);
 if(after.tag!==before.tag||(after.text&&after.text!==before.text))return false;
 const metadata=node=>JSON.stringify(Object.fromEntries(Object.entries(node).filter(([key])=>!['text','children'].includes(key))));
 if(metadata(before)!==metadata(after))return false;
 const available=[...before.children];
 // Match unchanged children first, then cleared children, to retain multiplicity.
 const pending=[];
 for(const child of after.children){const at=available.findIndex(old=>JSON.stringify(old)===JSON.stringify(child));if(at>=0)available.splice(at,1);else pending.push(child)}
 for(const child of pending){const at=available.findIndex(old=>correctionOnly(old,child));if(at>=0)available.splice(at,1);else if(meaningful(child))return false}
 return true;
}
export function guardEx44Changes(before,after,{readOnly=false,conditions=[]}={}){
 if(readOnly)fail('Ši deklaracija skirta tik peržiūrėti.');
 for(const condition of conditions.filter(condition=>condition.status==='prohibited')){
  const available=[...conditionNodes(before,condition.path)],pending=[];
  for(const node of conditionNodes(after,condition.path)){
   const at=available.findIndex(old=>JSON.stringify(old)===JSON.stringify(node));
   if(at>=0)available.splice(at,1);else pending.push(node);
  }
  for(const node of pending){
   const at=available.findIndex(old=>correctionOnly(old,node));
   if(at>=0)available.splice(at,1);
   else if(meaningful(node))fail('Šie duomenys pagal deklaracijos sąlygas netaikomi. Galima pašalinti netaikomą reikšmę. '+(condition.reason||condition.path));
  }
 }
 return after;
}
export function addEx44Row(spec,tree,item,mode,kind,scope,options={}){
 const target=ex44Targets(spec,tree,item,mode).find(t=>t.kind===kind&&t.scope===scope);
 if(!target)fail('Ši dokumento grupė netaikoma pasirinktam lygiui.');
 const parent=paperField(spec,tree,target.parentPath),existing=(parent.node?.children||[]).filter(child=>child.tag===kind);
 const condition=ex44PathState(options.conditions,target.parentPath+'/'+kind);
 if(condition.prohibited)fail('Ši dokumentų grupė pagal deklaracijos sąlygas netaikoma. '+condition.reason);
 if(existing.length>=target.schema.max)fail('Pasiektas leistinas dokumentų skaičius.');
 const node=withSequence(blankNode(target.schema),nextSequence(existing)),path=target.parentPath+'/'+kind+`[${existing.length+1}]`;
 return {tree:guardEx44Changes(tree,replacePaperNode(spec,tree,path,node),options),path};
}
export function removeEx44Row(spec,tree,path,item=1,mode='documents',options={}){
 const row=rowAt(spec,tree,path,item,mode),parent=paperField(spec,tree,row.parentPath);
 const same=parent.node.children.filter(node=>node.tag===row.kind);
 if(same.length<=row.schema.min)fail('Privalomos dokumentų grupės pašalinti negalima.');
 return guardEx44Changes(tree,replacePaperNode(spec,tree,row.parentPath,{...parent.node,children:parent.node.children.filter(node=>node!==row.node)}),options);
}
function meaningful(node){
 return Boolean(node.text||node.children.some(meaningful)||Object.keys(node).some(key=>!['tag','text','children'].includes(key)));
}
export function moveEx44Row(spec,tree,path,scope,item=1,mode='documents',options={}){
 const row=rowAt(spec,tree,path,item,mode);
 if(scope===row.scope)return {tree:guardEx44Changes(tree,tree,options),path};
 const target=ex44Targets(spec,tree,item,mode).find(t=>t.kind===row.kind&&t.scope===scope);
 if(!target)fail('Šis lygmens pakeitimas neprieinamas. Siuntos įrašai tvarkomi prie pirmos prekės.');
 const condition=ex44PathState(options.conditions,target.parentPath+'/'+row.kind);
 if(condition.prohibited)fail('Pasirinktame lygyje ši dokumentų grupė netaikoma. '+condition.reason);
 const allowed=new Set(target.schema.children.map(child=>child.tag));
 const sourceFields=new Set(row.schema.children.map(child=>child.tag));
 const extra=row.node.children.filter(child=>!allowed.has(child.tag)&&(!sourceFields.has(child.tag)||meaningful(child)));
 if(extra.length)fail('Perkelti negalima: kitame lygyje nėra laukų '+extra.map(child=>child.tag).join(', ')+'. Duomenys nepakeisti.');
 const parent=paperField(spec,tree,target.parentPath),existing=(parent.node?.children||[]).filter(child=>child.tag===row.kind);
 if(existing.length>=target.schema.max)fail('Pasiektas leistinas dokumentų skaičius kitame lygyje.');
 let node={...row.node,children:target.schema.children.flatMap(field=>row.node.children.filter(child=>child.tag===field.tag))};
 const sequence=ex44Value(node,'sequenceNumber');
 if(!/^\d{1,5}$/.test(sequence)||BigInt(sequence)===0n||existing.some(other=>/^\d+$/.test(ex44Value(other,'sequenceNumber'))&&BigInt(ex44Value(other,'sequenceNumber'))===BigInt(sequence)))node=withSequence(node,nextSequence(existing));
 const next=removeEx44Row(spec,tree,path,item,mode),destination=target.parentPath+'/'+row.kind+`[${existing.length+1}]`;
 return {tree:guardEx44Changes(tree,replacePaperNode(spec,next,destination,node),options),path:destination};
}
// Native UniqueKey is IKODAS+IPAVAD+INUMER+IDATA. IKODAS has no independent
// canonical field. Therefore this is deliberately a conservative canonical
// duplicate review, never an assertion of identical legacy-key semantics.
function signature(node){
 const normalize=value=>Array.isArray(value)?value.map(normalize):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,normalize(value[key])])):value;
 return JSON.stringify(normalize({...node,children:node.children.map(child=>child.tag==='sequenceNumber'?{...child,text:''}:child)}));
}
export function ex44Duplicates(spec,tree,item=1,mode='documents'){
 const groups=new Map();
 for(const row of ex44Rows(spec,tree,item,mode)){
  if(!row.code.trim()||mode==='documents'&&!row.reference.trim()&&row.schema.children.find(field=>field.tag==='referenceNumber')?.min>0)continue;
  const key=JSON.stringify([row.scope,row.kind,row.code,mode==='additional'?row.text:row.reference,mode==='additional'?'':row.date]);
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(row);
 }
 return [...groups].filter(([,rows])=>rows.length>1).map(([key,rows])=>({key,rows,
  removable:rows.slice(1).filter(row=>signature(row.node)===signature(rows[0].node)).map(row=>row.path)}));
}
export function removeEx44Duplicates(spec,tree,paths,item=1,mode='documents',options={}){
 if(!Array.isArray(paths)||new Set(paths).size!==paths.length)fail('Netinkamas dublikatų pasirinkimas.');
 const allowed=new Set(ex44Duplicates(spec,tree,item,mode).flatMap(group=>group.removable));
 if(paths.some(path=>!allowed.has(path)))fail('Pašalinti galima tik pasirinktus visiškai sutampančius įrašus; skirtingi papildomi duomenys turi likti.');
 const next=[...paths].sort((a,b)=>b.localeCompare(a,undefined,{numeric:true})).reduce((result,path)=>removeEx44Row(spec,result,path,item,mode),tree);
 return guardEx44Changes(tree,next,options);
}
export function commitEx44Draft(initial,current,draft,options=false){
 options=typeof options==='boolean'?{readOnly:options}:options;
 if(options.readOnly)fail('Ši deklaracija skirta tik peržiūrėti.');
 if(initial!==current)fail('Deklaracija pasikeitė. Uždarykite langą ir atverkite jį iš naujo.');
 return JSON.stringify(initial)===JSON.stringify(draft)?current:guardEx44Changes(initial,draft,options);
}

// Native AdditionalInformation.IsEmpty means both code and text are empty.
// Only a plain canonical empty row is disposable here: imported metadata,
// unrecognised children, whitespace and partially entered values are retained.
export function ex44EmptyAdditionalRows(spec,tree,item=1){
 const plain=node=>Object.keys(node).every(key=>['tag','text','children'].includes(key));
 return ex44Rows(spec,tree,item,'additional').filter(row=>{
  const node=row.node;
  return plain(node)&&node.text===''&&node.children.every(child=>plain(child)&&child.children.length===0&&
   (child.tag==='sequenceNumber'?/^\d{1,5}$/.test(child.text)&&BigInt(child.text)>0n:
    ['code','text'].includes(child.tag)&&child.text===''));
 });
}

export function commitEx44Form(spec,initial,current,draft,item=1,mode='documents',options={}){
 // Validate ownership/staleness even when cleanup would reduce to a no-op.
 commitEx44Draft(initial,current,draft,options);
 context(spec,draft,item,mode);
 if(mode!=='additional')return commitEx44Draft(initial,current,draft,options);
 let next=draft;
 const paths=ex44EmptyAdditionalRows(spec,draft,item).map(row=>row.path)
  .sort((a,b)=>b.localeCompare(a,undefined,{numeric:true}));
 for(const path of paths)next=removeEx44Row(spec,next,path,item,mode,options);
 return commitEx44Draft(initial,current,next,options);
}
