export function shipmentContinuation(response){
 if(!response||!Array.isArray(response.items))throw Error('Nepavyko patikrinti esamos deklaracijos. Nauja kopija nekuriama.');
 const seen=new Set();
 for(const item of response.items){
  if(!Number.isSafeInteger(item?.record_id)||item.record_id<=0||typeof item.available!=='boolean'||seen.has(item.record_id))throw Error('Nevienareikšmis deklaracijos susiejimas. Nauja kopija nekuriama.');
  seen.add(item.record_id);
 }
 return {kind:response.items.length?'existing':'new',items:response.items};
}
