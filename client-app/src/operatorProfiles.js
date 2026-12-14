import {applyParty} from './partyApplication.js';
import {setExDeclarantSource} from './exRepresentation.js';

export const operatorEnvironmentLabel=value=>({test:'TEST — muitinės testinė aplinka',prod:'Darbinė muitinės aplinka'}[value]||'Aplinka nepasirinkta');
const child=(n,tag)=>n?.children?.find(c=>c.tag===tag);
export function operatorBinding(tree){return tree?.paper_data?.operator_binding||null;}

// Complete an already selected source, never select a legal role from a blank.
// A saved exporter source can precede the machine's later exporter projection.
export function reconcileExplicitDeclarantSource(tree,spec){
 const meaningful=n=>Boolean(String(n?.text||'').trim()||(n?.children||[]).some(meaningful)||n?.registry_snapshot);
 const exporter=child(tree,'Exporter'),declarant=child(tree,'Declarant'),representative=child(tree,'Representative');
 const binding=operatorBinding(tree),eori=child(exporter,'identificationNumber')?.text?.trim();
 if(spec?.id!=='ex-ie515-3.10'||tree?.tag!=='Declaration'||tree.paper_data?.declarant_source!=='exporter'
  ||meaningful(declarant)||!eori||exporter?.registry_snapshot?.eori!==eori
  ||binding?.target_role!=='Representative'||!['test','prod'].includes(binding.environment)
  ||child(representative,'status')?.text!=='2'||!child(representative,'identificationNumber')?.text?.trim()
  ||child(representative,'identificationNumber')?.text?.trim()===eori)return tree;
 return setExDeclarantSource(spec,tree,'exporter');
}

export function checkedFormProfile(value,environment){
 if(!value||!['test','prod'].includes(environment)||value.environment!==environment||value.can_sign!==false||value.can_send!==false||value.authenticated_to_customs!==false
  ||!Number.isSafeInteger(value.version)||value.version<1||!/^[a-f0-9]{64}$/.test(value.sha256||'')||!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(value.id||'')
  ||typeof value.active!=='boolean'||!Array.isArray(value.missing)||!value.party_snapshot||!value.profile?.company?.name||!/^[A-Z]{2}[!-~]{1,15}$/.test(value.profile.company.eori||'')||!value.profile.operator?.name||!value.profile.operator.email)throw Error('Netinkamas pasirinktos aplinkos operatoriaus profilis.');
 return value;
}

export function profileCanInitialize(tree){
 const rep=child(tree,'Representative');
 return tree?.tag==='Declaration'&&!(rep?.children||[]).some(c=>c.text?.trim()||c.children?.some(n=>n.text?.trim()));
}

export function applyFormProfile(tree,spec,value,{environment,targetRole='Representative',representationStatus='2'}={}){
 const p=checkedFormProfile(value,environment);
 if(spec?.id!=='ex-ie515-3.10'||tree?.tag!=='Declaration'||!p.active||!['Representative','Declarant'].includes(targetRole))throw Error('Šio profilio pritaikyti negalima.');
 const schema=spec.tree.children.find(c=>c.tag===targetRole);
 if(!schema)throw Error('Šablone nėra pasirinkto vaidmens.');
 if(targetRole==='Representative'&&!['2','3'].includes(representationStatus))throw Error('Pasirinkite atstovavimo būdą.');
 const other=child(tree,targetRole==='Representative'?'Declarant':'Representative');
 if(child(other,'identificationNumber')?.text===p.profile.company.eori)throw Error('Ši įmonė jau įrašyta kitu vaidmeniu. Suderinkite deklarantą ir atstovą; jų tyliai nesukeičiame.');
 const before=child(tree,targetRole)||{tag:targetRole,text:'',children:[]};
 const party={...p.profile.company,registry_kind:p.profile.company.country==='LT'?'lt':'foreign',details:{representative_name:p.profile.operator.name,representative_phone:p.profile.operator.phone||'',representative_email:p.profile.operator.email}};
 let node=applyParty(schema,before,party,{clearEmpty:true,replaceContacts:true}).next;
 node.registry_snapshot=structuredClone(p.party_snapshot);
 if(targetRole==='Representative'){
  node={...node,children:node.children.filter(c=>c.tag!=='status').concat({tag:'status',text:representationStatus,children:[]})};
  node.children.sort((a,b)=>schema.children.findIndex(c=>c.tag===a.tag)-schema.children.findIndex(c=>c.tag===b.tag));
 }
 const next=structuredClone(tree),index=next.children.findIndex(c=>c.tag===targetRole);
 if(index<0)next.children.push(node);else next.children[index]=node;
 next.children.sort((a,b)=>spec.tree.children.findIndex(c=>c.tag===a.tag)-spec.tree.children.findIndex(c=>c.tag===b.tag));
 const existing=next.paper_data||{version:1,profile:spec.id};
 next.paper_data={...existing,operator_binding:{environment,profile_id:p.id,profile_version:p.version,profile_sha256:p.sha256,target_role:targetRole}};
 if(targetRole==='Representative'){
  const decl=child(tree,'Declarant'),exp=child(tree,'Exporter');
  if(tree.paper_data?.declarant_source==='exporter')next.paper_data.declarant_source='exporter';
  else if(child(decl,'identificationNumber')?.text?.trim()&&child(decl,'identificationNumber')?.text===child(exp,'identificationNumber')?.text)next.paper_data.declarant_source='exporter';
  else delete next.paper_data.declarant_source;
 }else next.paper_data.declarant_source='field14';
 return reconcileExplicitDeclarantSource(next,spec);
}

export function profilePreview(tree,spec,value,options){
 const next=applyFormProfile(tree,spec,value,options),role=options.targetRole||'Representative';
 const current=child(tree,role),proposed=child(next,role);
 const values=n=>{
  const snap=n?.registry_snapshot||{},a=child(n,'Address'),contact=child(n,'ContactPerson');
  return {eori:child(n,'identificationNumber')?.text||snap.eori||'',name:child(n,'name')?.text||snap.name||'',
   address:[child(a,'streetAndNumber')?.text||snap.street,child(a,'city')?.text||snap.city,child(a,'postcode')?.text||snap.postcode,child(a,'country')?.text||snap.country].filter(Boolean).join(', '),
   contact:child(contact,'name')?.text||'',email:child(contact,'eMailAddress')?.text||'',phone:child(contact,'phoneNumber')?.text||'',status:child(n,'status')?.text||''};
 };
 return {next,before:values(current),after:values(proposed)};
}
