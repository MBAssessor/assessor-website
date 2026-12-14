import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';

export const EX_DESCRIPTION_RECT=[45,498,420,48];
export const SPECIALIST_FIELDS={
 Vehicle:[['brand','Markė'],['model','Modelis'],['colour','Spalva'],['yearOfProduction','Pagaminimo metai'],['vinNumber','Kėbulo Nr. (VIN)'],['engineNumber','Variklio Nr.'],['capacityOfEngine','Variklio tūris (cm³)'],['powerOfEngine','Variklio galia'],['typeOfFuel','Kuras'],['description','Papildoma informacija']],
 Gun:[['category','Kategorija'],['type','Tipas'],['model','Modelis'],['calibre','Kalibras'],['description','Papildoma informacija']]
};
export const SPECIALIST_GEOMETRY={Vehicle:{width:762.5,height:693.75},Gun:{width:581.25,height:662.5}};
export function descriptionContextProblem(opened,current){
 if(['tree','spec','path','recordId','userId','clientId'].some(key=>opened[key]!==current[key]))return 'Pasikeitė deklaracija, prekė arba naudotojo aplinka. Atverkite laukelį iš naujo.';
 return '';
}
// Only effective prohibitions for this goods/kind (or its ancestors) matter.
// Fresh array instances, order, reasons and unrelated goods must not invalidate
// a draft when the background validation report refreshes.
export function specialistConditionsKey(conditions,path,kind){
 if(!SPECIALIST_FIELDS[kind])throw new Error('Nežinoma kortelė.');
 const normalize=p=>String(p||'').replace(/\[1\](?=\/|$)/g,''),base=normalize(path+'/'+kind);
 return JSON.stringify([...new Set((conditions||[]).filter(c=>c.status==='prohibited').map(c=>normalize(c.path)).filter(p=>p&&(p===base||base.startsWith(p+'/')||p.startsWith(base+'/')||p.startsWith(base+'['))))].sort());
}
export function commitExSpecialistDraft(initial,current,next,path,kind,openedConditionsKey,options={}){
 if(initial!==current)throw new Error('Deklaracija pasikeitė. Atverkite kortelę iš naujo.');
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(openedConditionsKey!==specialistConditionsKey(options.conditions,path,kind))throw new Error('Pasikeitė šios prekės kortelės taikymo sąlygos. Atverkite kortelę iš naujo; nepatvirtinti pakeitimai nebus įrašyti.');
 return JSON.stringify(initial)===JSON.stringify(next)?current:next;
}
// Capture both scopes at dialog open. A description restriction is relevant
// only when the user explicitly elects to replace the goods description.
export function vehicleDescriptionConditionsKeys(conditions,path){
 const normalize=p=>String(p||'').replace(/\[1\](?=\/|$)/g,''),leaf=normalize(path+'/descriptionOfGoods[1]');
 const description=JSON.stringify([...new Set((conditions||[]).filter(c=>c.status==='prohibited').map(c=>normalize(c.path)).filter(p=>p&&(p===leaf||leaf.startsWith(p+'/'))))].sort());
 return {vehicle:specialistConditionsKey(conditions,path,'Vehicle'),description};
}
// Apply an opened Vehicle draft and an explicitly reviewed 31 text as one
// immutable transaction. Never accept a caller-provided replacement tree or
// infer consent from the presence of generated text. Formula/labels stay UI
// state; only existing canonical Vehicle leaves and descriptionOfGoods change.
export function commitExVehicleDescriptionDraft(opened,current,draft,catalog,openedKeys,options={}){
 if(!opened||!current)throw new Error('Atverkite transporto priemonės kortelę iš naujo.');
 const problem=descriptionContextProblem(opened,current);if(problem)throw new Error(problem);
 if(options.readOnly||opened.readOnly||current.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(!draft||draft.kind!=='Vehicle'||draft.index!==0)throw new Error('Pasirinkite transporto priemonės kortelę.');
 if(options.replaceDescription!==undefined&&typeof options.replaceDescription!=='boolean')throw new Error('Aiškiai pasirinkite, ar keisti prekės aprašymą.');
 const {spec,tree,path}=opened,replace=options.replaceDescription===true,keys=vehicleDescriptionConditionsKeys(options.conditions,path);
 goods(spec,tree,path);
 if(!openedKeys||openedKeys.vehicle!==keys.vehicle||(replace&&openedKeys.description!==keys.description))throw new Error('Pasikeitė kortelės arba prekės aprašymo taikymo sąlygos. Atverkite kortelę iš naujo; nepatvirtinti pakeitimai nebus įrašyti.');
 if(replace){
  const field=paperField(spec,tree,path+'/descriptionOfGoods[1]');
  if(!field.schema||field.ambiguous)throw new Error('Aprašymo duomenys nevienareikšmiai.');
  if(typeof options.description!=='string')throw new Error('Prekės aprašymas turi būti tekstas.');
  if(Array.from(options.description).length>512)throw new Error('Prekės aprašymas: daugiausia 512 ženklų.');
  // Validate even a selected unchanged legacy value. No clipping or trimming.
  validateValue(field.schema,options.description);
 }
 const next=applyExSpecialist(spec,tree,tree,path,draft,catalog,options);
 return replace?applyExDescription(spec,next,next,path,options.description,options):next;
}
const rows=(node,tag)=>(node?.children||[]).filter(n=>n.tag===tag);
function scalar(node,tag){const found=rows(node,tag);if(found.length>1)throw new Error('Kartojasi '+tag+' laukas. Patikslinkite visus prekės duomenis.');return found[0]?.text||''}
function goods(spec,tree,path){
 if(spec.id!=='ex-ie515-3.10'||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(path))throw new Error('Pasirinkite EX prekės įrašą.');
 const field=paperField(spec,tree,path);if(!field.node||field.ambiguous)throw new Error('Prekės duomenys nevienareikšmiai.');return field;
}
export function descriptionFormMatch(code,catalog){
 const text=String(code||'').trim(),entries=catalog?.rows||[];
 for(let n=text.length;n>0;n--){
  const found=entries.filter(row=>String(row.prefix).trim()===text.slice(0,n));
  if(found.length>1)throw new Error('Specialių kortelių žinyne kartojasi prekės kodo priešdėlis.');
  if(found.length){const row=found[0],form=String(row.form||'').trim().toUpperCase();return {row,kind:form==='FRMCARDATA'?'Vehicle':form==='FRMGUNDATA'?'Gun':null}}
 }
 return {row:null,kind:null};
}
export function exDescriptionState(spec,tree,path,catalog){
 const {node,schema}=goods(spec,tree,path),cc=paperField(spec,tree,path+'/CommodityCode[1]');
 if(cc.ambiguous)throw new Error('Prekės kodas nevienareikšmis.');
 const code=scalar(cc.node,'harmonisedSystemSubheadingCode').trim()+scalar(cc.node,'combinedNomenclatureCode').trim();
 const match=descriptionFormMatch(code,catalog),field=paperField(spec,tree,path+'/descriptionOfGoods[1]');
 if(!field.schema||field.ambiguous)throw new Error('Prekės aprašymas nevienareikšmis.');
 return {path,node,schema,code,match,description:field.value,descriptionSchema:field.schema,number:scalar(node,'goodsItemNumber'),forms:['Vehicle','Gun'].map(kind=>({kind,count:rows(node,kind).length,active:match.kind===kind,max:schema.children.find(n=>n.tag===kind)?.max||0}))};
}
// Browser text measurement is a projection only: it must never shorten XML text.
// The native control reserves the measured width of W, not a fixed character count.
export function projectDescription(text,width,measure,maxLines=3){
 if(typeof text!=='string'||typeof measure!=='function'||!Number.isFinite(width)||width<=0)throw new Error('Netinkamas aprašymo eilutės plotis.');
 const chars=Array.from(text),lines=[];let offset=0,index=0;
 while(index<chars.length&&lines.length<maxLines){
  const start=offset;let line='';
  while(index<chars.length){
   const c=chars[index];
   if(c==='\r'||c==='\n'){offset+=c.length;index++;if(c==='\r'&&chars[index]==='\n'){offset++;index++}break}
   if(line&&measure(line+c+'W')>width)break;
   line+=c;offset+=c.length;index++;
   if(measure(line+'W')>width)break;
  }
  lines.push({text:line,start,end:offset});
 }
 while(lines.length<maxLines)lines.push({text:'',start:offset,end:offset});
 return {lines,overflow:text.slice(offset),visibleEnd:offset};
}
export function descriptionEditState(conditions,path,value=''){
 const parts=path.split('/'),states=[];
 for(let i=1;i<=parts.length;i++)states.push(conditionalFieldState(conditions,parts.slice(0,i).join('/'),value));
 return {disabled:states.some(s=>s.disabled),prohibited:states.some(s=>s.prohibited),reason:[...new Set(states.map(s=>s.reason).filter(Boolean))].join(' ')};
}
function writable(options,path,value){
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 const state=descriptionEditState(options.conditions||[],path,value);
 if(state.prohibited&&value)throw new Error(state.reason||'Šis duomenų elementas deklaracijai netaikomas.');
}
function validateValue(schema,value){
 if(typeof value!=='string')throw new Error('Lauko reikšmė turi būti tekstas.');
 const f=schema.facets||{},length=Array.from(value).length;
 if(f.maxLength&&length>Number(f.maxLength))throw new Error(`${schema.label}: daugiausia ${f.maxLength} ženklų.`);
 if(!value)return; // Incomplete drafts are allowed; submission validation stays separate.
 if(f.length&&length!==Number(f.length))throw new Error(`${schema.label}: turi būti ${f.length} ženklai.`);
 if(f.base==='integer'&&(!/^[+-]?\d+(?![\s\S])/.test(value)||value.replace(/^[+-]?0*/,'').length>Number(f.totalDigits||100)))throw new Error(`${schema.label}: sveikasis skaičius iki ${f.totalDigits} reikšminių skaitmenų.`);
 if((f.pattern||[]).some(pattern=>pattern==='\\S(.|\\r|\\n)*\\S|\\S')&&value.trim()!==value)throw new Error(`${schema.label}: pašalinkite tarpus pradžioje ir pabaigoje.`);
 if(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/.test(value))throw new Error('Tekste yra neleistinų valdymo ženklų.');
}
function setScalar(node,schema,tag,value){
 const field=schema.children.find(s=>s.tag===tag);if(!field||field.children.length||field.system)throw new Error('Nežinomas specialios kortelės laukas.');
 const before=scalar(node,tag);if(before===value)return node;
 validateValue(field,value);
 const existing=rows(node,tag)[0];if(existing)return {...node,children:node.children.map(n=>n===existing?{...n,text:value}:n)};
 const children=[...node.children],order=schema.children.indexOf(field),at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,{tag,text:value,children:[]});return {...node,children};
}
function replaceRows(node,schema,tag,replacements){
 const children=node.children.filter(n=>n.tag!==tag),order=schema.children.findIndex(s=>s.tag===tag),at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,...replacements);return {...node,children};
}
export function applyExDescription(spec,initial,current,path,value,options={}){
 goods(spec,initial,path);if(initial!==current)throw new Error('Deklaracija pasikeitė. Atverkite laukelį iš naujo.');
 const field=paperField(spec,initial,path+'/descriptionOfGoods[1]');if(field.ambiguous||!field.schema)throw new Error('Aprašymo duomenys nevienareikšmiai.');
 if(value===field.value)return current;
 writable(options,path+'/descriptionOfGoods[1]',value);validateValue(options.allowDraftWhitespace?{...field.schema,facets:{...field.schema.facets,pattern:[]}}:field.schema,value);
 return replacePaperNode(spec,current,path+'/descriptionOfGoods[1]',{...(field.node||blankNode(field.schema)),text:value});
}
export function specialistDraft(spec,tree,path,kind,index=0){
 const {node,schema}=goods(spec,tree,path);if(!SPECIALIST_FIELDS[kind])throw new Error('Nežinoma kortelė.');
 const existing=rows(node,kind),group=schema.children.find(s=>s.tag===kind);
 if(!group||existing.length>group.max||!Number.isInteger(index)||index<0||index>existing.length||index>=group.max)throw new Error('Specialios kortelės numeris netinkamas.');
 const selected=existing[index];
 return {kind,index,fields:Object.fromEntries(SPECIALIST_FIELDS[kind].map(([tag])=>[tag,scalar(selected,tag)])),serials:kind==='Gun'?rows(selected,'SerialNumber').map((n,i)=>({sourceIndex:i,number:scalar(n,'number')})):[],remove:false};
}
function identifiers(nodes,label){const used=new Set();for(const node of nodes){const text=scalar(node,'sequenceNumber');if(!/^\d{1,5}$/.test(text)||BigInt(text)===0n||used.has(BigInt(text).toString()))throw new Error(label+': eilių numeriai turi būti teigiami ir nesikartoti. Patikslinkite visus duomenis.');used.add(BigInt(text).toString())}return used}
function nextIdentifier(used){let i=1;while(used.has(String(i)))i++;if(i>99999)throw new Error('Nebėra laisvo eilės numerio.');used.add(String(i));return String(i)}
export function applyExSpecialist(spec,initial,current,path,draft,catalog,options={}){
 if(initial!==current)throw new Error('Deklaracija pasikeitė. Atverkite kortelę iš naujo.');
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 const state=exDescriptionState(spec,initial,path,catalog),{kind,index}=draft,original=specialistDraft(spec,initial,path,kind,index),group=state.schema.children.find(s=>s.tag===kind),existing=rows(state.node,kind),selected=existing[index],groupPath=path+'/'+kind+'['+(index+1)+']';
 if(draft.remove){if(!selected)return current;writable(options,groupPath,'');return replacePaperNode(spec,current,path,replaceRows(state.node,state.schema,kind,existing.filter((_,i)=>i!==index)))}
 if(!selected&&state.match.kind!==kind)throw new Error('Šiam prekės kodui speciali kortelė neparinkta. Esami duomenys paliekami.');
 if(!draft.fields||Object.keys(draft.fields).some(key=>!SPECIALIST_FIELDS[kind].some(([tag])=>tag===key)))throw new Error('Kortelėje yra nepalaikomų laukų.');
 let result=selected||blankNode(group);
 for(const [tag,value] of Object.entries(draft.fields)){
  if(value===original.fields[tag])continue;
  writable(options,groupPath+'/'+tag+'[1]',value);result=setScalar(result,group,tag,value);
 }
 if(kind==='Gun'){
  if(!Array.isArray(draft.serials))throw new Error('Neteisingas serijos numerių sąrašas.');
  const before=rows(selected,'SerialNumber'),serialSchema=group.children.find(s=>s.tag==='SerialNumber');
  if(draft.serials.length>serialSchema.max)throw new Error('Vienoje ginklo kortelėje galima iki '+serialSchema.max+' serijos numerių.');
  const changed=JSON.stringify(original.serials)!==JSON.stringify(draft.serials);
  if(changed){
   const used=identifiers(before,'Serijos numeriai'),seen=new Set(),updated=[];
   for(const row of draft.serials){
    if(!row||typeof row.number!=='string')throw new Error('Netinkama serijos numerio eilutė.');
    if(row.sourceIndex==null){
     if(!row.number)continue;
     writable(options,groupPath+'/SerialNumber',row.number);
     writable(options,groupPath+'/SerialNumber['+(updated.length+1)+']/number[1]',row.number);
     let n=setScalar(blankNode(serialSchema),serialSchema,'sequenceNumber',nextIdentifier(used));n=setScalar(n,serialSchema,'number',row.number);updated.push(n);
    }else{
     if(!Number.isInteger(row.sourceIndex)||row.sourceIndex<0||row.sourceIndex>=before.length||seen.has(row.sourceIndex))throw new Error('Serijos numerio eilutė neatitinka atvertos kortelės.');
     seen.add(row.sourceIndex);const n=before[row.sourceIndex],old=scalar(n,'number');
     if(old!==row.number)writable(options,groupPath+'/SerialNumber['+(row.sourceIndex+1)+']/number[1]',row.number);
     if(row.sourceIndex!==updated.length)writable(options,groupPath+'/SerialNumber['+(updated.length+1)+']/number[1]',row.number);
     updated.push(setScalar(n,serialSchema,'number',row.number));
    }
   }
   // An explicit removal affects this selected gun only, never another Gun row.
   result=replaceRows(result,group,'SerialNumber',updated);
  }
 }
 if(selected&&JSON.stringify(result)===JSON.stringify(selected))return current;
 if(!selected){
  const hasData=SPECIALIST_FIELDS[kind].some(([tag])=>scalar(result,tag))||rows(result,'SerialNumber').some(n=>scalar(n,'number'));
  if(!hasData)return current;
  writable(options,groupPath,'1');
  if(kind==='Gun')result=setScalar(result,group,'sequenceNumber',nextIdentifier(identifiers(existing,'Ginklai')));
 }
 const next=[...existing];if(selected)next[index]=result;else next.push(result);
 return replacePaperNode(spec,current,path,replaceRows(state.node,state.schema,kind,next));
}
