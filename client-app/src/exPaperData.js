import {paperField,replacePaperNode,setPaperValue} from './paperBlankModel.js';
import {partyEditValues,partySnapshot} from './partyApplication.js';
import {normalizeExUnitCode,normalizeExUnitQuantity,exUnitRowState} from './exUnitModel.js';

export const EX_PROFILE='ex-ie515-3.10';
export function paperValue(node,key){return node?.paper_data?.values?.[key]||''}
export function withPaperValue(node,key,value){
 const data=node.paper_data||{version:1,profile:EX_PROFILE};
 return {...node,paper_data:{...data,values:{...data.values,[key]:value}}};
}
export function setLocalValue(spec,tree,path,key,value){
 const node=paperField(spec,tree,path).node;
 if(!node)throw new Error('Pirmiausia pridėkite prekės įrašą.');
 return replacePaperNode(spec,tree,path,withPaperValue(node,key,value));
}
const carrierPath='Declaration/GoodsShipment[1]/Consignment[1]/Carrier[1]';
export function principalValue(spec,tree){
 const saved=tree.paper_data?.principal,carrier=paperField(spec,tree,carrierPath);
 const eori=carrier.node?.children.find(n=>n.tag==='identificationNumber')?.text||'';
 // A later MDAS edit of Carrier must not display the previous identity's card.
 if((carrier.node||tree.paper_data?.principal_linked)&&eori!==(saved?.eori||''))return {name:'',eori,registry_kind:'unclassified',details:{}};
 return saved||{name:'',eori,details:{}};
}
export function setPrincipal(spec,tree,party){
 if(spec.id!==EX_PROFILE)throw new Error('50 laukelio sąsaja skirta EX blankui.');
 const carrier=paperField(spec,tree,carrierPath);
 if(!carrier.available||carrier.ambiguous)throw new Error('Patikslinkite vežėjo duomenis MDAS lange.');
 let next=tree;
 if(party.eori)next=setPaperValue(spec,next,carrierPath+'/identificationNumber[1]',party.eori);
 else if(carrier.node){
  const path=carrierPath.slice(0,carrierPath.lastIndexOf('/')),consignment=paperField(spec,next,path).node;
  next=replacePaperNode(spec,next,path,{...consignment,children:consignment.children.filter(n=>n.tag!=='Carrier')});
 }
 const data=tree.paper_data||{version:1,profile:EX_PROFILE};
 // Native HxByExportFiller copies D50 EORI to Carrier, not a transit holder.
 // Carrier in IE515 has only identificationNumber; the full card stays local.
 return {...next,paper_data:{...data,principal:partySnapshot(party),principal_linked:true}};
}
export function changePrincipalEori(spec,tree,eori){
 const previous=principalValue(spec,tree);
 if(eori===(previous?.eori||''))return tree;
 // An identifier typed for another party must never inherit the old party's
 // registry id, bank account, documents or personal contact details.
 return setPrincipal(spec,tree,{eori,name:'',registry_kind:'unclassified',details:{}});
}
export function companyAt(spec,tree,path){
 const {schema,node}=paperField(spec,tree,path);
 return schema?partyEditValues(schema,node):null;
}
export function copyTransport(spec,tree,source,destination){
 const from=paperField(spec,tree,source),to=paperField(spec,tree,destination);
 if(!from.available||!to.available||from.ambiguous||to.ambiguous)throw new Error('Patikslinkite transporto įrašus sąraše.');
 const rows=paperField(spec,tree,source.slice(0,source.lastIndexOf('/'))).node?.children?.filter(n=>n.tag===from.schema.tag)||[];
 const targets=paperField(spec,tree,destination.slice(0,destination.lastIndexOf('/'))).node?.children?.filter(n=>n.tag===to.schema.tag)||[];
 if(rows.length>1||targets.length>1)throw new Error('Yra keli transporto įrašai. Pasirinkite konkretų įrašą sąraše.');
 let next=tree;
 for(const tag of ['identificationNumber','nationality'])next=setPaperValue(spec,next,destination+'/'+tag+'[1]',paperField(spec,tree,source+'/'+tag+'[1]').value);
 return next;
}
export function copyDeliveryCompany(spec,tree,source,destination){
 const party=companyAt(spec,tree,source);
 return copyDeliveryValues(spec,tree,party,destination);
}
export function copyDeliveryValues(spec,tree,party,destination){
 if(!party)throw new Error('Organizacijos duomenys nepasiekiami.');
 let next=setPaperValue(spec,tree,destination+'/location[1]',(party.city||'').trimEnd());
 // Match Avilda: an absent country does not erase an already selected destination.
 if(party.country)next=setPaperValue(spec,next,destination+'/country[1]',party.country);
 return next;
}
export function copyPrincipal(spec,tree,path){
 const party=companyAt(spec,tree,path);
 if(!party)throw new Error('Organizacijos duomenys nepasiekiami.');
 return setPrincipal(spec,tree,party);
}
export function setCommodityCode(spec,tree,path,value){
 const raw=value.replace(/[.\s]/g,'');
 if(!/^\d{0,8}$/.test(raw))throw new Error('Prekės kodą sudaro iki 8 skaitmenų.');
 let next=setPaperValue(spec,tree,path+'/harmonisedSystemSubheadingCode[1]',raw.slice(0,6));
 return setPaperValue(spec,next,path+'/combinedNomenclatureCode[1]',raw.slice(6));
}
export function commodityCode(spec,tree,path){
 const hs=paperField(spec,tree,path+'/harmonisedSystemSubheadingCode[1]').value;
 const cn=paperField(spec,tree,path+'/combinedNomenclatureCode[1]').value;
 return [hs.slice(0,4),hs.slice(4),cn].filter(Boolean).join('.');
}

