import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';

export function groupRows(spec,tree,path){
 const base=path.replace(/\[\d+\]$/,''),cut=base.lastIndexOf('/');
 if(cut<0)return [{path:'Declaration',node:tree}];
 const parent=paperField(spec,tree,base.slice(0,cut)),tag=base.slice(cut+1);
 return (parent.node?.children||[]).filter(n=>n.tag===tag).map((node,i)=>({node,path:base+`[${i+1}]`}));
}
export function addGroup(spec,tree,path){
 const base=path.replace(/\[\d+\]$/,''),field=paperField(spec,tree,base),rows=groupRows(spec,tree,base);
 if(!field.available||field.ambiguous||field.schema.system||!field.schema.children.length||base==='Declaration'||rows.length>=field.schema.max)throw new Error('Šios grupės pridėti negalima.');
 const node=blankNode(field.schema);
 for(const key of ['sequenceNumber','goodsItemNumber']){
  const child=node.children.find(n=>n.tag===key);if(!child)continue;
  const used=new Set(rows.map(r=>r.node.children.find(n=>n.tag===key)?.text).filter(v=>/^\d+$/.test(v||'')).map(v=>BigInt(v).toString()));
  let n=1;while(used.has(String(n)))n++;child.text=String(n);
 }
 const nextPath=base+`[${rows.length+1}]`;
 return {tree:replacePaperNode(spec,tree,nextPath,node),path:nextPath};
}
export function removeGroup(spec,tree,path){
 if(!/\[\d+\]$/.test(path))throw new Error('Pasirinkite įrašą.');
 const field=paperField(spec,tree,path),rows=groupRows(spec,tree,path),cut=path.lastIndexOf('/'),parentPath=path.slice(0,cut),parent=paperField(spec,tree,parentPath);
 if(!field.node||field.schema.system||!field.schema.children.length||rows.length<=field.schema.min||parent.ambiguous)throw new Error('Privalomos arba nepasirinktos grupės pašalinti negalima.');
 return replacePaperNode(spec,tree,parentPath,{...parent.node,children:parent.node.children.filter(n=>n!==field.node)});
}
export function editorTarget(spec,tree,path){
 let candidate=path||'Declaration',f=paperField(spec,tree,candidate);
 if(!f.available)return 'Declaration';
 if(!f.schema.children.length)candidate=candidate.slice(0,candidate.lastIndexOf('/'));
 if(candidate!=='Declaration'&&!/\[\d+\]$/.test(candidate)&&paperField(spec,tree,candidate).node)candidate+='[1]';
 return candidate||'Declaration';
}
