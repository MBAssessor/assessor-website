import {groupField,normalizeGroupValue,validateGroupSlots} from './exGoodsGroups.js';
import {blankNode,paperField,paperPaths,replacePaperNode,setPaperValue} from './paperBlankModel.js';

export const EX_GOODS_FIELDS={goods_number:'Prekės numeris',description:'Prekės aprašymas',commodity_code:'Prekės kodas',origin:'Kilmės šalis',gross_mass:'Bruto masė',net_mass:'Neto masė',invoice_amount:'42 · Faktūrinė vertė',statistical_value:'46 · Statistinė vertė (EUR)',supplementary_units:'Papildomas kiekis',package_type:'Pakuotės rūšis',package_count:'Pakuočių skaičius',package_marks:'Ženklai ir numeriai',requested_procedure:'Prašoma procedūra',previous_procedure:'Ankstesnė procedūra'};
const DECIMALS={gross_mass:[16,6,false],net_mass:[16,6,true],supplementary_units:[16,6,true],invoice_amount:[16,2,false],statistical_value:[16,2,false]};
const scalarPaths={statistical_value:'statisticalValue',description:'descriptionOfGoods',origin:'countryOfOrigin',gross_mass:'grossMass',net_mass:'netMass',supplementary_units:'supplementaryUnits',requested_procedure:'Procedure[1]/requestedProcedure',previous_procedure:'Procedure[1]/previousProcedure',package_type:'Packaging[1]/typeOfPackages',package_count:'Packaging[1]/numberOfPackages',package_marks:'Packaging[1]/shippingMarks'};
function decimal(value,key){
 const [digits,fraction,positive]=DECIMALS[key];
 if(!/^\d+(?:[.,]\d+)?$/.test(value))throw new Error(`${EX_GOODS_FIELDS[key]}: įrašykite skaičių be tūkstančių skirtukų ir eksponentės.`);
 let [whole,rest='']=value.replace(',','.').split('.');whole=whole.replace(/^0+(?=\d)/,'');rest=rest.replace(/0+$/,'');
 if(rest.length>fraction||(whole+rest).replace(/^0+/,'').length>digits)throw new Error(`${EX_GOODS_FIELDS[key]}: leidžiama iki ${digits} skaitmenų ir ${fraction} po kablelio.`);
 const canonical=whole+(rest?'.'+rest:'');
 if(positive&&!/[1-9]/.test(canonical))throw new Error(`${EX_GOODS_FIELDS[key]} turi būti daugiau už nulį.`);
 return canonical;
}
function scaled(value){const [whole,rest='']=value.split('.');return BigInt(whole+rest.padEnd(6,'0'))}
export function normalizeExGoods(values){
 if(!values||Array.isArray(values)||typeof values!=='object'||Object.keys(values).some(k=>!(Object.hasOwn(EX_GOODS_FIELDS,k)||groupField(k))))throw new Error('Nežinomas importo laukas.');
 if(Object.values(values).some(v=>typeof v!=='string'))throw new Error('Importo reikšmės turi būti tekstinės.');
 const data=Object.fromEntries(Object.entries(values).map(([k,v])=>[k,v.trim()]).filter(([,v])=>v));
 for(const key of ['description','commodity_code'])if(!data[key])throw new Error(`${EX_GOODS_FIELDS[key]}: privaloma reikšmė.`);
 for(const key of ['description','package_marks'])if((data[key]||'').length>512)throw new Error(`${EX_GOODS_FIELDS[key]}: leidžiama iki 512 simbolių.`);
 data.commodity_code=data.commodity_code.replace(/[.\s]/g,'');
 if(!/^\d{8}$/.test(data.commodity_code))throw new Error('Prekės kodą turi sudaryti tiksliai 8 skaitmenys; išsaugokite pradžios nulius.');
 if(data.goods_number&&!/^[1-9]\d{0,4}$/.test(data.goods_number))throw new Error('Prekės numeris turi būti nuo 1 iki 99999, be pradžios nulių.');
 for(const key of ['origin','package_type'])if(data[key]){data[key]=data[key].toUpperCase();if(!(key==='origin'?/^[A-Z]{2}$/:/^[A-Z0-9]{2}$/).test(data[key]))throw new Error(`${EX_GOODS_FIELDS[key]}: reikia dviejų kodo simbolių.`)}
 if(data.package_count){if(!/^\d{1,8}$/.test(data.package_count))throw new Error('Pakuočių skaičius: leidžiamas sveikas skaičius nuo 0 iki 99999999.');data.package_count=String(BigInt(data.package_count))}
 if((data.package_count!==undefined||data.package_marks)&&!data.package_type)throw new Error('Nurodykite pakuotės rūšį kartu su jos skaičiumi arba ženklais.');
 for(const key of ['requested_procedure','previous_procedure'])if(data[key]&&!/^\d{2}$/.test(data[key]))throw new Error(`${EX_GOODS_FIELDS[key]}: reikia dviejų skaitmenų.`);
 if(Boolean(data.requested_procedure)!==Boolean(data.previous_procedure))throw new Error('Prašomą ir ankstesnę procedūras pateikite kartu, pvz., 10 ir 00.');
 for(const key of Object.keys(data))if(groupField(key))data[key]=normalizeGroupValue(key,data[key]);
 validateGroupSlots(data);
 for(const key of Object.keys(DECIMALS))if(data[key])data[key]=decimal(data[key],key);
 // R907LT compares only positive gross mass; shared packaging may use zero
 // gross/packages on another item (R908LT). Declaration totals are checked later.
 if(data.net_mass&&data.gross_mass&&scaled(data.gross_mass)>0n&&scaled(data.net_mass)>scaled(data.gross_mass))throw new Error('Neto masė negali viršyti bruto masės.');
 return data;
}

