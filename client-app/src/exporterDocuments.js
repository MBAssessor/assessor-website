// Copy only the reviewed exporter contract, never all organization documents.
// The caller supplies an operator-triggered tree change (or explicit force).
const child=(node,tag)=>node?.children?.find(c=>c.tag===tag);
const text=(node,tag)=>child(node,tag)?.text||'';
const leaf=(tag,value)=>({tag,text:String(value),children:[]});
const equal=(a,b)=>JSON.stringify(a??null)===JSON.stringify(b??null);
const shipment=node=>node?.children?.filter(c=>c.tag==='GoodsShipment')||[];
const items=node=>shipment(node).flatMap(s=>s.children?.filter(c=>c.tag==='GoodsItem')||[]);
const iso=value=>typeof value==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(value)&&Number.isFinite(Date.parse(value))&&new Date(value).toISOString().slice(0,10)===value;

export function exporterContractDocument(snapshot){
 const rows=snapshot?.details?.documents;
 if(!Array.isArray(rows))return {document:null,problem:'missing_mt_document'};
 const matches=rows.filter(row=>row?.code==='9L32');
 if(!matches.length)return {document:null,problem:'missing_mt_document'};
 if(matches.some(row=>typeof row.number!=='string'||!row.number||row.number!==row.number.trim()||row.number.length>70||/[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/.test(row.number)||!iso(row.date)))return {document:null,problem:'invalid_mt_document'};
 const unique=new Map(matches.map(row=>[JSON.stringify([row.number,row.date]),row]));
 if(unique.size!==1)return {document:null,problem:'ambiguous_mt_document'};
 const one=unique.values().next().value;
 return {document:{code:'9L32',number:one.number,date:one.date},problem:null};
}

export function projectExporterDocuments(next,previous,spec,{force=false}={}){
 const result={next,changed:false,added:0,conflicts:[]};
 if(spec?.id!=='ex-ie515-3.10'||spec.mode!=='new_declaration'||next?.tag!=='Declaration')return result;
 const exporter=child(next,'Exporter'),snapshot=exporter?.registry_snapshot;
 if(!snapshot?.id)return result;
 const previousSnapshot=child(previous,'Exporter')?.registry_snapshot;
 if(!force&&equal(snapshot,previousSnapshot)&&items(next).length<=items(previous).length)return result;
 const {document,problem}=exporterContractDocument(snapshot);
 if(problem)return {...result,conflicts:[problem]};
 const shared=shipment(next).flatMap(s=>s.children?.filter(row=>row.tag==='SupportingDocument'&&text(row,'type')==='9L32')||[]);
 const itemContracts=items(next).flatMap(s=>s.children?.filter(row=>row.tag==='SupportingDocument'&&text(row,'type')==='9L32')||[]);
 if(shared.length){
  if(itemContracts.length)return {...result,conflicts:['mt_document_mixed_levels']};
  if(shared.length!==1)return {...result,conflicts:['shipment_mt_document_duplicate']};
  if(shared.some(row=>text(row,'referenceNumber')!==document.number||text(row,'dateOfValidity')))return {...result,conflicts:['shipment_mt_document_conflict']};
  return result;
 }
 const shipmentSchema=child(spec.tree,'GoodsShipment'),itemSchema=child(shipmentSchema,'GoodsItem'),documentSchema=child(itemSchema,'SupportingDocument');
 if(!documentSchema||!['sequenceNumber','type','referenceNumber','dateOfValidity'].every(tag=>documentSchema.children?.some(c=>c.tag===tag)))return {...result,conflicts:['mt_document_schema_unsupported']};
 const plan=new Map();
 for(const [index,item] of items(next).entries()){
  const documents=item.children?.filter(c=>c.tag==='SupportingDocument')||[];
  const contracts=documents.filter(row=>text(row,'type')==='9L32');
  if(contracts.length>1)result.conflicts.push(`goods_item_${index+1}_mt_document_duplicate`);
  if(contracts.some(row=>text(row,'referenceNumber')!==document.number||text(row,'dateOfValidity')))result.conflicts.push(`goods_item_${index+1}_mt_document_conflict`);
  if(contracts.length)continue;
  if(documents.length>=documentSchema.max){result.conflicts.push(`goods_item_${index+1}_document_limit`);continue;}
  const used=documents.map(row=>text(row,'sequenceNumber')).filter(Boolean);
  if(used.some(value=>!/^\d+$/.test(value)||Number(value)>99999)||new Set(used.map(Number)).size!==used.length){result.conflicts.push(`goods_item_${index+1}_document_sequence_invalid`);continue;}
  const sequence=Math.max(0,...used.map(Number))+1;
  if(sequence>99999){result.conflicts.push(`goods_item_${index+1}_document_sequence_limit`);continue;}
  const values={sequenceNumber:sequence,type:'9L32',referenceNumber:document.number};
  const row={tag:'SupportingDocument',text:'',children:documentSchema.children.filter(c=>Object.hasOwn(values,c.tag)).map(c=>leaf(c.tag,values[c.tag])),
   paper_data:{version:1,profile:spec.id,archive_contract_date:{value:document.date,reference_number:document.number,type:'9L32',party_id:snapshot.id,party_version:snapshot.version}}};
  const children=[...(item.children||[])],order=itemSchema.children.findIndex(c=>c.tag==='SupportingDocument');
  const at=children.findIndex(c=>{const n=itemSchema.children.findIndex(s=>s.tag===c.tag);return n>order;});
  children.splice(at<0?children.length:at,0,row);plan.set(item,{...item,children});
 }
 // All-or-nothing: never produce a half-updated multi-item declaration.
 if(result.conflicts.length)return result;
 if(!plan.size)return result;
 return {...result,next:{...next,children:next.children.map(s=>s.tag!=='GoodsShipment'?s:{...s,children:s.children.map(item=>plan.get(item)||item)})},changed:true,added:plan.size};
}

export function exporterDocumentProblemLabel(code){
 const fixed={missing_mt_document:'Eksportuotojo kortelėje nėra 9L32 sutarties.',invalid_mt_document:'Patikslinkite 9L32 sutarties numerį ir datą organizacijos kortelėje.',ambiguous_mt_document:'Organizacijos kortelėje yra skirtingų 9L32 sutarčių. Operatorius turi pasirinkti aktualią sutartį.',mt_document_schema_unsupported:'Šiame blanke sutarties laukų susiejimas dar nepatvirtintas.',mt_document_mixed_levels:'9L32 sutartis įrašyta ir prie siuntos, ir prie prekių. Suderinkite jos taikymo lygmenį.',shipment_mt_document_conflict:'Siuntos 9L32 sutartis nesutampa su eksportuotojo kortele. Esamas įrašas nepakeistas.',shipment_mt_document_duplicate:'Siuntoje yra keli 9L32 sutarties įrašai. Patikrinkite dublikatus; jie nepašalinti.'};
 if(fixed[code])return fixed[code];
 const item=/^goods_item_(\d+)_(.+)$/.exec(code||'');
 if(!item)return 'Sutarties perkelti nepavyko. Patikrinkite esamus dokumentus.';
 const reasons={mt_document_conflict:'9L32 sutartis nesutampa su eksportuotojo kortele; esamas įrašas nepakeistas.',mt_document_duplicate:'yra keli 9L32 sutarties įrašai. Patikrinkite dublikatus; jie nepašalinti.',document_limit:'pasiekta dokumentų skaičiaus riba.',document_sequence_invalid:'patikslinkite dokumentų eilės numerius.',document_sequence_limit:'pasiekta dokumentų eilės numerių riba.'};
 return `Prekė ${item[1]}: ${reasons[item[2]]||'patikrinkite dokumentus.'}`;
}
