export const documentWindowTags=['SupportingDocument','AdditionalInformation','AdditionalReference','PreviousDocument','TransportDocument'];
const tags=['type','code','referenceNumber','text','dateOfValidity','quantity','amount','currency'];
export function documentColumns(schema){return tags.flatMap(tag=>{const field=schema?.children?.find(c=>c.tag===tag&&!c.children?.length);return field?[{tag,label:field.label||tag}]:[]})}
export function documentCellEditable(schema,node,tag,{readOnly=false}={}){
 if(readOnly||!documentWindowTags.includes(schema?.tag)||node?.tag!==schema.tag||!Array.isArray(node.children))return false;
 const fields=schema.children?.filter(c=>c.tag===tag)||[];
 if(fields.length!==1||fields[0].system||fields[0].children?.length||fields[0].max!==1)return false;
 const leaves=node.children.filter(c=>c.tag===tag);
 return leaves.length===0||(leaves.length===1&&typeof leaves[0].text==='string'&&Array.isArray(leaves[0].children)&&leaves[0].children.length===0);
}
export function documentSummary(rows,columns,query='',editingIndex=null){
 const search=query.trim().toLocaleLowerCase('lt');
 return rows.map(({n},index)=>({index,values:columns.map(c=>String(n.children?.find(f=>f.tag===c.tag)?.text??''))}))
 .filter(row=>!search||row.index===editingIndex||row.values.some(value=>value.toLocaleLowerCase('lt').includes(search)));
}
