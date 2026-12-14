// Display-only conversion. Always render the result as React text, never as HTML.
export function referenceLabel(value){
 const entities={nbsp:' ',amp:'&',lt:'<',gt:'>',quot:'"',apos:"'",ndash:'–',mdash:'—',euro:'€'};
 return String(value??'')
  .replace(/<!--[^]*?-->/g,' ')
  .replace(/<(script|style)\b[^>]*>[^]*?<\/\1\s*>/gi,' ')
  .replace(/<\/?(?:br|div|p|span|b|strong|i|em|u|ul|ol|li|table|tbody|tr|td|th|a)\b[^>]*>/gi,' ')
  .replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi,(full,entity)=>{
   if(entity[0]!=='#')return entities[entity.toLowerCase()]??full;
   const number=entity[1].toLowerCase()==='x'?parseInt(entity.slice(2),16):parseInt(entity.slice(1),10);
   return number>0&&number<=0x10ffff&&!(number>=0xd800&&number<=0xdfff)?String.fromCodePoint(number):full;
  }).replace(/\s+/g,' ').trim();
}
