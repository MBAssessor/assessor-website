import {paperField} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';

export function normalizeExUnitCode(value){
 if(typeof value!=='string')throw new Error('Mato vienetas turi būti tekstinis kodas.');
 const code=value.trim().toUpperCase();
 if(code&&!/^[A-Z0-9]{3,4}$/.test(code))throw new Error('Mato vieneto kodą sudaro 3 ženklai ir pasirenkamas 1 ženklo kvalifikatorius.');
 return code;
}

export function normalizeExUnitQuantity(value,{positive=false,label='Kiekis'}={}){
 if(typeof value!=='string')throw new Error(label+': įrašykite skaičių.');
 const text=value.trim().replace(',','.');
 if(!text)return '';
 if(!/^\d+(?:\.\d+)?$/.test(text))throw new Error(label+': naudokite neneigiamą skaičių be grupavimo ženklų.');
 const [whole,fraction='']=text.split('.'),significantWhole=whole.replace(/^0+/,'');
 // XML totalDigits counts significant value digits; leading and fractional
 // trailing zeroes do not consume precision. Preserve the original six places.
 if(fraction.length>6||significantWhole.length+fraction.replace(/0+$/,'').length>16)throw new Error(label+': leidžiama iki 16 skaitmenų ir 6 skaitmenų po kablelio.');
 if(positive&&!/[1-9]/.test(text))throw new Error(label+': užpildytas 41 laukelio kiekis turi būti didesnis už nulį; netaikomą kiekį palikite tuščią.');
 if(text.length>24)throw new Error(label+': įrašas per ilgas.');
 return text;
}

export function exUnitRowState(spec,tree,path,kind,{conditions=[],readOnly=false}={}){
 const goods=paperField(spec,tree,path),quantityPath=kind==='41'?path+'/supplementaryUnits[1]':path+'/paper_data/values/quantity';
 const field=kind==='41'?paperField(spec,tree,quantityPath):goods;
 const key=kind==='41'?'supplementary_unit':'quantity_unit';
 const value=kind==='41'?field.value:goods.node?.paper_data?.values?.quantity||'';
 const unit=goods.node?.paper_data?.values?.[key]||'';
 const condition=conditionalFieldState(conditions,quantityPath,value||unit);
 const available=['41','313'].includes(kind)&&spec.id==='ex-ie515-3.10'&&goods.node?.tag==='GoodsItem'&&!goods.ambiguous&&field.available&&!field.ambiguous;
 return {editable:Boolean(available&&!readOnly&&!field.schema?.system&&!condition.disabled),
  reason:!available?'Prekės kiekio laukas nepasiekiamas arba nevienareikšmis.':condition.reason||'',prohibited:condition.prohibited};
}

export function exUnitLookupDate(root,now=new Date()){
 const signature=root?.paper_data?.values?.signature_date??'';
 const day=signature||[String(now.getFullYear()).padStart(4,'0'),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
 const m=typeof day==='string'&&/^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
 if(!m)throw new Error('Patikslinkite 54 laukelio datą (YYYY-MM-DD) prieš atverdami vienetų žinyną.');
 const y=Number(m[1]),month=Number(m[2]),d=Number(m[3]),days=[31,y%4===0&&(y%100!==0||y%400===0)?29:28,31,30,31,30,31,31,30,31,30,31];
 if(y<1||month<1||month>12||d<1||d>days[month-1])throw new Error('54 laukelio data negalioja.');
 return day;
}

export function unitChoiceEnabled(row,day){
 return Boolean(/^\d{4}-\d{2}-\d{2}$/.test(day)&&row&&/^[A-Z0-9]{3,4}$/.test(row.code)&&(!row.valid_from||row.valid_from.slice(0,10)<=day)&&(!row.valid_to||row.valid_to.slice(0,10)>=day));
}
