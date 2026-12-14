const labels={Carrier:'Vežėjas',Consignor:'Siuntėjas',Consignee:'Gavėjas',Exporter:'Eksportuotojas',Importer:'Importuotojas',Declarant:'Deklarantas',Representative:'Atstovas',Seller:'Pardavėjas',Buyer:'Pirkėjas'};
export function xmlParties(tree){
 const result=[];
 function visit(node,path){
  const value=(n,tag)=>n?.children?.find(c=>c.tag===tag)?.text?.trim()||'';
  if(labels[node.tag]){
   const address=node.children?.find(c=>c.tag==='Address');
   const party={name:value(node,'name'),eori:value(node,'identificationNumber'),country:value(address,'country'),city:value(address,'city'),street:value(address,'streetAndNumber'),postcode:value(address,'postcode')};
   if(party.name||party.eori)result.push({path,label:labels[node.tag],party});
  }
  const counts={};for(const child of node.children||[]){counts[child.tag]=(counts[child.tag]||0)+1;visit(child,path+'/'+child.tag+'['+counts[child.tag]+']')}
 }
 if(tree)visit(tree,tree.tag);return result;
}
export function matchingParties(items,party){
 const normalized=x=>String(x||'').trim().toUpperCase();
 return items.filter(p=>party.eori?normalized(p.eori)===normalized(party.eori):normalized(p.name)===normalized(party.name));
}
