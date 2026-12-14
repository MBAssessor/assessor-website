import {blankNode,paperField,paperPaths,replacePaperNode} from './paperBlankModel.js';
import {applyParty,partyEditValues} from './partyApplication.js';
import {EX_PROFILE} from './exPaperData.js';

const present=p=>Boolean(p.eori||p.name||p.street);
const identity=p=>p.eori?.trim()?['eori',p.eori.trim()]:['address',p.name,p.street,p.country,p.postcode,p.city];
const same=(a,b)=>JSON.stringify(identity(a))===JSON.stringify(identity(b));
function at(spec,tree,path){
 const f=paperField(spec,tree,path),party=partyEditValues(f.schema,f.node);
 const staleIdentity=f.node?.registry_snapshot&&(f.node.registry_snapshot.eori||'')!==party.eori;
 return {...f,staleIdentity,party:staleIdentity?{...party,details:{}}:party};
}

export function changeExPartyIdentity(spec,tree,path,eori){
 const current=at(spec,tree,path);
 if(current.party.eori===eori)return tree;
 let node=applyParty(current.schema,blankNode(current.schema),{eori,name:'',details:{},registry_kind:'unclassified'},{clearEmpty:true}).next;
 const status=current.node?.children.find(c=>c.tag==='status');
 if(status)node={...node,children:node.children.map(c=>c.tag==='status'?structuredClone(status):c)};
 return replacePaperNode(spec,tree,path,node);
}

// Avilda HxByExportFiller.GetDefaultDeclarant uses Exporter. Its inherited
// PrepareDeclarant selects Representative when the box in field 14 is checked.
// Merely reading an older draft must never rewrite either customs participant.
export function exRepresentation(spec,tree){
 const p=paperPaths(spec),rep=at(spec,tree,p.representative),decl=at(spec,tree,p.declarant),exporter=at(spec,tree,p.exporter);
 const stored=tree.paper_data?.declarant_source;
 if(stored==='field14'&&!present(rep.party))return {source:'field14',field14Path:p.declarant};
 const legacy=!stored&&!present(rep.party)&&present(decl.party)&&!same(decl.party,exporter.party);
 const field14Path=legacy?p.declarant:p.representative;
 if(legacy)return {source:'field14',field14Path,legacy:true};
 if(stored&&same(decl.party,stored==='field14'?rep.party:exporter.party))return {source:stored,field14Path};
 if(present(rep.party)&&same(decl.party,rep.party))return {source:'field14',field14Path};
 if(!present(decl.party)||same(decl.party,exporter.party))return {source:'exporter',field14Path};
 return {source:'custom',field14Path};
}

function copyParty(spec,tree,sourcePath,targetPath,{contactPath=sourcePath}={}){
 const source=at(spec,tree,sourcePath),target=at(spec,tree,targetPath),contact=at(spec,tree,contactPath);
 const d=source.party.details||{},cd=contact.party.details||{};
 const party={...source.party,details:{...d,...Object.fromEntries(['representative_name','representative_phone','representative_email','contact_name','phone','email'].map(k=>[k,cd[k]||'']))}};
 let node=applyParty(target.schema,blankNode(target.schema),party,{clearEmpty:true}).next;
 const contacts=contact.staleIdentity?[]:contact.node?.children.filter(c=>c.tag==='ContactPerson')||[];
 if(contacts.length&&target.schema.children.some(c=>c.tag==='ContactPerson'))node={...node,children:[...node.children.filter(c=>c.tag!=='ContactPerson'),...structuredClone(contacts)]};
 // The representation status belongs to Representative, never to Declarant.
 if(target.schema.tag==='Representative'){
  const status=target.node?.children.find(c=>c.tag==='status');
  if(status)node={...node,children:node.children.map(c=>c.tag==='status'?structuredClone(status):c)};
 }
 return replacePaperNode(spec,tree,targetPath,node);
}

export function setExDeclarantSource(spec,tree,source,field14Path=exRepresentation(spec,tree).field14Path){
 if(spec.id!==EX_PROFILE||!['exporter','field14'].includes(source))throw new Error('Netinkamas EX deklaranto pasirinkimas.');
 const p=paperPaths(spec);
 const status=paperField(spec,tree,p.representative+'/status[1]').node?.text??tree.paper_data?.representation_status??'';
 if(source==='field14'){
  let next=copyParty(spec,tree,field14Path,p.declarant);
  // R675LT: the same EORI cannot be both Declarant and Representative.
  // The field-14 card lives on Declarant in this mode, retaining all contacts.
  next={...next,children:next.children.filter(n=>n.tag!=='Representative')};
  return {...next,paper_data:{...(next.paper_data||{version:1,profile:EX_PROFILE}),declarant_source:source,representation_status:status}};
 }
 let next=field14Path===p.declarant?copyParty(spec,tree,p.declarant,p.representative):tree;
 if(field14Path===p.declarant&&status){
  const rep=paperField(spec,next,p.representative).node;
  next=replacePaperNode(spec,next,p.representative,{...rep,children:rep.children.map(n=>n.tag==='status'?{...n,text:status}:n)});
 }
 const sourcePath=source==='field14'?p.representative:p.exporter;
 const company=at(spec,next,sourcePath),d=company.party.details||{};
 const completeContact=Boolean((d.representative_name||d.contact_name)&&(d.representative_phone||d.phone)&&(d.representative_email||d.email));
 next=copyParty(spec,next,sourcePath,p.declarant,{contactPath:source==='exporter'&&!completeContact?p.representative:sourcePath});
 return {...next,paper_data:{...(next.paper_data||{version:1,profile:EX_PROFILE}),declarant_source:source}};
}

export function setExRepresentationStatus(spec,tree,status){
 if(!['','2','3'].includes(status))throw new Error('Atstovavimo būdas turi būti 2 arba 3.');
 const next=setExDeclarantSource(spec,tree,'field14');
 return {...next,paper_data:{...next.paper_data,representation_status:status}};
}

export function syncExRepresentationEdit(spec,before,after){
 const state=exRepresentation(spec,before);
 // A separately entered declarant remains independent until an explicit choice.
 return state.source==='custom'?after:setExDeclarantSource(spec,after,state.source,state.field14Path);
}
