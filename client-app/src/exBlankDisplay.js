// Read-only projections. Never add values to the declaration or paper metadata.
import {paperField,paperPaths} from './paperBlankModel.js';
import {exPaperTotals} from './exPaperTotals.js';

export function packageTotalDisplay(spec,tree){
 const values=tree.paper_data?.values||{};
 if(Object.hasOwn(values,'total_packages'))return {value:values.total_packages??'',source:'saved',notice:'Išsaugota šio blanko vietų suma.'};
 const sum=exPaperTotals(spec,tree).packages;
 return {value:sum.value??'',source:sum.value===null?'unknown':'derived',notice:sum.value===null?'Vietų suma nenustatyta. '+sum.issues.join(' '):'Visų deklaruotų pakuočių skaičių suma. Bendros pakuotės turi būti apskaitytos vieną kartą. Tik rodymas; duomenys nepakeisti.'};
}

export function previousDocumentsDisplay(spec,tree,item=1){
 const p=paperPaths(spec,item),rows=[];
 for(const [scope,parentPath] of [['shipment',p.shipment],['goods',p.goods]]){
  const parent=paperField(spec,tree,parentPath),schema=parent.schema?.children.find(c=>c.tag==='PreviousDocument');
  if(!schema)continue;
  const siblings=(parent.node?.children||[]).filter(c=>c.tag==='PreviousDocument');
  siblings.forEach((node,i)=>{
   const value=tag=>node.children.find(c=>c.tag===tag)?.text||'';
   rows.push({scope,parentPath,path:parentPath+'/PreviousDocument['+(i+1)+']',schema,
    label:scope==='shipment'?'Siunta':'Prekė '+item,type:value('type'),reference:value('referenceNumber'),
    goodsItemIdentifier:schema.children.some(c=>c.tag==='goodsItemIdentifier')?value('goodsItemIdentifier'):null});
  });
 }
 return {rows,shipment:rows.filter(r=>r.scope==='shipment'),goods:rows.filter(r=>r.scope==='goods'),
  // Preserve the existing goods editor. Shipment and mixed views are read-only.
  readOnlyProjection:rows.some(r=>r.scope==='shipment'),single:rows.length===1?rows[0]:null};
}

export function documentSummaryLines(rows){
 return rows.map(row=>[row.code,row.reference,row.date,row.text].filter(Boolean).join(' '));
}

export const signatureKeys=['signature_place','signature_date','signature_name','signature_position','signature_other'];
export function signatureDisplay(tree,selected14=null){
 const source=tree.paper_data?.values||{},values=Object.fromEntries(signatureKeys.map(k=>[k,Object.hasOwn(source,k)?source[k]:'']));
 const derived=[];
 // The same resolved card as box14 is a display source, not certificate proof.
 const details=selected14?.details||{};
 for(const [key,value] of [['signature_name',details.representative_name],['signature_position',details.representative_position],['signature_other',details.certificate_number]]){
  if(!Object.hasOwn(source,key)&&value){values[key]=value;derived.push(key)}
 }
 return {values,present:signatureKeys.filter(k=>Object.hasOwn(source,k)),hasContent:signatureKeys.some(k=>Boolean(values[k])),
  derived,notice:derived.length?'Iš 14 langelyje pasirinkto atstovo. Tai rekvizitų rodymas; aktyvaus muitinės sertifikato susiejimas nepatvirtintas. Vieta ir data automatiškai nepildomos.':signatureKeys.some(k=>Boolean(values[k]))?'54 langelio reikšmės iš šio blanko duomenų.':'54 langelio vieta, data ir pasirašymo duomenys šiame blanke nepateikti. XML kontaktas ir ankstesnio dokumento parašas automatiškai neperkeliami.'};
}

const normalized=id=>typeof id==='string'?id.trim().toUpperCase():'';
export function samePartyIdentity(a,b){return Boolean(normalized(a))&&normalized(a)===normalized(b)}
// Preserve imported fields even where an identification-only editing rule would
// normally hide them. Displaying existing XML never applies/cleans a party.
export function declarationPartyDisplay(node,baseParty){
 const child=(n,tag)=>n?.children?.find(c=>c.tag===tag),value=(n,tag)=>child(n,tag)?.text;
 const address=child(node,'Address'),data={...baseParty,details:{...baseParty.details}},present=[];
 for(const [key,raw] of [['name',value(node,'name')],['street',value(address,'streetAndNumber')??value(address,'street')],['country',value(address,'country')],['postcode',value(address,'postcode')],['city',value(address,'city')]]){
  if(raw!==undefined&&raw!==''){data[key]=raw;present.push(key)}
 }
 if(present.includes('name'))data.details.name2='';
 return {data,present};
}
export function overlayPartyDisplay(base,card){
 const data={...card,eori:base.eori,details:{...card.details}};
 for(const key of ['name','street','country','postcode','city'])if(base[key])data[key]=base[key];
 for(const [key,value] of Object.entries(base.details||{}))if(value)data.details[key]=value;
 // An existing XML/company name is already the complete original name. Do not
 // append another card's second name line after declarationPartyDisplay clears it.
 if(base.name)data.details.name2=base.details?.name2||'';
 return data;
}
export function partyDisplayRole(number,path){
 const tag=path?.split('/').at(-1)?.replace(/\[\d+\]$/,'');
 return number===2&&tag==='Exporter'||number===14&&['Declarant','Representative'].includes(tag)||number===50&&tag==='Carrier'?tag:null;
}
export function matchingDisplayCard(result,eori,number,ownerClientId){
 if(!Array.isArray(result?.items))return {status:'unavailable',notice:'Organizacijų žinyno atsakymas nepasiekiamas.'};
 const exact=result.items.filter(p=>samePartyIdentity(p.eori,eori)&&(p.active===true||p.active===1)&&
  p.client_id!=null&&String(p.client_id)===String(ownerClientId)&&
  (number===14||p.registry_kind!=='representative'));
 if(result.has_more)return {status:'ambiguous',choices:[],notice:'Žinyno atsakymas nepilnas. Kortelė automatiškai nepasirinkta.'};
 if(exact.length>1)return {status:'ambiguous',choices:exact.map(displayParty).filter(Boolean),notice:'Šiuo numeriu yra kelios kortelės. Pasirinkite rekvizitus tik rodymui; deklaracijos dalyvis ir atstovavimo būdas nesikeis.'};
 if(!exact.length)return {status:'missing',notice:'Atitinkančios aktyvios kortelės šio kliento žinyne nerasta. Rekvizitai nespėjami.'};
 const p=exact[0],data=displayParty(p);
 if(!data)return {status:'unavailable',notice:'Kortelės tapatybė nepatvirtinta.'};
 return {status:'matched',data,notice:'Rekvizitai iš atitinkančios šio kliento žinyno kortelės. Tik rodymas; deklaracijos duomenys nepakeisti.'};
}
function displayParty(p){
 if(typeof p.id!=='string'||!p.id||typeof p.name!=='string')return null;
 // Only the existing party display fields, no personal codes, passwords or notes.
 const data={id:p.id,version:p.version,registry_kind:p.registry_kind,eori:p.eori,details:{}};
 for(const k of ['name','street','country','postcode','city'])data[k]=typeof p[k]==='string'?p[k]:'';
 for(const k of ['name2','aeo_type','certificate_number','representative_name','representative_position','representative_phone','representative_email','contact_name','phone','email'])data.details[k]=typeof p.details?.[k]==='string'?p.details[k]:'';
 return data;
}
