// Presentation compatibility only. Does not identify/convert an XML schema,
// fill missing values, reorder nodes, or mutate saved profile metadata.
export function compatiblePresentationShape(schema,tree){
 let count=0;
 const object=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
 const allowed=new Set(['tag','text','children','registry_snapshot','paper_data']);
 function walk(s,n,depth){
  if(++count>20000||depth>35||!object(n)||Object.keys(n).some(k=>!allowed.has(k))||n.tag!==s.tag)return false;
  const value=Object.hasOwn(n,'text')?n.text:'',children=Object.hasOwn(n,'children')?n.children:[];
  if(typeof value!=='string'||value.length>20000||!Array.isArray(children))return false;
  if(['registry_snapshot','paper_data'].some(k=>Object.hasOwn(n,k)&&!object(n[k])))return false;
  const fields=s.children??[];
  if(!fields.length)return children.length===0;
  if(value)return false;
  const candidates=new Map(fields.filter(c=>!c.system).map(c=>[c.tag,c])),seen=new Map();
  for(const child of children){
   if(!object(child))return false;
   const field=candidates.get(child.tag),number=(seen.get(child.tag)||0)+1;seen.set(child.tag,number);
   if(!field||number>field.max||!walk(field,child,depth+1))return false;
  }
  // Missing required fields are allowed in a draft. No value validation PASS.
  return true;
 }
 return object(schema)&&walk(schema,tree,0);
}

export function resolveDeclarationPresentation(recordType,storedId,tree,profiles){
 if(storedId!==null&&storedId!==undefined){
  const spec=profiles.find(p=>p.id===storedId);
  if(typeof storedId!=='string'||!spec||spec.record_type!==recordType||spec.mode!=='new_declaration')return {status:'unsupported',reason:'Išsaugotas dokumento šablonas neatpažintas arba neatitinka dokumento tipo.'};
  return compatiblePresentationShape(spec.tree,tree)?{status:'resolved',id:spec.id,source:'stored'}:{status:'unsupported',reason:'Išsaugoto dokumento laukai neatitinka jo šablono. Duomenys nepakeisti.'};
 }
 const matches=profiles.filter(p=>p.record_type===recordType&&p.mode==='new_declaration'&&compatiblePresentationShape(p.tree,tree));
 if(matches.length===1)return {status:'resolved',id:matches[0].id,source:'compatible',notice:'Rodomas bendras '+recordType+' blankas. Pradinio dokumento schemos versija šiame įraše nenurodyta.'};
 return matches.length?{status:'ambiguous',reason:'Šiam įrašui tinka keli dokumentų šablonai. Šablonas automatiškai nespėjamas; išsaugoti duomenys nepakeisti.'}:{status:'unsupported',reason:'Šio dokumento duomenų struktūrai tinkamas blankas nenustatytas. Išsaugoti duomenys nepakeisti.'};
}
