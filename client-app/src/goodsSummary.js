// Read only known item paths; never take a mass or code from another nested group.
const child=(node,tag)=>(node?.children||[]).find(n=>n.tag===tag);
const text=(node,tag)=>child(node,tag)?.text||'';
export function goodsSummary(node){
 const commodity=child(node,'Commodity');
 const measure=commodity?child(commodity,'GoodsMeasure'):node;
 const code=child(commodity||node,'CommodityCode');
 return {
  number:text(node,'declarationGoodsItemNumber')||text(node,'goodsItemNumber'),
  description:text(commodity||node,'descriptionOfGoods'),
  hs:text(code,'harmonisedSystemSubheadingCode'),
  cn:text(code,'combinedNomenclatureCode'),
  taric:text(code,'taricCode'),
  gross:text(measure,'grossMass'),net:text(measure,'netMass'),
 };
}
