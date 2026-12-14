// All prepared/automated declarations open the same Records editor as the archive.
export function openExistingDeclaration(recordId,{openWindow,onInline}={}) {
  if(!Number.isSafeInteger(recordId)||recordId<=0)throw new Error('Neteisingas esamos deklaracijos numeris.');
  if(typeof openWindow==='function')return openWindow(`/records/${recordId}`);
  if(typeof onInline!=='function')throw new Error('Deklaracijos redaktoriaus atverti nepavyko.');
  return onInline(recordId);
}
