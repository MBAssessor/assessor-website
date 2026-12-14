import {blankNode,paperField,replacePaperNode,setPaperValue} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';

const CONSIGNMENT='Declaration/GoodsShipment[1]/Consignment[1]';
const EQUIPMENT=CONSIGNMENT+'/TransportEquipment';
function children(node,tag){return (node?.children||[]).filter(n=>n.tag===tag)}
function value(node,tag){
 const rows=children(node,tag);
 if(rows.length>1)throw new Error('Keli '+tag+' įrašai. Patikslinkite transporto įrangą MDAS lange.');
 return rows[0]?.text||'';
}
function identifier(text,label){
 if(typeof text!=='string'||!/^\d{1,5}$/.test(text)||BigInt(text)===0n)throw new Error(label+': reikia teigiamo numerio iki 5 skaitmenų.');
 return BigInt(text).toString();
}
function scalar(node,schema,tag,text){
 const field=schema.children.find(f=>f.tag===tag);
 if(!field||field.children.length)throw new Error('Konteinerio laukas nepasiekiamas.');
 value(node,tag);
 if(children(node,tag).length)return {...node,children:node.children.map(n=>n.tag===tag?{...n,text}:n)};
 const all=[...node.children],order=schema.children.indexOf(field),at=all.findIndex(n=>schema.children.findIndex(f=>f.tag===n.tag)>order);
 all.splice(at<0?all.length:at,0,{tag,text,children:[]});return {...node,children:all};
}
function replaceGroup(node,schema,tag,rows){
 const all=node.children.filter(n=>n.tag!==tag),order=schema.children.findIndex(f=>f.tag===tag),at=all.findIndex(n=>schema.children.findIndex(f=>f.tag===n.tag)>order);
 all.splice(at<0?all.length:at,0,...rows);return {...node,children:all};
}
export function containerNumber(text){
 if(typeof text!=='string')throw new Error('Konteinerio numeris turi būti tekstas.');
 if(text.trim()==='')return '';
 if(text.length>17||!/^[!-~](?:[ -~]*[!-~])?$/.test(text))throw new Error('Konteinerio numeris: iki 17 ASCII ženklų, be tarpų pradžioje ar pabaigoje.');
 return text;
}

export function exContainerState(spec,tree,goodsPath){
 if(spec.id!=='ex-ie515-3.10'||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(goodsPath))throw new Error('Pasirinkite EX prekės įrašą.');
 const goods=paperField(spec,tree,goodsPath),shipment=paperField(spec,tree,'Declaration/GoodsShipment[1]'),consignment=paperField(spec,tree,CONSIGNMENT),field=paperField(spec,tree,EQUIPMENT);
 if(!goods.node||goods.ambiguous||!shipment.node||shipment.ambiguous||consignment.ambiguous||!consignment.schema||!field.schema)throw new Error('Prekės arba transporto įrangos duomenys nevienareikšmiai.');
 const goodsNumbers=children(shipment.node,'GoodsItem').map(n=>identifier(value(n,'goodsItemNumber'),'32 · Prekės numeris'));
 const maxReferences=field.schema.children.find(f=>f.tag==='GoodsReference')?.max||999;
 if(goodsNumbers.length>maxReferences)throw new Error('Viršijamas konteinerio prekių nuorodų skaičius.');
 if(new Set(goodsNumbers).size!==goodsNumbers.length)throw new Error('32 laukelio prekių numeriai kartojasi. Patikslinkite juos prieš keisdami konteinerius.');
 const current=identifier(value(goods.node,'goodsItemNumber'),'32 · Prekės numeris'),equipment=children(consignment.node,'TransportEquipment'),sequences=new Set(),rows=[],details=[];
 for(const [sourceIndex,node] of equipment.entries()){
  const sequence=identifier(value(node,'sequenceNumber'),'Transporto įrangos eilė');
  if(sequences.has(sequence))throw new Error('Transporto įrangos eilių numeriai kartojasi.');
  sequences.add(sequence);
  const number=value(node,'containerIdentificationNumber'),refs=children(node,'GoodsReference'),seen=new Set(),refSequences=new Set();
  if(refs.length>maxReferences)throw new Error('Viršijamas konteinerio prekių nuorodų skaičius.');
  const owners=refs.length?refs.map(ref=>{
   const id=identifier(value(ref,'goodsItemNumber'),'Konteinerio prekės nuoroda'),sequence=identifier(value(ref,'sequenceNumber'),'Prekės nuorodos eilė');
   if(seen.has(id)||refSequences.has(sequence))throw new Error('Konteinerio prekių nuorodos kartojasi. Patikslinkite jas MDAS lange.');
   seen.add(id);refSequences.add(sequence);return id;
  }):goodsNumbers;
  details.push({node,number,refs,owners,sequence,sourceIndex});
  if(number&&owners.includes(current))rows.push({sourceIndex,number,shared:owners.length>1,implicit:refs.length===0,ownerCount:owners.length});
 }
 return {goodsPath,current,goodsNumbers,rows,equipment,details,schema:field.schema,consignmentSchema:consignment.schema,consignment:consignment.node||blankNode(consignment.schema),max:field.schema.max};
}

