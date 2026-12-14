import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';
import {commitSupplementDraft} from './supplementLayout.js';
import {conditionalFieldState} from './bdTypeModel.js';

export const additionalProcedureSlots=[['national','Nacionalinis procedūros požymis:'],['community1','Bendrijos procedūros požymis 1:'],['community2','Bendrijos procedūros požymis 2:']];
const scalar=(node,tag)=>node?.children?.find(n=>n.tag===tag)?.text||'';
const inDate=(row,date)=>row.validfrom.slice(0,10)<=date&&row.validto.slice(0,10)>=date;
function validDate(date){
 if(typeof date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(date)||Number.isNaN(Date.parse(date+'T12:00:00Z'))||new Date(date+'T12:00:00Z').toISOString().slice(0,10)!==date)throw new Error('Papildomų procedūrų atrankai reikia galiojančios datos.');
 return date;
}
export function additionalProcedureDate(spec,tree,today){
 const date=paperField(spec,tree,'Declaration/GoodsShipment[1]/dateOfAcceptance[1]').value;
 const selected=date?date.slice(0,10):today;
 return validDate(selected);
}
export function additionalProcedureChoices(catalog,requested,previous,date,national){
 validDate(date);
 if(!/^\d{2}$/.test(requested)||!/^\d{2}$/.test(previous))return [];
 const allowed=new Set(catalog.relations.filter(r=>r.requested===requested&&r.previous===previous&&inDate(r,date)).map(r=>r.code));
 const unique=new Map();
 for(const row of catalog.codes)if(Boolean(row.national)===national&&allowed.has(row.code)&&inDate(row,date))unique.set(row.code,row);
 return [...unique.values()].sort((a,b)=>a.code.localeCompare(b.code));
}
function inspectRow(schema,row){
 if(row?.tag!==schema.tag||!Array.isArray(row.children)||typeof row.text!=='string')throw new Error('Netinkama papildomos procedūros duomenų struktūra.');
 for(const child of row.children){
  const field=schema.children.find(f=>f.tag===child.tag);
  if(!field||!Array.isArray(child.children)||child.children.length||typeof child.text!=='string'||row.children.filter(n=>n.tag===child.tag).length>field.max)throw new Error('Papildomos procedūros struktūra nevienareikšmė. Atverkite visus duomenis.');
 }
}
export function additionalProcedureState(spec,tree,path,catalog,date){
 if(spec.id!=='ex-ie515-3.10')throw new Error('Ši sąsaja skirta EX / IE515 blankui.');
 const goods=paperField(spec,tree,path),field=paperField(spec,tree,path+'/AdditionalProcedure');
 if(!goods.node||goods.ambiguous||!field.schema||field.ambiguous)throw new Error('Nepasiekiami pasirinktos prekės papildomų procedūrų duomenys.');
 const rows=goods.node.children.filter(n=>n.tag==='AdditionalProcedure');
 if(rows.length>field.schema.max)throw new Error('Viršytas papildomų procedūrų skaičius. Atverkite visus duomenis.');
 rows.forEach(row=>inspectRow(field.schema,row));
 const procedure=paperField(spec,tree,path+'/Procedure[1]');
 if(procedure.ambiguous||['requestedProcedure','previousProcedure'].some(tag=>paperField(spec,tree,path+'/Procedure[1]/'+tag+'[1]').ambiguous))throw new Error('Prekės procedūra nevienareikšmė.');
 const requested=scalar(procedure.node,'requestedProcedure'),previous=scalar(procedure.node,'previousProcedure');
 const choices={national:additionalProcedureChoices(catalog,requested,previous,date,true),community:additionalProcedureChoices(catalog,requested,previous,date,false)};
 const slots={national:'',community1:'',community2:''},indexes={national:null,community1:null,community2:null},extras=[],warnings=[];
 rows.forEach((row,index)=>{
  const code=scalar(row,'additionalProcedure'),known=catalog.codes.filter(r=>r.code===code),national=known.length&&known.every(r=>Boolean(r.national)===Boolean(known[0].national))?Boolean(known[0].national):null;
  const slot=national===null?null:national?'national':indexes.community1===null?'community1':'community2';
  const available=national===null?false:choices[national?'national':'community'].some(r=>r.code===code);
  if(!available)warnings.push({index,code,reason:national===null?'Kodo žinyno kopijoje nėra.':'Šiai procedūrai arba pasirinktai datai kodas žinyno kopijoje nenumatytas.'});
  if(slot&&indexes[slot]===null){slots[slot]=code;indexes[slot]=index}
  else extras.push({index,code,national,sequence:scalar(row,'sequenceNumber')});
 });
 return {schema:field.schema,goods:goods.node,rows,requested,previous,choices,slots,indexes,extras,warnings,date,summary:slots.community1||slots.community2||slots.national||extras[0]?.code||''};
}
function withScalar(schema,node,tag,value){
 const child=node.children.find(n=>n.tag===tag);
 if(child)return {...node,children:node.children.map(n=>n===child?{...n,text:value}:n)};
 const order=schema.children.findIndex(n=>n.tag===tag),children=[...node.children],at=children.findIndex(n=>schema.children.findIndex(f=>f.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,{tag,text:value,children:[]});return {...node,children};
}
export function additionalProcedureEditable(conditions,path,index,value){
 const paths=[path+'/AdditionalProcedure',path+'/AdditionalProcedure['+((index??0)+1)+']',path+'/AdditionalProcedure['+((index??0)+1)+']/additionalProcedure[1]'];
 const states=paths.map(p=>conditionalFieldState(conditions,p,value));
 return {disabled:states.some(s=>s.disabled),prohibited:states.some(s=>s.prohibited),reason:states.map(s=>s.reason).filter(Boolean).join(' ')};
}
export function applyAdditionalProcedures(spec,initial,current,path,slots,catalog,date,{readOnly=false,reviewed=false,conditions=[]}={}){
 if(readOnly)throw new Error('Deklaracija atverta tik peržiūrai.');
 // Reject stale drafts before constructing any replacement tree.
 commitSupplementDraft(initial,current,initial);
 const state=additionalProcedureState(spec,initial,path,catalog,date);
 if((state.extras.length||state.warnings.length)&&!reviewed)throw new Error('Peržiūrėkite papildomus ir neatpažintus kodus bei patvirtinkite jų išsaugojimą.');
 const values={};
 for(const [slot] of additionalProcedureSlots){
  if(typeof slots[slot]!=='string')throw new Error('Papildomos procedūros kodas turi būti tekstas.');
  const value=slots[slot].trim().toUpperCase();values[slot]=value;
  if(value!==state.slots[slot]){
   const condition=additionalProcedureEditable(conditions,path,state.indexes[slot],state.slots[slot]);
   if(condition.disabled||condition.prohibited&&value)throw new Error(condition.reason||'Papildomas procedūros požymis šiuo metu neaktyvus.');
  }
  if(value&&value!==state.slots[slot]&&!state.choices[slot==='national'?'national':'community'].some(r=>r.code===value))throw new Error('Kodas '+value+' nenumatytas '+state.requested+'/'+state.previous+' procedūrai ir '+date+' datai šioje žinyno kopijoje.');
 }
 const changed=additionalProcedureSlots.some(([slot])=>values[slot]!==state.slots[slot]);
 if(!changed)return current;
 // Existing imported rows retain their order, sequence and extra metadata.
 // New native rows are appended in the installed converter's C1/C2/N order.
 const replacements=new Map(additionalProcedureSlots.filter(([slot])=>state.indexes[slot]!==null).map(([slot])=>[state.indexes[slot],values[slot]]));
 const rows=state.rows.flatMap((row,index)=>!replacements.has(index)?[row]:replacements.get(index)?[withScalar(state.schema,row,'additionalProcedure',replacements.get(index))]:[]);
 const used=new Set(state.rows.map(r=>scalar(r,'sequenceNumber')).filter(v=>/^\d+$/.test(v)).map(v=>BigInt(v).toString()));
 for(const slot of ['community1','community2','national'])if(state.indexes[slot]===null&&values[slot]){
  let sequence=1;while(used.has(String(sequence)))sequence++;
  if(sequence>99999)throw new Error('Nepavyko skirti naujo eilutės numerio.');
  used.add(String(sequence));let row=blankNode(state.schema);row=withScalar(state.schema,row,'sequenceNumber',String(sequence));row=withScalar(state.schema,row,'additionalProcedure',values[slot]);rows.push(row);
 }
 if(rows.length>state.schema.max)throw new Error('Viršytas papildomų procedūrų skaičius.');
 const beforeCounts=new Map(),afterCounts=new Map();
 for(const row of state.rows){const code=scalar(row,'additionalProcedure');beforeCounts.set(code,(beforeCounts.get(code)||0)+1)}
 for(const row of rows){const code=scalar(row,'additionalProcedure');afterCounts.set(code,(afterCounts.get(code)||0)+1)}
 for(const [code,count] of afterCounts)if(count>1&&count>(beforeCounts.get(code)||1))throw new Error('Kodas '+code+' jau įrašytas papildomų procedūrų sąraše.');
 const children=state.goods.children.filter(n=>n.tag!=='AdditionalProcedure'),goodsSchema=paperField(spec,initial,path).schema,order=goodsSchema.children.indexOf(state.schema),at=children.findIndex(n=>goodsSchema.children.findIndex(f=>f.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,...rows);
 return commitSupplementDraft(initial,current,replacePaperNode(spec,initial,path,{...state.goods,children}));
}
