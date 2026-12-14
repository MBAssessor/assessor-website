import {paperField} from './paperBlankModel.js';

// Contract: the current EX main sheet is ordinary EK/Bis, DocumentKind=1,
// not a BDK correction or an accompanying-document print layout. No canonical
// IE515 field selects those other print layouts; a future layout picker must
// pass a different layout here and implement its own verified capacity.
//
// Installed muitine.core.dll, read as PE metadata only:
// - D03Group.<Initialize>b__10_1: main-page number is always 1; setter is no-op.
// - D032.get_Value: Bis.Count + 1; LogicValidate: 1 + ceil((goodsCount-1)/capacity).
// - BDHeader.get_GoodsCountInBisPage (bd-header-core.json): ordinary EK has
//   capacity 6 when native Security=1, otherwise 3. BDK/accompanying differ.
// - HxByExportFiller.AdditionalFillAfterConvertFromHx and
//   SpecificAdditionalFillAfterConvert (ex-party-conversion.json): native
//   Security=1 <-> Declaration.security='2'; the ordinary alternative is '0'.
// These are display values, not XML elements. Existing paper_data.values page
// numbers are historical metadata and are neither trusted nor modified here.
export function exPageCounts(spec,tree,{layout='ordinary-bis'}={}){
 const unsupported=reason=>({supported:false,provisional:false,pageNumber:null,pageCount:null,
  goodsCount:null,itemsPerSupplement:null,active:false,reason});
 if(spec?.id!=='ex-ie515-3.10'||spec.tree?.tag!=='Declaration')return unsupported('Lapų skaičius apskaičiuojamas tik EX / IE515 blankui.');
 if(layout!=='ordinary-bis')return unsupported('Šio blanko varianto papildomų lapų išdėstymas dar nepatvirtintas.');
 if(tree?.tag!=='Declaration'||!Array.isArray(tree.children))return unsupported('Nepavyko nustatyti deklaracijos prekių.');
 const shipment=paperField(spec,tree,'Declaration/GoodsShipment[1]');
 const security=paperField(spec,tree,'Declaration/security[1]');
 if(!shipment.available||shipment.ambiguous||!shipment.node||!Array.isArray(shipment.node.children)
    ||!security.available||security.ambiguous||security.node&&(typeof security.node.text!=='string'||!Array.isArray(security.node.children)||security.node.children.length)){
  return unsupported('Patikslinkite prekių arba saugumo požymio duomenų struktūrą.');
 }
 const goodsCount=shipment.node.children.filter(n=>n?.tag==='GoodsItem').length;
 const maximum=shipment.schema.children.find(s=>s.tag==='GoodsItem')?.max;
 if(!goodsCount||!Number.isSafeInteger(maximum)||goodsCount>maximum)return unsupported('Prekių skaičius neatitinka EX blanko struktūros.');
 const flag=security.value.trim();
 if(!['','0','2'].includes(flag))return unsupported('Neatpažintas saugumo požymis; lapų skaičius neapskaičiuotas.');
 const itemsPerSupplement=flag==='2'?6:3,pageCount=1+Math.ceil((goodsCount-1)/itemsPerSupplement);
 return {supported:true,provisional:flag==='',pageNumber:1,pageCount,goodsCount,itemsPerSupplement,
  active:pageCount>1,reason:flag===''?'Preliminarus lapų skaičius: saugumo požymis dar neužpildytas; papildomame lape skaičiuojamos 3 prekės.':
   `Pagrindinis lapas ir papildomi lapai po ${itemsPerSupplement} prekes.`};
}
