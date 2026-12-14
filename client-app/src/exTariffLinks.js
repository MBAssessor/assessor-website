import {paperField} from './paperBlankModel.js';

function scalar(spec,tree,path){
 const field=paperField(spec,tree,path);
 if(!field.available||field.ambiguous||field.schema.children.length)throw new Error('Patikslinkite 33 laukelio prekės ir paskirties šalies duomenis.');
 if(typeof field.value!=='string')throw new Error('Netinkami 33 laukelio duomenys.');
 return field.value;
}

function tariffDate(signature,now){
 let date=signature,dateSource='signature';
 if(signature===''){
  if(!(now instanceof Date)||!Number.isFinite(now.getTime()))throw new Error('Nepavyko nustatyti šiandienos datos tarifų paieškai.');
  date=[String(now.getFullYear()).padStart(4,'0'),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
  dateSource='today';
 }
 const match=typeof date==='string'&&/^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
 if(!match)throw new Error('54 laukelio data netinkama. Įrašykite galiojančią datą formatu YYYY-MM-DD.');
 const [,yearText,monthText,dayText]=match,year=Number(yearText),month=Number(monthText),day=Number(dayText);
 const leap=year%4===0&&(year%100!==0||year%400===0);
 const days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
 if(year<1||month<1||month>12||day<1||day>days[month-1])throw new Error('54 laukelio data negalioja. Patikslinkite ją prieš atverdami tarifų paiešką.');
 return {date,dateSource};
}

// Avilda TaricForm opens an external tariff page; it does not return a selected
// commodity code. D54 is the declaration's local signature date, not acceptance.
export function exTariffLinks(spec,tree,goodsPath,{now=new Date()}={}){
 if(spec.id!=='ex-ie515-3.10')throw new Error('Ši tarifų paieška skirta EX blankui.');
 if(!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(goodsPath))throw new Error('Pasirinkite prekės įrašą tarifų paieškai.');
 const goods=paperField(spec,tree,goodsPath);
 if(!goods.node||goods.ambiguous)throw new Error('Pasirinkite vienareikšmį prekės įrašą tarifų paieškai.');
 const commodity=goodsPath+'/CommodityCode[1]';
 const hs=scalar(spec,tree,commodity+'/harmonisedSystemSubheadingCode[1]');
 const cn=scalar(spec,tree,commodity+'/combinedNomenclatureCode[1]');
 if(!/^\d{0,6}$/.test(hs)||!/^\d{0,2}$/.test(cn)||(cn!==''&&hs.length!==6))throw new Error('33 laukelio prekės kodas netinkamas. Patikslinkite jo skaitmenis prieš atverdami tarifų paiešką.');
 const code=hs+cn,shipment=goodsPath.slice(0,goodsPath.lastIndexOf('/'));
 const itemCountry=scalar(spec,tree,goodsPath+'/countryOfDestination[1]').trim();
 const country=(itemCountry||scalar(spec,tree,shipment+'/countryOfDestination[1]').trim()).toUpperCase();
 if(country&&!/^[A-Z]{2}$/.test(country))throw new Error('17a laukelio paskirties šalies kodą turi sudaryti dvi raidės.');
 const signature=tree.paper_data?.values?.signature_date??'';
 const {date,dateSource}=tariffDate(signature,now);
 const litar=new URL('https://litarweb.lrmuitine.lt/portal/browsetariff');
 litar.searchParams.set('date',date);
 litar.searchParams.set('tradeDirection','EXPORT');
 litar.searchParams.set('productCode',code);
 if(country)litar.searchParams.set('country',country);
 const taric=new URL('https://ec.europa.eu/taxation_customs/dds2/taric/measures.jsp');
 taric.searchParams.set('Lang','lt');
 taric.searchParams.set('SimDate',date.replaceAll('-',''));
 taric.searchParams.set('Taric',code);
 if(country)taric.searchParams.set('Area',country);
 return {litar:litar.href,taric:taric.href,code,country,date,dateSource};
}
