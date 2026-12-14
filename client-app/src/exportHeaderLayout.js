import {resolveLayout,replaceLayoutParent} from './declarationLayout.js';
// Presentation only: blocks reference original schema/tree parents.
export function exportHeaderLayout(spec,tree){
 if(spec.id!=='ex-ie515-3.10'||spec.mode!=='new_declaration')return [];
 const blocks=[];
 function add(area,title,tags,parent=[],window=null){
  blocks.push({area,title,tags,parent,window});
 }
 add('exporter','2. Eksportuotojas',['Exporter']);
 add('identity','1. Deklaracija',['declarationType','additionalDeclarationType']);
 add('offices','Muitinės įstaigos',['CustomsOfficeOfExport','CustomsOfficeOfExit']);
 add('consignor','Siuntėjas',['Consignor'],['GoodsShipment','Consignment']);
 add('consignee','8. Gavėjas',['Consignee'],['GoodsShipment','Consignment']);
 add('declarant','14. Deklarantas',['Declarant']);
 add('representative','Atstovas',['Representative']);
 add('carrier','Siuntos UCR ir vežėjas',['referenceNumberUCR','Carrier'],['GoodsShipment','Consignment'],'mdas');
 add('mdas-general','Bendrieji požymiai, pateikimas ir priežiūra',['specificCircumstanceIndicator','security','dateAndTimeOfPresentationOfGoods','SupervisingCustomsOffice'],[],'mdas');
 add('mdas-shipment','Siuntos priėmimo data',['dateOfAcceptance'],['GoodsShipment'],'mdas');
 add('countries','15 / 17. Išsiuntimo ir paskirties šalys',['countryOfExport','countryOfDestination'],['GoodsShipment']);
 add('departure','18 / 19. Transportas išvykstant',['DepartureTransportMeans','containerIndicator'],['GoodsShipment','Consignment']);
 add('delivery','20. Pristatymo sąlygos',['DeliveryTerms'],['GoodsShipment']);
 add('border','21. Aktyvus transportas pasienyje',['ActiveBorderTransportMeans'],['GoodsShipment','Consignment']);
 add('invoice','22 / 23. Sąskaitos vertė ir valiuta',['invoiceCurrency','totalAmountInvoiced','exchangeRate']);
 add('modes','25 / 26. Transporto rūšys',['modeOfTransportAtBorder','inlandModeOfTransport'],['GoodsShipment','Consignment']);
 add('transaction','24. Sandorio pobūdis',['natureOfTransaction'],['GoodsShipment']);
 add('location','30. Prekių buvimo vieta',['LocationOfGoods'],['GoodsShipment','Consignment']);
 add('equipment','Transporto įranga ir konteineriai',['TransportEquipment'],['GoodsShipment','Consignment']);
 return resolveLayout(spec,tree,blocks);
}
export function replaceExportParent(tree,block,value){
 return replaceLayoutParent(tree,block,value);
}

export function isExportGeneralTarget(blocks,target){
 if(typeof target!=='string')return false;
 return blocks.filter(b=>b.window==='mdas').some(b=>b.tags.some(tag=>{
  const field=b.path+'/'+tag;return target===field||target.startsWith(field+'[');
 }));
}
