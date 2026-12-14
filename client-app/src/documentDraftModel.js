import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';
import {documentKinds,documentParent} from './supplementLayout.js';

export function addDocumentDraft(spec,tree,level,kind,item=1,paths=null){
 if(!['goods','shipment','house'].includes(level))throw new Error('Nežinomas dokumento lygmuo.');
 if(!documentKinds.some(([tag])=>tag===kind))throw new Error('Nežinoma dokumento grupė.');
 const parentPath=documentParent(spec,tree,level,kind,item,paths);
 if(!parentPath)throw new Error('Ši dokumento grupė netaikoma pasirinktam lygiui.');
 const parent=paperField(spec,tree,parentPath),schema=parent.schema.children.find(s=>s.tag===kind);
 if(parent.ambiguous)throw new Error('Dviprasmiška dokumentų grupė.');
 const existing=parent.node?.children.filter(n=>n.tag===kind)||[];
 if(existing.length>=schema.max)throw new Error('Pasiektas leistinas dokumentų skaičius.');
 const node=blankNode(schema),sequence=node.children.find(n=>n.tag==='sequenceNumber');
 if(sequence){
  const used=new Set(existing.map(n=>n.children.find(c=>c.tag==='sequenceNumber')?.text).map(v=>/^\d+$/.test(v||'')?String(BigInt(v)):v));
  let next=1;while(used.has(String(next)))next++;
  sequence.text=String(next);
 }
 const path=parentPath+'/'+kind+`[${existing.length+1}]`;
 return {tree:replacePaperNode(spec,tree,path,node),path};
}

export function removeDocumentDraft(spec,tree,path){
 const cut=path.lastIndexOf('/'),parentPath=path.slice(0,cut),match=/^(SupportingDocument|TransportDocument|AdditionalReference)\[([1-9]\d*)\]$/.exec(path.slice(cut+1));
 if(!match)throw new Error('Nežinomas dokumento kelias.');
 const parent=paperField(spec,tree,parentPath),schema=parent.schema?.children.find(s=>s.tag===match[1]);
 if(!schema||parent.ambiguous||!parent.node)throw new Error('Dokumentų grupė nepasiekiama.');
 const rows=parent.node.children.map((n,i)=>({n,i})).filter(r=>r.n.tag===match[1]),index=Number(match[2])-1;
 if(!rows[index])throw new Error('Dokumento įrašas nerastas.');
 if(rows.length<=schema.min)throw new Error('Privalomos dokumentų grupės pašalinti negalima.');
 return replacePaperNode(spec,tree,parentPath,{...parent.node,children:parent.node.children.filter((_,i)=>i!==rows[index].i)});
}

export function documentEditFields(schema){
 const preferred=['type','referenceNumber','dateOfValidity','sequenceNumber'];
 return [...schema.children].sort((a,b)=>{
  const rank=s=>preferred.includes(s.tag)?preferred.indexOf(s.tag):preferred.length+schema.children.indexOf(s);
  return rank(a)-rank(b);
 });
}
