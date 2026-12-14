export const partyFields=['Consignor','Consignee','Importer','Exporter','Declarant','Representative','Carrier','Seller','Buyer','HolderOfTheTransitProcedure'];
export function partySnapshot(party){
 return Object.fromEntries(['id','version','registry_kind','name','eori','country','city','street','postcode','details'].filter(k=>party[k]!==undefined).map(k=>[k,structuredClone(party[k])]));
}
export function partyUsesIdentification(schema,eori){
 if(!schema?.path?.startsWith('IE515.'))return false;
 const rules=schema.children?.find(c=>c.tag==='name')?.rules||[];
 return Boolean(eori?.trim())&&(rules.includes('R613LT')||(rules.includes('R645LT')&&eori.trim()!=='LT999999999999999'));
}
export function partyEditValues(schema,node){
 const original=node?.registry_snapshot||{};
 const child=(n,t)=>n?.children?.find(c=>c.tag===t),field=(n,t,fallback='')=>child(n,t)?child(n,t).text||'':fallback;
 const a=child(node,'Address'),c=child(node,'ContactPerson'),supports=tag=>schema?.children?.some(c=>c.tag===tag);
 const eori=field(node,'identificationNumber',supports('identificationNumber')?'':original.eori||''),identityOnly=partyUsesIdentification(schema,eori);
 const sameIdentity=eori===(original.eori||''),snapshot=sameIdentity?original:{},d=snapshot.details||{};
 const combined=[snapshot.name,d.name2].filter(Boolean).join(' '),currentName=identityOnly?(sameIdentity?combined:''):field(node,'name',supports('name')?'':combined);
 const sameName=currentName===combined;
 const fallback=(key)=>identityOnly?(sameIdentity?snapshot[key]||'':''):field(a,key==='street'?'streetAndNumber':key,supports('Address')?'':snapshot[key]||'');
 const details={...d,name2:sameName?d.name2||'':''};
 if(c){details.representative_name=field(c,'name');details.representative_phone=field(c,'phoneNumber');details.representative_email=field(c,'eMailAddress');}
 else if(supports('ContactPerson')){for(const key of ['representative_name','representative_phone','representative_email','contact_name','phone','email'])details[key]='';}
 return {...snapshot,registry_kind:snapshot.registry_kind||'unclassified',name:sameName?snapshot.name||'':currentName,eori,
  street:child(a,'street')&&!child(a,'streetAndNumber')?field(a,'street'):fallback('street'),country:fallback('country'),postcode:fallback('postcode'),city:fallback('city'),details};
}
export function applyParty(schema,node,party,{clearEmpty=false,replaceContacts=false}={}){
 const changes=[],d=party.details||{};
 const hasRepresentative=[d.representative_name,d.representative_phone,d.representative_email].some(Boolean);
 const contact=hasRepresentative?{name:d.representative_name||'',phoneNumber:d.representative_phone||'',eMailAddress:d.representative_email||''}:{name:d.contact_name||'',phoneNumber:d.phone||'',eMailAddress:d.email||''};
 const base={name:[party.name,d.name2].filter(Boolean).join(' '),identificationNumber:party.eori,TIRHolderIdentificationNumber:d.tir_holder_id};
 const address={country:party.country,city:party.city,streetAndNumber:party.street,street:party.street,postcode:party.postcode};
 const identityOnly=partyUsesIdentification(schema,party.eori);
 function removed(n,s,path){if(n.children?.length){for(const c of n.children){const cs=s.children?.find(x=>x.tag===c.tag);if(cs)removed(c,cs,path+'/'+c.tag)}}else if(n.text)changes.push({label:s.label,path,old:n.text,value:''});}
 function walk(s,n,path,values){
  const children=[...(n.children||[])];
  for(const c of s.children||[]){
   if(c.system)continue;
   if(s===schema&&((identityOnly&&['name','Address'].includes(c.tag))||(replaceContacts&&c.tag==='ContactPerson'))){
    for(let j=children.length-1;j>=0;j--)if(children[j].tag===c.tag){removed(children[j],c,path+'/'+c.tag+'['+(j+1)+']');children.splice(j,1)}
    if(identityOnly&&['name','Address'].includes(c.tag))continue;
   }
   let i=children.findIndex(x=>x.tag===c.tag),value=values[c.tag];
   if(!c.children.length&&(value||(clearEmpty&&Object.hasOwn(values,c.tag)))){
    const old=i<0?'':children[i].text||'';
    value=value||'';const replacement={tag:c.tag,text:String(value),children:[]};
    if(i<0)children.push(replacement);else children[i]=replacement;
    if(old!==String(value))changes.push({label:(s.tag==='ContactPerson'?'Kontaktinis asmuo · ':'')+c.label,path:path+'/'+c.tag,old,value:String(value)});
   }else if(c.tag==='Address'||c.tag==='ContactPerson'){
    const mapped=c.tag==='Address'?address:contact;
    if(!Object.values(mapped).some(Boolean)&&!(clearEmpty&&i>=0))continue;
    if(clearEmpty&&i>=0&&!Object.values(mapped).some(Boolean)){
     removed(children[i],c,path+'/'+c.tag);children.splice(i,1);continue;
    }
    const next=walk(c,i<0?{tag:c.tag,text:'',children:[]}:children[i],path+'/'+c.tag,mapped);
    if(c.tag==='ContactPerson'&&c.children.some(x=>x.tag==='sequenceNumber')&&!next.children.some(x=>x.tag==='sequenceNumber'))next.children.unshift({tag:'sequenceNumber',text:'1',children:[]});
    if(next.children.length){if(i<0)children.push(next);else children[i]=next}
   }
  }
  children.sort((a,b)=>s.children.findIndex(c=>c.tag===a.tag)-s.children.findIndex(c=>c.tag===b.tag));
  return {...n,children};
 }
 const next=walk(schema,node,schema.tag,base);
 if(clearEmpty){let index=0;next.children=next.children.map(c=>c.tag!=='ContactPerson'?c:{...c,children:c.children.map(v=>v.tag==='sequenceNumber'?{...v,text:String(++index)}:v)});}
 next.registry_snapshot=!clearEmpty&&!changes.length&&!party.id&&node.registry_snapshot?structuredClone(node.registry_snapshot):partySnapshot(party);
 return {next,changes,snapshotChanged:JSON.stringify(node.registry_snapshot||null)!==JSON.stringify(next.registry_snapshot)};
}
