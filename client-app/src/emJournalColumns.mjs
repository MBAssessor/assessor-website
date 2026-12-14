// Existing 13 IDs plus the Records carrier snapshot. Legacy arrays remain valid.
export const columnCatalog=Object.freeze([
  ['open','Veiksmai',150],['lrn','Numeris (LRN)',150],['mrn','MRN',150],['type','Tipas',45],
  ['created','Data',70],['transport','Pristatymas',280],['response','Būklės pranešimas',65],
  ['process','Būklė',360],['consignor','Siuntėjas',140],['consignee','Gavėjas',140],
  ['declarant','Deklarantas',140],['carrier','Vežėjas',140],['office','Muitinės įstaiga',100],['responseDate','Paskutinio pranešimo data',100],
].map(([id,label,width])=>Object.freeze({id,label,width})));
export const columnLabel=id=>columnCatalog.find(c=>c.id===id)?.label;
export function defaultColumns(){
  return columnCatalog.map(c=>({id:c.id,visible:true,width:c.width,wrap:false}));
}
export function validateColumns(value){
  if(!Array.isArray(value)||![13,14].includes(value.length))throw new Error('Stulpelių sąrašas neatitinka žurnalo.');
  const ids=new Set();
  for(const c of value){
    if(!c||typeof c!=='object'||Object.keys(c).sort().join(',')!=='id,visible,width,wrap'||
      !columnLabel(c.id)||ids.has(c.id))throw new Error('Stulpelių sąrašas neatitinka žurnalo.');
    ids.add(c.id);
    if(typeof c.visible!=='boolean'||typeof c.wrap!=='boolean')throw new Error('Netinkama stulpelio parinktis.');
    if(!Number.isInteger(c.width)||c.width<30||c.width>640)
      throw new Error('Stulpelio plotis turi būti sveikas skaičius nuo 30 iki 640 px.');
  }
  const expected=columnCatalog.filter(c=>value.length===14||c.id!=='carrier');
  if(expected.some(c=>!ids.has(c.id)))throw new Error('Stulpelių sąrašas neatitinka žurnalo.');
  if(!value.some(c=>c.visible))throw new Error('Pasirinkite bent vieną matomą stulpelį.');
  return value;
}
export const copyColumns=value=>{
  const result=validateColumns(value).map(c=>({...c}));
  // A legacy profile keeps its visible layout and order. No GET writes to DB.
  if(!result.some(c=>c.id==='carrier'))result.push({id:'carrier',visible:false,width:140,wrap:false});
  return result;
};
export function moveColumn(value,id,step){
  if(step!==-1&&step!==1)throw new Error('Netinkama perkėlimo kryptis.');
  const result=value.map(c=>({...c})),from=result.findIndex(c=>c.id===id),to=from+step;
  if(from<0)throw new Error('Nežinomas žurnalo stulpelis.');
  if(to>=0&&to<result.length)[result[from],result[to]]=[result[to],result[from]];
  return result;
}
export const visibleColumns=value=>validateColumns(value).filter(c=>c.visible);
export const cellStyle=c=>({whiteSpace:c.wrap?'normal':'nowrap',
  overflowWrap:c.wrap?'anywhere':'normal',overflow:'hidden',textOverflow:'ellipsis'});
