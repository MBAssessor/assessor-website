import {paperField,paperPaths} from './paperBlankModel.js';

export function supplementRows(spec,kind,item=1){
 const p=paperPaths(spec,item),ex=spec.id==='ex-ie515-3.10';
 const row=(label,path,width='short')=>({label,path,width});
 if(kind==='item'&&ex)return [
  {...row('Saugumo elementai',p.root+'/security[1]','code'),readOnly:true,shared:true,security:true},
  {...row('CUS kodas',p.goods+'/cusCode[1]'),cus:true},
  {label:'JT pavojingų krovinių kodai (UNDG)',path:p.goods+'/DangerousGoods',group:true,dangerous:true,secondary:true},
  {...row('S29. Transporto išlaidų apmokėjimo būdas',p.consignment+'/TransportCharges[1]/methodOfPayment[1]','code'),readOnly:true,shared:true},
  {...row('Komercinis prekių siuntos registracijos Nr. (bendras)',p.consignment+'/referenceNumberUCR[1]','long'),shared:true},
  row('15a. Šalies siuntėjos kodas',p.goods+'/countryOfExport[1]','code'),
  row('17a. Šalies gavėjos kodas',p.goods+'/countryOfDestination[1]','code'),
  {...row('Eilės numeris kultūros vertybių leidime/licencijoje',p.goods),localKey:'culture_license_item_number'},
 ];
 if(kind==='item')return [
  row('15a. Šalies siuntėjos kodas',p.goods+(ex?'/countryOfExport[1]':'/countryOfDispatch[1]'),'code'),
  row('17a. Šalies gavėjos kodas',p.goods+'/countryOfDestination[1]','code'),
  row('Šalies gavėjos patikslinimas',p.goods+'/ccQualifierOfDestination[1]','code'),
 ];
 const common=[row('Priėmimo data',p.shipment+'/dateOfAcceptance[1]'),row('Prižiūrinti muitinės įstaiga',p.root+'/SupervisingCustomsOffice[1]/referenceNumber[1]')];
 const reference=row('Komercinis prekių siuntos registracijos numeris (UCR)',p.consignment+'/referenceNumberUCR[1]','long');
 return ex?[
  row('Saugos ir saugumo požymis',p.root+'/security[1]','code'),
  row('S29. Transporto išlaidų apmokėjimo būdas',p.consignment+'/TransportCharges[1]/methodOfPayment[1]','code'),
  row('S32. Ypatingų aplinkybių rodiklis',p.root+'/specificCircumstanceIndicator[1]','code'),
  {label:'S13. Šalių, per kurias vežamos prekės, kodai',path:p.consignment+'/CountryOfRoutingOfConsignment',group:true},
  ...common,{...row('EORI kodas',p.consignment+'/Carrier[1]/identificationNumber[1]','medium'),carrier:true},reference,
 ]:[...common,reference];
}

// A modal draft never replaces a declaration that changed while it was open.
export function commitSupplementDraft(initial,current,draft){
 if(current!==initial)throw new Error('Deklaracija pasikeitė. Uždarykite langą ir atverkite jį iš naujo.');
 return JSON.stringify(initial)===JSON.stringify(draft)?current:draft;
}

export const documentKinds=[['SupportingDocument','Pridedami dokumentai'],['TransportDocument','Transporto dokumentai'],['AdditionalReference','Papildomos nuorodos']];
export function documentParent(spec,tree,level,kind,item=1,paths=null){
 const p=paths||paperPaths(spec,item);
 return (level==='goods'?[p.goods]:level==='house'?[p.house]:[p.shipment,p.consignment]).filter(Boolean).find(path=>paperField(spec,tree,path+'/'+kind).available)||null;
}
export function supplementDocuments(spec,tree,item=1,paths=null){
 const p=paths||paperPaths(spec,item),result=[],seen=new Set();
 for(const [level,path] of [['shipment',p.shipment],['shipment',p.consignment],['house',p.house],['goods',p.goods]]){
  if(!path||seen.has(path))continue;seen.add(path);
  const parent=paperField(spec,tree,path);
  if(!parent.available||parent.ambiguous||!parent.node)continue;
  for(const [tag,label] of documentKinds){
   if(!parent.schema.children.some(s=>s.tag===tag))continue;
   parent.node.children.filter(n=>n.tag===tag).forEach((node,index)=>{
    const value=tag=>node.children.find(n=>n.tag===tag)?.text||'';
    result.push({path:path+'/'+tag+`[${index+1}]`,level,label,code:value('type'),reference:value('referenceNumber'),date:value('dateOfValidity')});
   });
  }
 }
 return result;
}
