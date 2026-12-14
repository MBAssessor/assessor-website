// Native D30.IsAgreedLocation has local BD/legacy Mdas attributes only.
// This flag records paper state; it never changes modern LocationOfGoods XML.
export const AGREED_LOCATION_KEY='agreed_location_mark';
export const AGREED_LOCATION_RECT=Object.freeze([335,395,170,12]);
export const AGREED_LOCATION_TOOLTIP='Vietinė blanko žyma; muitinės vietos leidimo nekeičia.';
const PROFILE='ex-ie515-3.10';

export function agreedLocationMark(spec,tree){
 if(spec?.id!==PROFILE||tree?.tag!=='Declaration'||!Array.isArray(tree.children))throw new Error('Ši blanko žyma skirta EX deklaracijos antraštei.');
 if(!Object.prototype.hasOwnProperty.call(tree,'paper_data'))return false;
 const data=tree.paper_data;
 if(!data||typeof data!=='object'||Array.isArray(data)||data.version!==1||data.profile!==PROFILE)throw new Error('Netinkami vietiniai EX blanko duomenys.');
 if(!Object.prototype.hasOwnProperty.call(data,AGREED_LOCATION_KEY))return false;
 if(typeof data[AGREED_LOCATION_KEY]!=='boolean')throw new Error('Vietinė „suder.“ žyma turi būti loginė reikšmė.');
 return data[AGREED_LOCATION_KEY];
}

export function setAgreedLocationMark(spec,tree,value,{readOnly=false}={}){
 if(readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(typeof value!=='boolean')throw new Error('Vietinė „suder.“ žyma turi būti loginė reikšmė.');
 const before=agreedLocationMark(spec,tree);
 // Untouched old drafts do not acquire absent metadata simply by rendering/saving.
 if(value===before)return tree;
 return {...tree,paper_data:{...(tree.paper_data||{version:1,profile:PROFILE}),[AGREED_LOCATION_KEY]:value}};
}

export function commitAgreedLocationMark(spec,initial,current,value,options={}){
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(initial!==current)throw new Error('Deklaracija pasikeitė. Pakartokite pakeitimą dabartiniame blanke.');
 return setAgreedLocationMark(spec,current,value,options);
}
