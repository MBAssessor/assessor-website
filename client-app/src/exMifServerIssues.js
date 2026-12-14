import {paperField} from './paperBlankModel.js';

// Read only the existing backend's EX MIF diagnostics. Do not recreate its
// allocation, quote, rounding or customs-rule algorithms in the UI.
export function exMifServerIssues(spec,tree,report){
 if(spec?.id!=='ex-ie515-3.10'||tree?.tag!=='Declaration'||!Array.isArray(report?.issues))return [];
 const result=[],seen=new Set();
 for(const issue of report.issues){
  if(issue?.source!=='ex-paper-mif'||typeof issue.message!=='string'||!issue.message.trim()||typeof issue.path!=='string')continue;
  const match=/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[([1-9]\d{0,2})\]\/statisticalValue\[1\]$/.exec(issue.path);
  if(!match)continue;
  let field;try{field=paperField(spec,tree,issue.path.replace('/statisticalValue[1]',''))}catch{continue}
  if(!field.available||field.ambiguous||field.node?.tag!=='GoodsItem'||!Array.isArray(field.node.children))continue;
  const key=issue.path+'\n'+issue.message;if(seen.has(key))continue;seen.add(key);
  const numbers=field.node.children.filter(n=>n.tag==='goodsItemNumber');
  const number=numbers.length===1&&typeof numbers[0].text==='string'&&numbers[0].text?numbers[0].text:match[1];
  result.push({path:issue.path,number,message:issue.message});
  if(result.length===100)break;
 }
 return result;
}

export function currentAutoExConditions(spec,tree,readOnly,result){
 if(readOnly||spec?.id!=='ex-ie515-3.10'||!tree||result?.spec!==spec||result?.tree!==tree)return {conditions:[],mifIssues:[],error:''};
 return {conditions:Array.isArray(result.report?.field_conditions)?result.report.field_conditions:[],
  mifIssues:exMifServerIssues(spec,tree,result.report),error:result.error||''};
}
