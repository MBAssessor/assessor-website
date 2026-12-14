import {resolveLayout,replaceLayoutParent} from './declarationLayout.js';

export function importHeaderLayout(spec,tree){
 if(spec.id!=='im-ie415-3.10')return [];
 const shipment=['GoodsShipment'],consignment=[...shipment,'Consignment'];
 return resolveLayout(spec,tree,[
  {area:'exporter',title:'2. Eksportuotojas / siuntėjas',tags:['Exporter'],parent:shipment},
  {area:'identity',title:'1. Deklaracija',tags:['declarationType','additionalDeclarationType']},
  {area:'offices',title:'Muitinės įstaigos',tags:['CustomsOfficeOfImport','CustomsOfficeOfPresentation']},
  {area:'importer',title:'8. Importuotojas',tags:['Importer']},
  {area:'declarant',title:'14. Deklarantas',tags:['Declarant']},
  {area:'representative',title:'Atstovas',tags:['Representative']},
  {area:'carrier',title:'Siuntos UCR',tags:['referenceNumberUCR'],parent:consignment,window:'mdas'},
  {area:'mdas-general',title:'Muitinės priežiūra',tags:['SupervisingCustomsOffice'],window:'mdas'},
  {area:'mdas-shipment',title:'Siuntos priėmimo data',tags:['dateOfAcceptance'],parent:shipment,window:'mdas'},
  {area:'countries',title:'15 / 17. Išsiuntimo ir paskirties šalys',tags:['countryOfDispatch','countryOfDestination','ccQualifierOfDestination','regionOfDestination'],parent:shipment},
  {area:'departure',title:'18 / 19. Atvykstantis transportas',tags:['ArrivalTransportMeans','containerIndicator'],parent:consignment},
  {area:'delivery',title:'20. Pristatymo sąlygos',tags:['DeliveryTerms'],parent:shipment},
  {area:'border',title:'21. Aktyvus transportas pasienyje',tags:['ActiveBorderTransportMeans'],parent:consignment},
  {area:'invoice',title:'22 / 23. Sąskaitos vertė ir valiuta',tags:['invoiceCurrency','totalAmountInvoiced','exchangeRate'],parent:shipment},
  {area:'modes',title:'25 / 26. Transporto rūšys',tags:['modeOfTransportAtBorder','inlandModeOfTransport'],parent:consignment},
  {area:'transaction',title:'24. Sandorio pobūdis',tags:['natureOfTransaction'],parent:shipment},
  {area:'location',title:'30. Prekių buvimo vieta',tags:['LocationOfGoods'],parent:consignment},
  {area:'equipment',title:'Transporto įranga ir konteineriai',tags:['TransportEquipment'],parent:consignment},
 ]);
}
export function replaceHeaderParent(tree,block,value){return replaceLayoutParent(tree,block,value)}
