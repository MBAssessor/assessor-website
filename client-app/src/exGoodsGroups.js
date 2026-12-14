import {GROUP_CATALOG} from './exGoodsGroupsCatalog.js';
export {GROUP_CATALOG};
export function groupField(key){
 const parts=key.split(':'),[prefix,tag,slot,field,base,baseField]=parts,group=GROUP_CATALOG[tag];
 if(prefix!=='group'||!Object.hasOwn(GROUP_CATALOG,tag)||!group||!/^[1-9]\d*$/.test(slot)||Number(slot)>group.max)return null;
 const nested=field==='TaxBase';
 if(nested?(parts.length!==6||!/^[1-9]\d*$/.test(base)||Number(base)>group.base_max):parts.length!==4)return null;
 const name=nested?'TaxBase/'+baseField:field;if(!Object.hasOwn(group.fields,name))return null;const definition=group.fields[name];
 return {key,tag,slot:Number(slot),base:nested?Number(base):null,field:nested?baseField:field,definition,path:`${tag}[${slot}]/`+(nested?`TaxBase[${base}]/`:'')+(nested?baseField:field)+'[1]',label:`${group.label} ${slot} · `+(nested?`Pagrindas ${base} · `:'')+definition.label};
}
export function normalizeGroupValue(key,value){
 const field=groupField(key);if(!field)throw Error('Nežinomas pasikartojančios grupės laukas.');
 const f=field.definition.facets,label=field.label;
 if(value.length>Number(f.maxLength||512)||f.length&&value.length!==Number(f.length))throw Error(label+': netinkamas simbolių skaičius.');
 if(['decimal','integer','nonNegativeInteger','positiveInteger'].includes(f.base)){
  if(!/^\d+(?:[.,]\d+)?$/.test(value))throw Error(label+': reikia neneigiamo skaičiaus.');
  let [a,b='']=value.replace(',','.').split('.');a=a.replace(/^0+(?=\d)/,'');b=b.replace(/0+$/,'');
  if(b.length>Number(f.fractionDigits??(f.base==='decimal'?6:0))||(a+b).replace(/^0+/,'').length>Number(f.totalDigits||16))throw Error(label+': netinkamas skaitmenų skaičius.');
  if(f.minExclusive==='0'&&!/[1-9]/.test(a+b))throw Error(label+': suma turi būti didesnė už nulį.');
  return a+(b?'.'+b:'');
 }
 if(f.base==='date'&&(!/^\d{4}-\d{2}-\d{2}$/.test(value)||!Number.isFinite(Date.parse(value+'T00:00:00Z'))||new Date(value+'T00:00:00Z').toISOString().slice(0,10)!==value))throw Error(label+': netinkama data.');
 if(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(value))throw Error(label+': neleistini valdymo simboliai.');
 return value;
}
export function validateGroupSlots(data){
 const fields=Object.keys(data).map(groupField).filter(Boolean),groups=new Map();
 for(const f of fields){const slots=groups.get(f.tag)||new Set();slots.add(f.slot);groups.set(f.tag,slots)}
 for(const [tag,slots] of groups){
  if(Math.max(...slots)!==slots.size)throw Error('Grupės '+GROUP_CATALOG[tag].label+' įrašai turi eiti iš eilės nuo 1, be tuščių tarpų.');
  for(const slot of slots){
   const prefix=`group:${tag}:${slot}:`;
   for(const [name,d] of Object.entries(GROUP_CATALOG[tag].fields))if(!name.includes('/')&&d.required&&!data[prefix+name])throw Error(`${GROUP_CATALOG[tag].label} ${slot}: trūksta ${d.label}.`);
   if(tag==='DutiesAndTaxes'){
    const bases=new Set(fields.filter(f=>f.tag===tag&&f.slot===slot&&f.base).map(f=>f.base));
    if(!bases.size||Math.max(...bases)!==bases.size)throw Error('Mokesčio pagrindo eilutės turi eiti iš eilės nuo 1.');
    for(const base of bases){const p=prefix+`TaxBase:${base}:`,amount=data[p+'amount'],quantity=data[p+'quantity'],unit=data[p+'measurementUnitAndQualifier'];if(Boolean(amount)===Boolean(quantity)||Boolean(quantity)!==Boolean(unit))throw Error('Mokesčio pagrindui reikia sumos arba kiekio su matavimo vienetu, be spėjamų reikšmių.');for(const [name,d] of Object.entries(GROUP_CATALOG[tag].fields))if(name.startsWith('TaxBase/')&&d.required&&!data[p+name.slice(8)])throw Error('Trūksta privalomo mokesčio pagrindo lauko: '+d.label);}
   }
  }
 }
 return fields.sort((a,b)=>a.tag.localeCompare(b.tag)||a.slot-b.slot||(a.base||0)-(b.base||0)||a.path.localeCompare(b.path));
}