export function exContainerEditable(conditions=[],row=null){
 const path=row?EQUIPMENT+`[${row.sourceIndex+1}]/containerIdentificationNumber[1]`:EQUIPMENT;
 const state=conditionalFieldState(conditions,path,row?.number||'');
 const group=conditionalFieldState(conditions,EQUIPMENT,row?.number||'');
 const indicator=conditionalFieldState(conditions,CONSIGNMENT+'/containerIndicator[1]',row?.number?'1':'');
 return {disabled:state.disabled||group.disabled||indicator.disabled,prohibited:state.prohibited||group.prohibited||indicator.prohibited,reason:[state.reason,group.reason,indicator.reason].filter(Boolean).join(' ')};
}

function hasExtraMetadata(node){return Object.keys(node).some(k=>!['tag','text','children'].includes(k))}
function hasMetadataBeyondContainer(node){
 if(hasExtraMetadata(node)||node.text)return true;
 return node.children.some(n=>{
  if(hasExtraMetadata(n))return true;
  if(n.tag==='Seal')return true;
  if(n.tag==='numberOfSeals')return value(node,n.tag)!=='0'&&value(node,n.tag)!=='';
  if(n.tag==='GoodsReference')return Boolean(n.text)||n.children.some(c=>!['sequenceNumber','goodsItemNumber'].includes(c.tag)||hasExtraMetadata(c)||c.children.length);
  if(n.children.length)return true;
  return !['sequenceNumber','containerIdentificationNumber'].includes(n.tag);
 });
}
function reference(schema,number,sequence='1'){
 return scalar(scalar(blankNode(schema),schema,'sequenceNumber',sequence),schema,'goodsItemNumber',number);
}
function nextSequence(used){let n=1;while(used.has(String(n)))n++;if(n>99999)throw new Error('Nebėra laisvo transporto įrangos eilės numerio.');used.add(String(n));return String(n)}

