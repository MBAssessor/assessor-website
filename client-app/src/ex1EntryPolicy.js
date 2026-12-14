// Display only server-evaluated official postcode conditions; no EX1 blanket waiver.
export function ex1RecipientPostcodeNotice(profileId,conditions=[]){
 if(profileId!=='ex-ie515-3.10'||!Array.isArray(conditions))return null;
 const rows=conditions.filter(c=>c&&/\/Consignee\[\d+\]\/Address\[\d+\]\/postcode\[\d+\]$/.test(c.path||'')&&c.rules?.includes('R720LT'));
 if(!rows.length)return null;
 if(rows.some(c=>c.status==='required'))return {state:'required',text:'Gavėjo pašto kodas privalomas pagal jo šalies taisykles. Nežinomo kodo nespėjame.'};
 if(rows.some(c=>c.status!=='optional'))return {state:'pending',text:'Gavėjo pašto kodo privalomumui dar reikia galiojančios šalies ir oficialaus išimčių sąrašo patikros.'};
 return {state:'optional',text:'Gavėjo šaliai oficialiame išimčių sąraše leidžiama nepildyti pašto kodo. Esamo kodo netriname.'};
}
