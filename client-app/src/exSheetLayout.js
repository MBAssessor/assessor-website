// Display-only contract for ordinary EX / EK Bis. Never mutates a declaration.
// Native evidence: BdBisGoodUiModelDescriptor.InitializeComponents;
// BisPageUiModelController.InitializeControls; BisPageUiModelDescriptor
// AddGoodContainer/GetControl; BdBisDocumentUiModelUserControl.CreateGoodContainer.
// A page and a goods item are different identities. `item` is the current
// 1-based array position used by paperProjection, not the editable D321 text.
// Native D321 numbering is normally sequential. This helper preserves any
// irregular stored goodsItemNumber; it neither trusts it as an array index nor
// silently renumbers it. Standard printed-page parity assumes sequential D321.
export const EX_MAIN_GEOMETRY=Object.freeze({width:775,height:1173,goodsTop:428,goodsHeight:432});
export const EX_BIS_GEOMETRY=Object.freeze({
 width:785,contentWidth:775,contentHeight:239,contentLeft:4,contentTop:4,
 outerHeight:249,gap:2,stride:251,taxTop:238,taxHeight:193,
 // Bis15/16 begin at y238 (not main y667 minus y428 == 239).
 taxContentHeight:431,taxOuterHeight:441,taxStride:443,
});

/**
 * `pageCounts` must be the validated result of exPageCounts(spec,tree).
 * `mode='page'` is the observed native default (bisOneItem=false).
 * `taxesEditable=true` is an explicit caller-confirmed native D47.D47S
 * editability flag. EX HasTaxesPart is false: an additional tax section exists
 * only in one-item mode AND when that flag is true. It does not enable tariffs.
 * House-consignment/accompanying/BDK variants are outside ordinary-bis.
 */
export function exSheetLayout({item,pageCounts,mode='page',taxesEditable=false}={}){
 const unavailable=reason=>({supported:false,reason,kind:null,mode,pageNumber:null,
  pageCount:null,indices:[],slots:[],width:0,height:0,gap:EX_BIS_GEOMETRY.gap,
  showSharedHeader:false,showSharedFooter:false,showTaxes:false});
 if(!['page','one-item'].includes(mode))return unavailable('Neatpažintas papildomų lapų rodymo būdas.');
 if(typeof taxesEditable!=='boolean')return unavailable('Mokesčių dalies redagavimo būsena nepatvirtinta.');
 if(!pageCounts?.supported)return unavailable(pageCounts?.reason||'Nepavyko nustatyti papildomų lapų.');
 const {goodsCount,itemsPerSupplement:capacity,pageCount}=pageCounts;
 if(!Number.isSafeInteger(goodsCount)||goodsCount<1||![3,6].includes(capacity)
    ||!Number.isSafeInteger(pageCount)||pageCount!==1+Math.ceil((goodsCount-1)/capacity)){
  return unavailable('Prekių ir papildomų lapų skaičius nesutampa.');
 }
 if(!Number.isSafeInteger(item)||item<1||item>goodsCount)return unavailable('Pasirinkta prekė neegzistuoja.');
 const main=item===1,pageNumber=main?1:Math.floor((item-2)/capacity)+2;
 const first=main?1:2+(pageNumber-2)*capacity,last=main?1:Math.min(first+capacity-1,goodsCount);
 const indices=main||mode==='one-item'?[item]:Array.from({length:last-first+1},(_,i)=>first+i);
 const showTaxes=main||(mode==='one-item'&&taxesEditable),g=EX_BIS_GEOMETRY;
 const bodyHeight=showTaxes?g.taxContentHeight:g.contentHeight;
 const outerHeight=showTaxes?g.taxOuterHeight:g.outerHeight,stride=outerHeight+g.gap;
 const slots=indices.map((index,position)=>({
  item:index,goodsPath:`Declaration/GoodsShipment[1]/GoodsItem[${index}]`,
  selected:index===item,pageSlot:main?0:(index-2)%capacity+1,
  top:main?0:position*stride,left:0,
  contentLeft:main?0:g.contentLeft,contentTop:main?EX_MAIN_GEOMETRY.goodsTop:g.contentTop,
  width:main?EX_MAIN_GEOMETRY.width:g.width,
  height:main?EX_MAIN_GEOMETRY.height:outerHeight,
  contentWidth:g.contentWidth,bodyHeight:main?EX_MAIN_GEOMETRY.goodsHeight:bodyHeight,showTaxes,
 }));
 return {supported:true,reason:pageCounts.reason||'',provisional:!!pageCounts.provisional,
  kind:main?'main':'supplement',mode,pageNumber,pageCount,goodsCount,itemsPerSupplement:capacity,
  indices,slots,width:main?EX_MAIN_GEOMETRY.width:g.width,
  // Native creates the full 3/6 controllers before hiding EmptyBDGood rows.
  // GetControl uses that allocated currentLocation including the final gap;
  // omit empty editors, but retain their reserved height on the last page.
  height:main?EX_MAIN_GEOMETRY.height:(mode==='page'?capacity:1)*stride,gap:g.gap,
  showSharedHeader:main,showSharedFooter:main,showTaxes,
 };
}
