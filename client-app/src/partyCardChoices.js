// Exact registry (not customs representation-status) choices:
// CompanyTypeExtension.GetName, Lithuanian native Lang resources, and
// CompanyData.Initialize -> Mdas.Country / AeoCodeReferenceItem constructors.
// See work/ex-party-compact/{picker-source,country-source}.json.
export const PARTY_STATUS_CHOICES=Object.freeze([
 Object.freeze({code:'1',label:'Juridinis asmuo (1)'}),
 Object.freeze({code:'2',label:'Juridinio asmens teisių neturinti įmonė (2)'}),
 Object.freeze({code:'3',label:'fizinis asmuo (3)'}),
 Object.freeze({code:'4',label:'kita (4)'}),
]);
export const PARTY_REFERENCE_LISTS=Object.freeze({country:'620COM',aeo:'49LT',guarantee:'47LT'});
const core=new Set(['name','eori','country','city','street','postcode']);

export function partyStatusOptions(value=''){
 if(typeof value!=='string')throw new Error('Netinkama organizacijos statuso reikšmė.');
 const rows=[{code:'',label:'—'},...PARTY_STATUS_CHOICES];
 // An old/imported label, code, or unknown value is never normalized on open.
 if(value&&!rows.some(row=>row.code===value))rows.push({code:value,label:value+' (esama reikšmė)'});
 return rows;
}

export function changePartyCardValue(draft,key,value,{readOnly=false}={}){
 if(readOnly)throw new Error('Kortelę leidžiama tik peržiūrėti.');
 if(!draft||typeof draft!=='object'||!draft.details||typeof draft.details!=='object'||Array.isArray(draft.details)||!key||['__proto__','prototype','constructor'].includes(key))throw new Error('Netinkami kortelės duomenys.');
 const before=core.has(key)?draft[key]:draft.details[key];
 if(before===value)return draft;
 return core.has(key)?{...draft,[key]:value}:{...draft,details:{...draft.details,[key]:value}};
}

export function partyReferenceLookupUrl(kind,{q='',day,offset=0}={}){
 const list=Object.hasOwn(PARTY_REFERENCE_LISTS,kind)&&PARTY_REFERENCE_LISTS[kind];
 if(!list||typeof day!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(day)||typeof q!=='string'||q.length>150||!Number.isSafeInteger(offset)||offset<0||offset>600000)throw new Error('Netinkama žinyno užklausa.');
 return '/api/reference-data/lists/'+list+'?'+new URLSearchParams({q,on:day,include_expired:'false',offset:String(offset)});
}

export function partyReferenceChoiceEnabled(kind,row,day,listId){
 if(!Object.hasOwn(PARTY_REFERENCE_LISTS,kind)||listId!==PARTY_REFERENCE_LISTS[kind]||!row||typeof row.code!=='string'||!row.code||typeof day!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(day))return false;
 if(kind==='country'?!/^[A-Z]{2}$/.test(row.code):row.code.length>(kind==='guarantee'?3:35))return false;
 for(const key of ['valid_from','valid_to'])if(row[key]&&(!/^\d{4}-\d{2}-\d{2}$/.test(row[key])))return false;
 return (!row.valid_from||row.valid_from<=day)&&(!row.valid_to||row.valid_to>=day);
}

export function partyChoiceCanApply({kind,row,data,day,initialValue,currentValue,disabled=false}){
 return !disabled&&initialValue!==null&&initialValue===currentValue&&Array.isArray(data?.items)&&data.items.includes(row)&&partyReferenceChoiceEnabled(kind,row,day,data.list?.id);
}