export function previewExGoodsImport(table,mapping=table?.mapping,constants={}){
 const rows=table?.rows;
 if(!Array.isArray(rows)||rows.length<1||rows.length>500||rows.some(r=>!Array.isArray(r)||r.length>60||r.some(c=>typeof c!=='string'||c.length>10000)))throw new Error('Lentelėje leidžiama 1–500 eilučių, iki 60 stulpelių ir 10000 simbolių langelyje.');
 if(new TextEncoder().encode(JSON.stringify(rows)).length>750000)throw new Error('Lentelė per didelė; padalinkite failą.');
 if(!mapping||Array.isArray(mapping)||typeof mapping!=='object'||Object.entries(mapping).some(([k,v])=>!(Object.hasOwn(EX_GOODS_FIELDS,k)||groupField(k))||!Number.isInteger(v)||v<0||v>=60))throw new Error('Netinkamas stulpelių susiejimas.');
 if(new Set(Object.values(mapping)).size!==Object.keys(mapping).length)throw new Error('Vienas stulpelis negali būti susietas su keliais laukais.');
 if(!constants||Object.keys(constants).length>60||Array.isArray(constants)||typeof constants!=='object'||Object.entries(constants).some(([k,v])=>!(Object.hasOwn(EX_GOODS_FIELDS,k)||groupField(k))||typeof v!=='string'||!v.trim()||v.length>512||Object.hasOwn(mapping,k)))throw new Error('Tas pats laukas negali būti ir stulpelis, ir konstanta.');
 if(table.row_numbers!==undefined&&(!Array.isArray(table.row_numbers)||table.row_numbers.length!==rows.length||table.row_numbers.some(n=>!Number.isInteger(n)||n<1||n>1048576)))throw new Error('Netinkami šaltinio eilučių numeriai.');
 const seen=new Set(),items=rows.map((row,index)=>{
  try{
   if(Object.values(mapping).some(v=>v>=row.length))throw new Error('Eilutėje trūksta susieto stulpelio.');
   const data=normalizeExGoods({...Object.fromEntries(Object.entries(mapping).map(([k,v])=>[k,row[v]])),...constants});
   if(data.goods_number&&seen.has(data.goods_number))throw new Error('Prekės numeris šiame faile pasikartoja.');
   if(data.goods_number)seen.add(data.goods_number);
   return {index,row:table.row_numbers?.[index]??index+(table.data_start_row===1?1:2),status:'valid',message:'',data};
  }catch(e){return {index,row:table.row_numbers?.[index]??index+(table.data_start_row===1?1:2),status:'invalid',message:e.message}}
 });
 return {items,counts:{valid:items.filter(i=>i.status==='valid').length,invalid:items.filter(i=>i.status==='invalid').length}};
}

