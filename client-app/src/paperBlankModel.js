// The paper is a projection. Paths always address the original declaration tree.
export function blankNode(schema){
 return {tag:schema.tag,text:'',children:schema.children.flatMap(s=>s.system?[]:Array.from({length:s.children.length?s.min:1},()=>blankNode(s)))};
}
function parts(path){
 if(path==='Declaration')return [];
 if(!path.startsWith('Declaration/'))throw new Error('Invalid declaration path');
 return path.slice(12).split('/').map(p=>{
  const m=/^([A-Za-z][A-Za-z0-9]*)(?:\[([1-9]\d*)\])?$/.exec(p);
  if(!m)throw new Error('Invalid declaration path');
  return {tag:m[1],index:Number(m[2]||1)-1};
 });
}
export function paperField(spec,tree,path){
 let schema=spec.tree,node=tree,ambiguous=false;
 for(const p of parts(path)){
  schema=schema.children.find(s=>s.tag===p.tag);
  if(!schema)return {available:false,value:'',node:null};
  const rows=node?.children?.filter(n=>n.tag===p.tag)||[];
  if(schema.max===1&&rows.length>1)ambiguous=true;
  node=rows[p.index]||null;
 }
 return {available:true,schema,node,value:node?.text||'',ambiguous};
}
export function replacePaperNode(spec,tree,path,value){
 const steps=parts(path);
 function update(schema,node,depth){
  if(depth===steps.length){
   if(schema.system)throw new Error('System field is read only');
   if(value.tag!==schema.tag)throw new Error('Mismatched node');
   return value;
  }
  const step=steps[depth],next=schema.children.find(s=>s.tag===step.tag);
  if(!next)throw new Error('Field is not in this schema');
  const rows=node.children.map((n,i)=>({n,i})).filter(r=>r.n.tag===step.tag);
  if((next.max===1&&rows.length>1)||step.index>=next.max||step.index>rows.length)throw new Error('Ambiguous or noncontiguous field path');
  const selected=rows[step.index],children=[...node.children];
  let changed=update(next,selected?.n||blankNode(next),depth+1);
  // Direct entry into an optional repeated group needs the same stable number
  // as adding that group through its list. Never renumber an existing value.
  const sequence=changed.children.find(n=>n.tag==='sequenceNumber');
  if(next.children.length&&sequence&&!sequence.text){
   const used=new Set(rows.filter(r=>r!==selected).map(r=>r.n.children.find(n=>n.tag==='sequenceNumber')?.text).filter(v=>/^\d+$/.test(v||'')).map(v=>BigInt(v).toString()));
   let number=1;while(used.has(String(number)))number++;
   changed={...changed,children:changed.children.map(n=>n===sequence?{...n,text:String(number)}:n)};
  }
  if(selected)children[selected.i]=changed;
  else{
   const order=schema.children.indexOf(next);
   const at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
   children.splice(at<0?children.length:at,0,changed);
  }
  return {...node,children};
 }
 return update(spec.tree,tree,0);
}
export function setPaperValue(spec,tree,path,text){
 const field=paperField(spec,tree,path);
 if(!field.available||field.ambiguous||field.schema.children.length)throw new Error('Not an editable scalar');
 if(!field.node&&text==='')return tree;
 return replacePaperNode(spec,tree,path,{tag:field.schema.tag,text,children:[]});
}
export function paperPaths(spec,item=1){
 const root='Declaration',shipment=root+'/GoodsShipment[1]',consignment=shipment+'/Consignment[1]',goods=shipment+`/GoodsItem[${item}]`;
 const ex=spec.id==='ex-ie515-3.10';
 return {root,shipment,consignment,goods,
  exporter:ex?root+'/Exporter[1]':shipment+'/Exporter[1]',
  recipient:ex?consignment+'/Consignee[1]':root+'/Importer[1]',
  declarant:root+'/Declarant[1]',representative:root+'/Representative[1]',
  invoice:ex?root:shipment,
  office:root+(ex?'/CustomsOfficeOfExport[1]':'/CustomsOfficeOfImport[1]'),
  departure:consignment+(ex?'/DepartureTransportMeans[1]':'/ArrivalTransportMeans[1]'),
  country:shipment+(ex?'/countryOfExport[1]':'/countryOfDispatch[1]')};
}