export function localRows(node,key){return structuredClone(node?.paper_data?.[key]||[])}
export function setLocalRows(spec,tree,path,key,rows){
 if(!['additional_units','cargo_description','additional_return_codes'].includes(key)||!Array.isArray(rows)||rows.length>1000)throw new Error('Netinkamas blanko sąrašas.');
 const node=paperField(spec,tree,path).node;
 if(node?.tag!=='GoodsItem')throw new Error('Pasirinkite prekės įrašą.');
 return replacePaperNode(spec,tree,path,{...node,paper_data:{...(node.paper_data||{version:1,profile:EX_PROFILE}),[key]:structuredClone(rows)}});
}
// Avilda's additional-unit list exposes both 41 and 31.3 as linked rows.
export function unitRows(spec,tree,path){
 const node=paperField(spec,tree,path).node;
 return [{_main:'41',title:'41 laukelis',unit:paperValue(node,'supplementary_unit'),quantity:paperField(spec,tree,path+'/supplementaryUnits[1]').value},
  {_main:'313',title:'31.3 laukelis',unit:paperValue(node,'quantity_unit'),quantity:paperValue(node,'quantity')},...localRows(node,'additional_units')];
}
export function applyUnitRows(spec,tree,path,rows,options={}){
 const goods=paperField(spec,tree,path);
 if(spec.id!==EX_PROFILE||goods.node?.tag!=='GoodsItem'||goods.ambiguous)throw new Error('Pasirinkite vienareikšmį EX prekės įrašą.');
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(!Array.isArray(rows)||rows.length<2||rows.length>1002||rows.some(r=>!r||typeof r!=='object'||Array.isArray(r)))throw new Error('Netinkamas matavimo vienetų sąrašas.');
 const source=unitRows(spec,tree,path),main={};
 for(const kind of ['41','313']){
  const selected=rows.filter(r=>r._main===kind);
  if(selected.length!==1)throw new Error('Trūksta pagrindinių matavimo vienetų eilučių arba jos kartojasi.');
  const row=selected[0],before=source.find(r=>r._main===kind),state=exUnitRowState(spec,tree,path,kind,options);
  if(!state.editable){
   if(row.unit!==before.unit||row.quantity!==before.quantity)throw new Error(before.title+': '+(state.reason||'laukas neaktyvus.'));
   main[kind]=before;continue;
  }
  main[kind]={...row,unit:normalizeExUnitCode(row.unit),quantity:normalizeExUnitQuantity(row.quantity,{positive:kind==='41',label:before.title})};
 }
 const additional=rows.filter(r=>!r._main).map((r,i)=>{
  if(typeof r.title!=='string'||r.title.length>200)throw new Error(`Papildoma eilutė ${i+1}: aprašymas per ilgas arba netinkamas.`);
  return {...r,title:r.title,unit:normalizeExUnitCode(r.unit),quantity:normalizeExUnitQuantity(r.quantity,{label:`Papildoma eilutė ${i+1}`})};
 });
 if(additional.length>1000||rows.some(r=>r._main&&!['41','313'].includes(r._main)))throw new Error('Netinkama matavimo vienetų eilutė.');
 let next=tree;
 if(main['41'].quantity!==source[0].quantity)next=setPaperValue(spec,next,path+'/supplementaryUnits[1]',main['41'].quantity);
 if(main['41'].unit!==source[0].unit)next=setLocalValue(spec,next,path,'supplementary_unit',main['41'].unit);
 if(main['313'].quantity!==source[1].quantity)next=setLocalValue(spec,next,path,'quantity',main['313'].quantity);
 if(main['313'].unit!==source[1].unit)next=setLocalValue(spec,next,path,'quantity_unit',main['313'].unit);
 return JSON.stringify(additional)===JSON.stringify(source.slice(2))?next:setLocalRows(spec,next,path,'additional_units',additional);
}