export function applyExContainers(spec,tree,goodsPath,rows,{readOnly=false,conditions=[],updateIndicator=true}={}){
 if(readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 const state=exContainerState(spec,tree,goodsPath),source=new Map(state.rows.map(r=>[r.sourceIndex,r]));
 if(!Array.isArray(rows)||rows.length>state.max)throw new Error('Per daug konteinerių eilučių.');
 const edits=new Map(),newRows=[];
 for(const row of rows){
  if(!row||typeof row!=='object')throw new Error('Netinkama konteinerio eilutė.');
  const number=containerNumber(row.number);
  if(row.sourceIndex==null){if(number)newRows.push(number);continue}
  if(!Number.isInteger(row.sourceIndex)||!source.has(row.sourceIndex)||edits.has(row.sourceIndex))throw new Error('Konteinerio eilutė neatitinka šios prekės sąrašo.');
  edits.set(row.sourceIndex,number);
 }
 for(const row of state.rows){
  const number=edits.get(row.sourceIndex)||'';
  if(number!==row.number){const condition=exContainerEditable(conditions,row);if(condition.disabled||(condition.prohibited&&number))throw new Error(condition.reason||'Šis konteinerio numeris šiuo metu neaktyvus.');}
 }
 if(newRows.length){const condition=exContainerEditable(conditions);if(condition.disabled||condition.prohibited)throw new Error(condition.reason||'Konteineriai šiai deklaracijai netaikomi.');}
 const unchanged=!newRows.length&&state.rows.every(row=>edits.get(row.sourceIndex)===row.number);
 if(unchanged&&(!updateIndicator||!state.details.some(d=>d.number)||paperField(spec,tree,CONSIGNMENT+'/containerIndicator[1]').value==='1'))return tree;
 const referenceSchema=state.schema.children.find(f=>f.tag==='GoodsReference'),used=new Set(state.details.map(d=>d.sequence)),result=[];
 for(const detail of state.details){
  if(!source.has(detail.sourceIndex)){result.push(detail.node);continue}
  const number=edits.get(detail.sourceIndex)||'';
  if(number===detail.number){result.push(detail.node);continue}
  const remaining=detail.owners.filter(n=>n!==state.current);
  let currentNode=detail.node;
  if(remaining.length){
   const remainingRefs=detail.refs.length?detail.refs.filter(ref=>identifier(value(ref,'goodsItemNumber'),'Prekės nuoroda')!==state.current):remaining.map((n,i)=>reference(referenceSchema,n,String(i+1)));
   result.push(replaceGroup(detail.node,state.schema,'GoodsReference',remainingRefs));
   // Removing the number must not remove this good's seal/metadata association.
   // Retain its own non-container equipment when there is more than a number.
   if(!number&&!hasMetadataBeyondContainer(detail.node))continue;
   const currentRefs=detail.refs.length?detail.refs.filter(ref=>identifier(value(ref,'goodsItemNumber'),'Prekės nuoroda')===state.current):[reference(referenceSchema,state.current)];
   currentNode=scalar(replaceGroup(structuredClone(detail.node),state.schema,'GoodsReference',structuredClone(currentRefs)),state.schema,'sequenceNumber',nextSequence(used));
  }
  if(number)result.push(scalar(currentNode,state.schema,'containerIdentificationNumber',number));
  else if(hasMetadataBeyondContainer(currentNode))result.push(scalar(currentNode,state.schema,'containerIdentificationNumber',''));
 }
 for(const number of newRows){
  let node=scalar(blankNode(state.schema),state.schema,'sequenceNumber',nextSequence(used));
  node=scalar(node,state.schema,'containerIdentificationNumber',number);node=scalar(node,state.schema,'numberOfSeals','0');
  result.push(replaceGroup(node,state.schema,'GoodsReference',[reference(referenceSchema,state.current)]));
 }
 if(result.length>state.max)throw new Error('Pakeitus bendrus konteinerius viršijamas transporto įrangos eilučių skaičius.');
 let next=replacePaperNode(spec,tree,CONSIGNMENT,replaceGroup(state.consignment,state.consignmentSchema,'TransportEquipment',result));
 if(updateIndicator&&result.some(n=>value(n,'containerIdentificationNumber'))){
  const indicator=conditionalFieldState(conditions,CONSIGNMENT+'/containerIndicator[1]','');
  if((indicator.disabled||indicator.prohibited)&&paperField(spec,tree,CONSIGNMENT+'/containerIndicator[1]').value!=='1')throw new Error(indicator.reason||'19 konteinerių požymis šiuo metu neaktyvus.');
  next=setPaperValue(spec,next,CONSIGNMENT+'/containerIndicator[1]','1');
 }
 return next;
}

export function appendPastedContainers(rows,text,max=9999){
 if(typeof text!=='string'||text.length>18000)throw new Error('Vienu kartu įklijuokite iki 1000 numerių (iki 18 000 ženklų).');
 const lines=text.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
 if(lines.length>1000)throw new Error('Vienu kartu galima įklijuoti iki 1000 numerių.');
 const numbers=lines.map(containerNumber),used=new Set(rows.map(r=>r.number)),added=[];
 for(const number of numbers)if(!used.has(number)){used.add(number);added.push({sourceIndex:null,number})}
 if(rows.length+added.length>max)throw new Error('Viršijamas konteinerių sąrašo dydis.');
 return [...rows,...added];
}
