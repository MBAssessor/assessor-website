// Decimal arithmetic for a local review only; this is not customs validation.
const scale=10n**12n;
function decimal(raw){
  const s=String(raw??'').trim();
  if(!/^[0-9]{1,24}(?:\.[0-9]{1,12})?$/.test(s))return null;
  const [a,b='']=s.split('.');return BigInt(a)*scale+BigInt(b.padEnd(12,'0'));
}
function format(n){const a=n/scale,b=(n%scale).toString().padStart(12,'0').replace(/0+$/,'');return a.toString()+(b?'.'+b:'');}
function children(n,tag,path){return (n.children||[]).flatMap((c,i)=>c.tag===tag?[{node:c,path:[...path,i]}]:[]);}
function select(n,path,routes){
  return routes.flatMap(route=>route.reduce((found,tag)=>found.flatMap(x=>children(x.node,tag,x.path)),[{node:n,path}]));
}
function collect(n,path=[],out=[]){
  if(n.tag==='GoodsShipment')out.push({node:n,path});
  (n.children||[]).forEach((c,i)=>collect(c,[...path,i],out));return out;
}
export function calculateTemplateTotals(tree,values={},operations=[]){
  const read=x=>values[x.path.join('.')]??x.node.text??'';
  function total(rows,routes){
    let sum=0n;const issues=[];
    for(const row of rows){
      const found=select(row.node,row.path,routes);
      if(found.length!==1){issues.push(`Prekė ${row.number}: ${found.length?'kelios reikšmės':'reikšmė nenurodyta'}`);continue;}
      const value=decimal(read(found[0]));
      if(value===null){issues.push(`Prekė ${row.number}: netinkamas skaičius (naudokite tašką, be tarpų ar vienetų)`);continue;}
      sum+=value;
    }
    return {value:rows.length&&!issues.length?format(sum):null,issues,complete:rows.length>0&&!issues.length};
  }
  function compare(sum,targets){
    const target=targets.length===1?targets[0]:null;
    const raw=target?read(target):null,n=target?decimal(raw):null;
    return {...sum,declared:raw,targetPath:target?.path||null,
      state:!sum.complete?'incomplete':!target?(targets.length?'ambiguous':'no_total'):n===null?'invalid_total':format(n)===sum.value?'match':'different'};
  }
  const all=[];let number=0;
  const shipments=collect(tree).map((s,index)=>{
    const rows=children(s.node,'GoodsItem',s.path).flatMap(item=>{
      const key=item.path.join('.'),ops=operations.filter(o=>o.path.join('.')===key);
      if(ops.some(o=>o.action==='remove'))return [];
      return Array.from({length:1+ops.filter(o=>o.action==='copy').length},()=>({...item,number:++number}));
    });all.push(...rows);
    const gross=total(rows,[['grossMass'],['GoodsMeasure','grossMass'],['Commodity','GoodsMeasure','grossMass']]);
    const net=total(rows,[['netMass'],['GoodsMeasure','netMass'],['Commodity','GoodsMeasure','netMass']]);
    return {number:index+1,count:rows.length,
      gross:compare(gross,select(s.node,s.path,[['Consignment','grossMass'],['grossMass']])),net,
      statistical:total(rows,[['statisticalValue']])};
  });
  const currencyTargets=select(tree,[],[['invoiceCurrency']]);
  const currency=currencyTargets.length===1?read(currencyTargets[0]):null;
  let invoice=total(all,[['itemAmountInvoiced'],['Commodity','InvoiceLine','itemAmountInvoiced'],['InvoiceLine','itemAmountInvoiced']]);
  // Currency overrides at shipment/item scope need explicit mapping before aggregation.
  const overrides=shipments.length&&collect(tree).some(s=>select(s.node,s.path,[['invoiceCurrency']]).length)||all.some(row=>select(row.node,row.path,[['invoiceCurrency'],['InvoiceLine','invoiceCurrency'],['Commodity','InvoiceLine','invoiceCurrency']]).length);
  if(!currency||overrides)invoice={value:null,complete:false,issues:[...invoice.issues,'Nenustatyta viena bendra sąskaitos valiuta.']};
  return {shipments,count:all.length,currency,invoice:compare(invoice,select(tree,[],[['totalAmountInvoiced']]))};
}