function goodsState(spec,tree){
 if(spec.id!=='ex-ie515-3.10')throw new Error('Šis prekių importas skirtas EX blankui.');
 const p=paperPaths(spec),shipment=paperField(spec,tree,p.shipment),schema=shipment.schema?.children.find(n=>n.tag==='GoodsItem');
 if(!shipment.node||shipment.ambiguous||!schema)throw new Error('Prekių siuntos duomenys nevienareikšmiai.');
 return {p,shipment,schema,goods:shipment.node.children.filter(n=>n.tag==='GoodsItem')};
}
// Optional placeholder replacement is a separate explicit choice. Any stored
// details, snapshots or actual content (including a chosen procedure) prevent it.
export function canReplaceEmptyExGoods(spec,tree){
 const {goods,schema}=goodsState(spec,tree);
 if(goods.length!==1)return false;
 const original=goods[0],empty=blankNode(schema);
 const clearNumber=node=>({...node,children:node.children.map(n=>n.tag==='goodsItemNumber'?{...n,text:''}:n)});
 return JSON.stringify(clearNumber(original))===JSON.stringify(empty);
}

export function appendExGoods(spec,tree,rows,{replaceEmptyPlaceholder=false,invoiceInputs=null,statisticalSources=[]}={}){
 if(!Array.isArray(rows)||!rows.length||rows.length>500)throw new Error('Pasirinkite nuo 1 iki 500 importo eilučių.');
 if(invoiceInputs!==null&&!(invoiceInputs instanceof WeakMap))throw new Error('Netinkami importo MIF šaltiniai.');
 const data=rows.map(normalizeExGoods),{p,shipment,schema,goods}=goodsState(spec,tree);
 if(replaceEmptyPlaceholder&&!canReplaceEmptyExGoods(spec,tree))throw new Error('Pakeisti galima tik vienintelę visiškai tuščią prekės eilutę.');
 const retained=replaceEmptyPlaceholder?[]:goods;
 if(retained.length+data.length>Math.min(schema.max,999))throw new Error('EX deklaracijoje leidžiama iki 999 prekių.');
 const used=new Set();let greatest=0;
 for(const good of retained){
  const nodes=good.children.filter(n=>n.tag==='goodsItemNumber');
  if(nodes.length>1)throw new Error('Esamų prekių numeriai nevienareikšmiai.');
  const number=nodes[0]?.text||'';
  if(!number)continue; // Preserve an existing unfinished draft exactly as it is.
  if(!/^[1-9]\d{0,4}$/.test(number)||used.has(number))throw new Error('Pirmiausia sutvarkykite esamų prekių numerius.');
  used.add(number);greatest=Math.max(greatest,Number(number));
 }
 for(const row of data)if(row.goods_number){if(used.has(row.goods_number))throw new Error(`Prekės numeris ${row.goods_number} jau naudojamas. Esami įrašai neperrašomi.`);used.add(row.goods_number)}
 const numbered=data.map(row=>{
  if(row.goods_number)return row;
  do{greatest++}while(used.has(String(greatest)));
  if(greatest>99999)throw new Error('Nebėra laisvo penkiaženklio prekės numerio.');
  used.add(String(greatest));return {...row,goods_number:String(greatest)};
 });
 let next=replaceEmptyPlaceholder?replacePaperNode(spec,tree,p.shipment,{...shipment.node,children:shipment.node.children.filter(n=>n.tag!=='GoodsItem')}):tree;
 numbered.forEach((row,index)=>{
  const path=p.shipment+`/GoodsItem[${retained.length+index+1}]`;
  next=replacePaperNode(spec,next,path,blankNode(schema));
  next=setPaperValue(spec,next,path+'/goodsItemNumber[1]',row.goods_number);
  next=setPaperValue(spec,next,path+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]',row.commodity_code.slice(0,6));
  next=setPaperValue(spec,next,path+'/CommodityCode[1]/combinedNomenclatureCode[1]',row.commodity_code.slice(6));
  for(const [key,subpath] of Object.entries(scalarPaths))if(row[key]!==undefined)next=setPaperValue(spec,next,path+'/'+subpath+'[1]',row[key]);
  for(const field of validateGroupSlots(row))next=setPaperValue(spec,next,path+'/'+field.path,row[field.key]);
  if(row.statistical_value!==undefined){
   const node=paperField(spec,next,path).node,source=statisticalSources[index]||{};
   next=replacePaperNode(spec,next,path,{...node,paper_data:{version:1,profile:spec.id,statistical_value_source:{...source,kind:'direct_import',state:'active',currency:'EUR',value:row.statistical_value}}});
  }
  if(row.invoice_amount!==undefined){const node=paperField(spec,next,path).node;next=replacePaperNode(spec,next,path,{...node,paper_data:{...(node.paper_data||{version:1,profile:spec.id}),values:{...(node.paper_data?.values||{}),invoice_amount:row.invoice_amount}}});invoiceInputs?.set(paperField(spec,next,path).node,row.invoice_amount)}
 });
 return next;
}
