import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';
import {EX_PROFILE} from './exPaperData.js';

export const nativeListDefinitions={
 departure:{title:'Transporto priemonių (L18) sąrašas',width:357,flag:'departure_list',scope:'Declaration',tag:'DepartureTransportMeans',columns:[['identificationNumber','Transporto priemonių numeriai',310]]},
 previous:{title:'Pirminių dokumentų (L40) sąrašas',width:861,flag:'previous_documents_list',tag:'PreviousDocument',columns:[['type','Pavad.',97],['referenceNumber','Numeris',250],['goodsItemIdentifier','Prekių numeriai',125],['quantity','Kiekis',125],['measurementUnitAndQualifier','Mato vnt.',63],['numberOfPackages','Pakuočių sk.',87],['typeOfPackages','Pakuotė',63]]},
};
export function nativeListState(spec,tree,path,kind){
 const definition=nativeListDefinitions[kind],parentPath=path.slice(0,path.lastIndexOf('/')),parent=paperField(spec,tree,parentPath),field=paperField(spec,tree,path);
 if(spec.id!==EX_PROFILE||!definition||field.schema?.tag!==definition.tag||!parent.node||parent.ambiguous)throw new Error('Nepasiekiamas EX blanko sąrašas.');
 const scope=definition.scope||parentPath,rows=parent.node.children.filter(n=>n.tag===definition.tag);
 return {definition,parentPath,scope,schema:field.schema,rows:structuredClone(rows),list:rows.length>1||Boolean(paperField(spec,tree,scope).node?.paper_data?.[definition.flag])};
}
export function nativeCell(row,tag){return row.children.find(n=>n.tag===tag)?.text||''}
export function setNativeCell(row,schema,tag,text){
 const field=schema.children.find(s=>s.tag===tag);
 if(!field||field.children.length||field.system||typeof text!=='string')throw new Error('Netinkamas sąrašo laukas.');
 if(row.children.some(n=>n.tag===tag))return {...row,children:row.children.map(n=>n.tag===tag?{...n,text}:n)};
 const order=schema.children.indexOf(field),children=[...row.children],at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,{tag,text,children:[]});return {...row,children};
}
export function newNativeRow(schema,rows){
 const used=new Set(rows.map(r=>nativeCell(r,'sequenceNumber')));let n=1;while(used.has(String(n)))n++;
 return setNativeCell(blankNode(schema),schema,'sequenceNumber',String(n));
}
export function applyNativeList(spec,tree,path,kind,rows,list=true){
 const state=nativeListState(spec,tree,path,kind),{schema,definition,parentPath,scope}=state;
 if(!Array.isArray(rows)||rows.length>schema.max||(!list&&rows.length>1))throw new Error('Netinkamas sąrašo eilučių skaičius.');
 const sequences=new Set();
 for(const row of rows){
  if(row.tag!==schema.tag)throw new Error('Netinkama sąrašo eilutė.');
  const seq=nativeCell(row,'sequenceNumber');
  if(!/^[1-9]\d{0,4}$/.test(seq)||sequences.has(seq))throw new Error('Sąraše turi būti unikalūs eilučių numeriai.');
  sequences.add(seq);
  for(const [tag,label] of definition.columns){
   const field=schema.children.find(s=>s.tag===tag),v=nativeCell(row,tag),max=field.facets?.maxLength||field.facets?.length;
   if(field.min&&!v.trim())throw new Error('Užpildykite: '+label+'.');
   if(max&&v.length>Number(max))throw new Error(label+': per ilga reikšmė.');
  }
 }
 const parent=paperField(spec,tree,parentPath),children=parent.node.children.filter(n=>n.tag!==schema.tag);
 const order=parent.schema.children.indexOf(schema),at=children.findIndex(n=>parent.schema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,...structuredClone(rows));
 let next=replacePaperNode(spec,tree,parentPath,{...parent.node,children});
 const scopeNode=paperField(spec,next,scope).node;
 return replacePaperNode(spec,next,scope,{...scopeNode,paper_data:{...(scopeNode.paper_data||{version:1,profile:EX_PROFILE}),[definition.flag]:list}});
}
export function commonTransportNationality(rows){const values=new Set(rows.map(r=>nativeCell(r,'nationality')));return values.size===1?[...values][0]:''}
export function setTransportNationality(spec,tree,path,value){
 const {rows,schema,list}=nativeListState(spec,tree,path,'departure');
 return applyNativeList(spec,tree,path,'departure',rows.map(row=>setNativeCell(row,schema,'nationality',value)),list);
}
