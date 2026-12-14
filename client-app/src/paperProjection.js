import {paperField,paperPaths} from './paperBlankModel.js';
const goodsTags=new Set(['GoodsItem','ConsignmentItem','HouseConsignmentItem','TransportDocumentData']);
export function projectionGoods(spec,tree){
 const result=[];
 function walk(schema,node,path,house=''){
  if(goodsTags.has(schema.tag)){result.push({path,node,house,label:(house?'Siunta '+house+' · ':'')+'Prekė '+(node.children.find(n=>n.tag==='goodsItemNumber')?.text||result.length+1)});return}
  const counts={};for(const n of node?.children||[]){const s=schema.children.find(s=>s.tag===n.tag);if(!s)continue;const index=counts[n.tag]=(counts[n.tag]||0)+1;walk(s,n,path+'/'+n.tag+`[${index}]`,n.tag==='HouseConsignment'?String(index):house)}
 }
 walk(spec.tree,tree,'Declaration');return result;
}
export function goodsForPath(spec,tree,path,fallbackPath){
 const rows=projectionGoods(spec,tree);
 return rows.find(r=>path===r.path||path.startsWith(r.path+'/'))?.node||rows.find(r=>r.path===fallbackPath)?.node||null;
}
export function paperProjection(spec,tree,item=1){
 const rows=projectionGoods(spec,tree),standard=['ex-ie515-3.10','im-ie415-3.10'].includes(spec.id);
 if(standard)return {rows,standard,p:paperPaths(spec,item),resolve:path=>path};
 const R='Declaration',has=path=>paperField(spec,tree,path).available;
 const pick=(...paths)=>paths.find(has)||paths[0];
 const selectedPath=rows[item-1]?.path,shipmentMatch=selectedPath?.match(/^(Declaration\/GoodsShipments?\[\d+\])/);
 const S=shipmentMatch?.[1]||pick(R+'/GoodsShipment[1]',R+'/GoodsShipments[1]',R+'/Consignment[1]'),C=pick(S+'/Consignment[1]',R+'/Consignment[1]',S);
 const G=rows[item-1]?.path||pick(S+'/GoodsItem[1]',C+'/ConsignmentItem[1]',C+'/HouseConsignment[1]/ConsignmentItem[1]',C+'/HouseConsignment[1]/HouseConsignmentItem[1]');
 const house=G.includes('/HouseConsignment[')?G.slice(0,G.lastIndexOf('/')):C;
 const p={root:R,shipment:S,consignment:C,goods:G,house:house!==C?house:null,
  exporter:pick(R+'/Exporter[1]',S+'/Exporter[1]',house+'/Consignor[1]',C+'/Consignor[1]'),
  recipient:pick(R+'/Importer[1]',house+'/Consignee[1]',C+'/Consignee[1]'),
  declarant:R+'/Declarant[1]',representative:R+'/Representative[1]',
  office:pick(R+'/CustomsOfficeOfImport[1]',R+'/CustomsOfficeOfDeparture[1]',R+'/SupervisingCustomsOffice[1]',R+'/CustomsOfficeOfExit[1]',R+'/CustomsOfficeOfExitActual[1]'),
  departure:pick(C+'/DepartureTransportMeans[1]',C+'/ArrivalTransportMeans[1]',house+'/DepartureTransportMeans[1]'),
  invoice:has(S+'/invoiceCurrency[1]')?S:R,country:pick(S+'/countryOfExport[1]',S+'/countryOfDispatch[1]',C+'/countryOfDispatch[1]')};
 const replacements=new Map();
 function alias(from,...to){if(!has(from)){const found=to.find(has);if(found)replacements.set(from,found)}}
 for(const tag of ['declarationType','additionalDeclarationType','security','specificCircumstanceIndicator'])alias(R+'/'+tag+'[1]',R+'/TransitOperation[1]/'+tag+'[1]');
 alias(R+'/lrn[1]',R+'/TransitOperation[1]/LRN[1]');
 alias(C+'/modeOfTransportAtBorder[1]',C+'/modeOfTransportAtTheBorder[1]');
 alias(S+'/countryOfDestination[1]',C+'/countryOfDestination[1]');
 alias(R+'/CustomsOfficeAtBorder[1]',R+'/CustomsOfficeOfDeparture[1]',R+'/SupervisingCustomsOffice[1]');
 alias(R+'/DeferredPayments[1]/deferredPayment[1]',R+'/deferredPayment[1]');
 alias(S+'/Warehouse',C+'/Warehouse');
 alias(C+'/LocationOfGoods',S+'/LocationOfGoods');
 alias(C+'/LocationOfGoods[1]',S+'/LocationOfGoods[1]');
 alias(G+'/CommodityCode',G+'/Commodity[1]/CommodityCode');
 alias(G+'/CommodityCode[1]',G+'/Commodity[1]/CommodityCode[1]');
 alias(G+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]',G+'/Commodity[1]/CommodityCode[1]/harmonizedSystemSubHeadingCode[1]');
 alias(G+'/descriptionOfGoods[1]',G+'/Commodity[1]/descriptionOfGoods[1]');
 for(const tag of ['grossMass','netMass','supplementaryUnits'])alias(G+'/'+tag+'[1]',G+'/Commodity[1]/GoodsMeasure[1]/'+tag+'[1]');
 if(G.includes('/ManifestItem[')){
  alias(G+'/goodsItemNumber[1]',G.slice(0,G.lastIndexOf('/'))+'/manifestItemNumber[1]');
  alias(G+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]',G+'/harmonisedSystemSubheadingCode[1]');
  for(const tag of ['typeOfPackages','numberOfPackages','shippingMarks'])alias(G+'/Packaging[1]/'+tag+'[1]',G+'/'+tag+'[1]');
 }
 for(const party of [p.exporter,p.recipient,p.declarant,p.representative])alias(party+'/Address[1]/streetAndNumber[1]',party+'/Address[1]/street[1]');
 const prefixes=[...replacements].sort((a,b)=>b[0].length-a[0].length);
 function resolve(path){const exact=replacements.get(path);if(exact)return exact;for(const [from,to] of prefixes)if(path.startsWith(from+'/'))return to+path.slice(from.length);return path}
 return {rows,standard,p,resolve};
}
