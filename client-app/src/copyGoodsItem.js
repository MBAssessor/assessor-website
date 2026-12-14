// Copy only one goods item; never copy or change the declaration/LRN.
export function copyGoodsItem(node,siblings,schema){
 const copy=JSON.parse(JSON.stringify(node));
 const numbers=siblings.map(n=>(n.children||[]).find(c=>c.tag==='goodsItemNumber')?.text||'')
  .filter(v=>/^\d+$/.test(v)).map(Number).filter(n=>Number.isSafeInteger(n)&&n>0);
 const next=Math.max(siblings.length,...numbers)+1;
 const field=schema.children.find(c=>c.tag==='goodsItemNumber');
 if(!field||!Number.isSafeInteger(next))throw new Error('Nepavyko suteikti naujo prekės numerio.');
 const number=(copy.children||[]).find(c=>c.tag==='goodsItemNumber');
 if(number)number.text=String(next);
 else{
  const order=schema.children.findIndex(c=>c.tag==='goodsItemNumber');
  let at=copy.children.findIndex(c=>schema.children.findIndex(s=>s.tag===c.tag)>order);
  if(at<0)at=copy.children.length;
  copy.children.splice(at,0,{tag:'goodsItemNumber',text:String(next),children:[]});
 }
 return copy;
}
