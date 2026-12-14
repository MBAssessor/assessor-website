// Only the approved optional EX supporting-document date has absence semantics.
export function editOptionalSupportingDate(spec,schema,node,path,value){
 const field=schema.children.find(s=>s.tag==='dateOfValidity');
 if(spec.id!=='ex-ie515-3.10'||spec.mode!=='new_declaration'||schema.tag!=='SupportingDocument'||
    field?.min!==0||field.facets?.base!=='date'||
    !/^Declaration\/GoodsShipment\[\d+\]\/(?:GoodsItem\[\d+\]\/)?SupportingDocument\[\d+\]$/.test(path))return null;
 const children=[...node.children],index=children.findIndex(n=>n.tag===field.tag);
 if(value===''){
  if(index<0)return node;
  children.splice(index,1);
 }else if(index>=0)children[index]={...children[index],text:value};
 else{
  const order=schema.children.findIndex(s=>s.tag===field.tag);
  let at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
  if(at<0)at=children.length;
  children.splice(at,0,{tag:field.tag,text:value,children:[]});
 }
 return {...node,children};
}
