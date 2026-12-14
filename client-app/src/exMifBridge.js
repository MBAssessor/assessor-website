import {exGoods,mifValue,setMifInvoice} from './exEditorMetadata.js';
import {paperField,replacePaperNode} from './paperBlankModel.js';
import {withPaperValue,paperValue,setLocalValue} from './exPaperData.js';
export function mifInputTree(spec,tree,metadata,onlyPath=null){
 if(!metadata?.goods_identity_v1)return tree;
 let next=tree;
 for(const {path} of exGoods(tree)){
  if(onlyPath&&path!==onlyPath)continue;
  const source=mifValue(metadata,path);
  if(source.status==='unavailable'||source.text===null)throw Error('Prekės faktūrinės vertės šaltinis nežinomas. 0 automatiškai netaikomas.');
  next=replacePaperNode(spec,next,path,withPaperValue(paperField(spec,next,path).node,'invoice_amount',source.text));
 }
 return next;
}
export function editInvoiceInput(spec,tree,metadata,path,value){
 const result=setMifInvoice(metadata,path,value);return {tree:setLocalValue(spec,tree,path,'invoice_amount',value),metadata:result.metadata};
}
export function mifOutputMetadata(tree,metadata,beforeTree=null){
 if(!metadata?.goods_identity_v1)return metadata;
 const oldNodes=new Map(beforeTree?exGoods(beforeTree).map(g=>[g.path,g.node]):[]);
 let next=metadata;
 for(const {node,path} of exGoods(tree)){
  if(oldNodes.get(path)===node)continue;
  const amount=node.paper_data?.values?.invoice_amount;
  if(typeof amount!=='string'||mifValue(metadata,path).status==='unavailable'&&!node.paper_data?.mif)continue;
  next=setMifInvoice(next,path,amount).metadata;
 }
 return next;
}
