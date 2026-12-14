// Approved EX moves and the separate same-item document category change. No API mutation.
const rows=(n,tag)=>(n?.children||[]).filter(c=>c.tag===tag);
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
export function treeAt(tree,path){
 const parts=path.split('/');if(parts.shift()!==tree?.tag)return null;
 let node=tree;
 for(const part of parts){const match=/^([A-Za-z0-9]+)\[(\d+)\]$/.exec(part);if(!match)return null;node=rows(node,match[1])[Number(match[2])-1];if(!node)return null;}
 return node;
}
function schemaAt(schema,path){
 const parts=path.split('/');if(parts.shift()!==schema?.tag)return null;
 let node=schema;for(const part of parts){node=node.children?.find(c=>c.tag===part.replace(/\[\d+\]$/,''));if(!node)return null;}return node;
}
function replaceAt(tree,path,value){
 if(path===tree.tag)return value;
 const parts=path.split('/').slice(1);
 function replace(node,depth){const match=/^([A-Za-z0-9]+)\[(\d+)\]$/.exec(parts[depth]);let ordinal=0;return {...node,children:node.children.map(c=>c.tag===match[1]&&++ordinal===Number(match[2])?(depth===parts.length-1?value:replace(c,depth+1)):c)};}
 return replace(tree,0);
}
export function transferTargets(tree,sourcePath,tag){
 const gsPath='Declaration/GoodsShipment[1]';
 const items=()=>rows(treeAt(tree,gsPath),'GoodsItem').map((n,i)=>({path:gsPath+`/GoodsItem[${i+1}]`,label:`Prekė ${i+1} · numeris ${rows(n,'goodsItemNumber')[0]?.text||'neužpildytas'}`}));
 if(tag==='AdditionalInformation'){
  if(sourcePath===gsPath&&treeAt(tree,gsPath))return items();
  if(/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(sourcePath)&&treeAt(tree,sourcePath))return [{path:gsPath,label:'Siunta'}];
 }
 if(['PreviousDocument','SupportingDocument'].includes(tag)&&/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(sourcePath)&&treeAt(tree,sourcePath))return [{path:gsPath,label:'Siunta'},...(tag==='SupportingDocument'?items().filter(item=>item.path!==sourcePath):[])];
 if(tag==='TransportDocument'&&sourcePath===gsPath+'/Consignment[1]')return items();
 return [];
}
function normalize(node,schema,path){
 if(node.tag!==schema.tag)throw Error('Nepalaikomas dokumentas: '+path);
 const children=node.children||[],allowed=schema.children||[];
 if(!allowed.length){if(children.length)throw Error('Nepalaikomi įdėti laukai: '+path);return node;}
 if(node.text)throw Error('Nepalaikoma grupės tekstinė reikšmė: '+path);
 for(const child of children)if(!allowed.some(s=>s.tag===child.tag))throw Error('Paskirties lygyje nepalaikomas laukas: '+path+'/'+child.tag);
 const ordered=[];
 for(const s of allowed){const items=rows(node,s.tag);if(items.length> s.max)throw Error('Viršyta lauko talpa: '+path+'/'+s.tag);if(items.length<s.min)throw Error('Paskirties lygyje trūksta lauko: '+path+'/'+s.tag);for(const child of items)ordered.push(normalize(child,s,path+'/'+s.tag));}
 return {...node,children:ordered};
}
function insert(parent,schema,tag,index,document){
 const children=[...parent.children],positions=children.flatMap((c,i)=>c.tag===tag?[i]:[]);let at;
 if(positions.length)at=index<positions.length?positions[index]:positions.at(-1)+1;
 else{const order=schema.children.findIndex(s=>s.tag===tag);at=children.findIndex(c=>schema.children.findIndex(s=>s.tag===c.tag)>order);if(at<0)at=children.length;}
 children.splice(at,0,document);return {...parent,children};
}
function siblingMarker(children,index){
 const node=children[index];return node?{node,ordinal:children.slice(0,index).filter(c=>c.tag===node.tag).length}:null;
}
function markerIndex(children,marker,allowTagFallback){
 if(!marker)return -1;
 const exact=children.flatMap((c,i)=>same(c,marker.node)?[i]:[]);
 if(exact.length===1)return exact[0];
 if(exact.length>1)return -1;
 if(!allowTagFallback)return -1;
 return children.flatMap((c,i)=>c.tag===marker.node.tag?[i]:[])[marker.ordinal]??-1;
}
function restoreOriginalSlot(children,undo){
 const originalSiblings=treeAt(undo.beforeTree,undo.sourcePath).children.filter(c=>c!==undo.original);
 const sameSlots=same(children.map(c=>c.tag),originalSiblings.map(c=>c.tag));
 const before=markerIndex(children,undo.beforeSibling,sameSlots),after=markerIndex(children,undo.afterSibling,sameSlots);
 if(before>=0&&after>=0&&before>=after)return null;
 if(before<0&&after<0&&(undo.beforeSibling||undo.afterSibling))return null;
 const at=before>=0?before+1:after>=0?after:Math.min(undo.sourcePosition,children.length);
 const restored=[...children];restored.splice(at,0,undo.original);return restored;
}
export function transferDocument(tree,schema,{sourcePath,tag,sourceIndex,destinationPath,destinationIndex},{readOnly=false}={}){
 try{
  if(readOnly)throw Error('Peržiūros režime perkelti negalima.');
  if(!transferTargets(tree,sourcePath,tag).some(t=>t.path===destinationPath))throw Error('Ši perkėlimo kryptis nepalaikoma.');
  const source=treeAt(tree,sourcePath),destination=treeAt(tree,destinationPath),ss=schemaAt(schema,sourcePath),ds=schemaAt(schema,destinationPath),targetSchema=ds?.children.find(s=>s.tag===tag),sourceSchema=ss?.children.find(s=>s.tag===tag);
  if(!source||!destination||!targetSchema||!sourceSchema)throw Error('Nerastas dokumento ar paskirties lygmuo.');
  const sourceRows=rows(source,tag),destinationRows=rows(destination,tag);
  if(!Number.isInteger(sourceIndex)||!sourceRows[sourceIndex]||!Number.isInteger(destinationIndex)||destinationIndex<0||destinationIndex>destinationRows.length)throw Error('Pasirinkite dokumentą ir vietą sąraše.');
  if(tag==='AdditionalInformation'&&sourceRows.length>sourceSchema.max)throw Error('Šaltinio informacijos sąrašo talpa viršyta.');
  if(sourceRows.length-1<sourceSchema.min)throw Error('Šaltinio lygyje turi likti privaloma dokumentų grupė.');
  if(destinationRows.length>=targetSchema.max)throw Error('Paskirties dokumentų sąrašo talpa viršyta.');
  const original=sourceRows[sourceIndex],document=normalize(original,targetSchema,tag),sourceChildren=source.children.filter(c=>c!==original);
  const afterSource=replaceAt(tree,sourcePath,{...source,children:sourceChildren});
  const next=replaceAt(afterSource,destinationPath,insert(treeAt(afterSource,destinationPath),ds,tag,destinationIndex,document));
  const sourcePosition=source.children.indexOf(original);
  const itemUndo=(tag==='SupportingDocument'&&destination.tag==='GoodsItem'||tag==='AdditionalInformation')?{kind:'item',sourcePosition,beforeSibling:siblingMarker(source.children,sourcePosition-1),afterSibling:siblingMarker(source.children,sourcePosition+1)}:{};
  return {ok:true,tree:next,undo:{...itemUndo,sourcePath,destinationPath,sourceIndex,destinationIndex,tag,original,beforeTree:tree,afterTree:next,sourceAfter:rows(treeAt(next,sourcePath),tag),destinationAfter:rows(treeAt(next,destinationPath),tag)}};
 }catch(e){return {ok:false,error:e.message,tree};}
}
export function changeDocumentCategory(tree,schema,{sourcePath,tag,sourceIndex,destinationIndex},{readOnly=false}={}){
 try{
  if(readOnly)throw Error('Peržiūros režime keisti dokumento kategorijos negalima.');
  if(tag!=='SupportingDocument'||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(sourcePath))throw Error('Ši kategorijos keitimo kryptis nepalaikoma.');
  const source=treeAt(tree,sourcePath),parentSchema=schemaAt(schema,sourcePath);
  const sourceSchema=parentSchema?.children?.find(s=>s.tag==='SupportingDocument');
  const targetSchema=parentSchema?.children?.find(s=>s.tag==='AdditionalReference');
  if(!source||!sourceSchema||!targetSchema)throw Error('Nerastas dokumento ar paskirties lygmuo.');
  const sourceRows=rows(source,'SupportingDocument'),destinationRows=rows(source,'AdditionalReference');
  if(!Number.isInteger(sourceIndex)||sourceIndex<0||!sourceRows[sourceIndex]||!Number.isInteger(destinationIndex)||destinationIndex<0||destinationIndex>destinationRows.length)throw Error('Pasirinkite dokumentą ir vietą sąraše.');
  if(sourceRows.length>sourceSchema.max||sourceRows.length-1<sourceSchema.min)throw Error('Šaltinio dokumentų grupės kardinalumas netinkamas.');
  if(destinationRows.length>=targetSchema.max)throw Error('Paskirties dokumentų sąrašo talpa viršyta.');
  const original=sourceRows[sourceIndex];
  normalize(original,sourceSchema,'SupportingDocument');
  const document=normalize({...original,tag:'AdditionalReference'},targetSchema,'AdditionalReference');
  const sourcePosition=source.children.indexOf(original);
  const without={...source,children:source.children.filter(c=>c!==original)};
  const next=replaceAt(tree,sourcePath,insert(without,parentSchema,'AdditionalReference',destinationIndex,document));
  return {ok:true,tree:next,undo:{kind:'category',sourcePath,destinationPath:sourcePath,sourceTag:'SupportingDocument',destinationTag:'AdditionalReference',sourceIndex,destinationIndex,sourcePosition,beforeSibling:siblingMarker(source.children,sourcePosition-1),afterSibling:siblingMarker(source.children,sourcePosition+1),original,beforeTree:tree,afterTree:next,sourceAfter:rows(treeAt(next,sourcePath),'SupportingDocument'),destinationAfter:rows(treeAt(next,sourcePath),'AdditionalReference')}};
 }catch(e){return {ok:false,error:e.message,tree};}
}
export function undoDocumentTransfer(tree,schema,undo){
 if(same(tree,undo.afterTree))return {ok:true,tree:undo.beforeTree};
 if(undo.kind==='category'){
  const parent=treeAt(tree,undo.sourcePath);
  if(!parent||!same(rows(parent,undo.sourceTag),undo.sourceAfter)||!same(rows(parent,undo.destinationTag),undo.destinationAfter))return {ok:false,error:'Po kategorijos keitimo pakeisti dokumentų sąrašai. Atšaukimas negali perrašyti šių pakeitimų.',tree};
  const moved=rows(parent,undo.destinationTag)[undo.destinationIndex];
  if(!moved)return {ok:false,error:'Nerastas perkeltas dokumentas.',tree};
  const children=restoreOriginalSlot(parent.children.filter(c=>c!==moved),undo);
  if(!children)return {ok:false,error:'Pasikeitė dokumento vietos aplinka. Atšaukimas negali saugiai atkurti tvarkos.',tree};
  return {ok:true,tree:replaceAt(tree,undo.sourcePath,{...parent,children})};
 }
 const source=treeAt(tree,undo.sourcePath),destination=treeAt(tree,undo.destinationPath);
 if(!source||!destination||!same(rows(source,undo.tag),undo.sourceAfter)||!same(rows(destination,undo.tag),undo.destinationAfter))return {ok:false,error:'Po perkėlimo pakeisti dokumentų sąrašai. Atšaukimas negali perrašyti šių pakeitimų.',tree};
 const moved=rows(destination,undo.tag)[undo.destinationIndex];
 if(undo.kind==='item'){
  // For GS ↔ GI the destination can be an ancestor of the source, or vice versa.
  // Remove from the current tree first so restoring the ancestor cannot re-add the moved row.
  const without=replaceAt(tree,undo.destinationPath,{...destination,children:destination.children.filter(c=>c!==moved)});
  const freshSource=treeAt(without,undo.sourcePath);
  if(!freshSource)return {ok:false,error:'Nerastas pradinis dokumento lygmuo.',tree};
  const children=restoreOriginalSlot(freshSource.children,undo);
  if(!children)return {ok:false,error:'Pasikeitė dokumento vietos aplinka. Atšaukimas negali saugiai atkurti tvarkos.',tree};
  return {ok:true,tree:replaceAt(without,undo.sourcePath,{...freshSource,children})};
 }
 const without=replaceAt(tree,undo.destinationPath,{...destination,children:destination.children.filter(c=>c!==moved)});
 const restored=replaceAt(without,undo.sourcePath,insert(treeAt(without,undo.sourcePath),schemaAt(schema,undo.sourcePath),undo.tag,undo.sourceIndex,undo.original));
 return {ok:true,tree:restored};
}
