const rows=(node,tag)=>Array.isArray(node?.children)?node.children.filter(n=>n?.tag===tag):[];
const one=(node,tag,required=true)=>{const found=rows(node,tag);if(found.length>1||(required&&found.length!==1))throw Error('Netinkamas arba dviprasmis laukas: '+tag+'.');return found[0]||null};
const text=(node,label)=>{if(!node||typeof node.text!=='string'||!Array.isArray(node.children)||node.children.length)throw Error('Netinkamas laukas: '+label+'.');return node.text};
export function validFxDate(value){
 if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)||value<'1900-01-01'||value>'9999-12-31')return false;
 const parsed=new Date(value+'T00:00:00Z');return !Number.isNaN(parsed.valueOf())&&parsed.toISOString().slice(0,10)===value;
}
function profile(spec){
 if(spec?.id!=='ex-ie515-3.10'||spec.mode!=='new_declaration'||spec.tree?.tag!=='Declaration')throw Error('Šiam blankui kurso pritaikymas nepalaikomas.');
 const field=one(spec.tree,'exchangeRate'),currency=one(spec.tree,'invoiceCurrency'),f=field.facets;
 if(field.de!=='14 09 000 000'||field.path!=='IE515.Declaration.exchangeRate'||field.max!==1||field.children?.length||currency.max!==1||!f||f.base!=='decimal'||Number(f.totalDigits)!==12||Number(f.fractionDigits)!==5||String(f.minExclusive)!=='0')throw Error('Pakeistas valiutos kurso profilis.');
 return field;
}
export function invoiceCurrency(tree){
 try{if(tree?.tag!=='Declaration'||!Array.isArray(tree.children))throw Error();const value=text(one(tree,'invoiceCurrency'),'sąskaitos valiuta');return /^[A-Z]{3}$/.test(value)?value:null}catch{return null}
}
function prepare(tree,spec,response,{readOnly=false,busy=false,on=null}={}){
 if(readOnly||busy)throw Error('Peržiūros režime arba vykstant kitam veiksmui kurso pritaikyti negalima.');
 const target=profile(spec);const currency=invoiceCurrency(tree);if(!currency)throw Error('Pirmiausia nurodykite vieną sąskaitos valiutą.');
 if(response?.available!==true||response.currency!==currency||response.quote_direction!=='FOREIGN_CURRENCY_UNITS_PER_EUR')throw Error(response?.notice||'Tinkamas valiutos kursas nepatvirtintas.');
 if(!validFxDate(response.server_date)||!validFxDate(response.on)||!validFxDate(response.valid_from)||!validFxDate(response.valid_to)||response.valid_from>response.on||response.valid_to<response.on||(on!==null&&on!==response.on))throw Error('Kurso data arba galiojimo intervalas nepatvirtintas.');
 const identity=currency==='EUR'&&response.rate==='1'&&response.source?.rule==='EUR=1 identity'&&response.source.url===null&&response.source.sha256===null;
 const official=/^https:\/\/(?:www\.)?lrmuitine\.lt\//.test(response.source?.url||'')&&/^[a-f0-9]{64}$/.test(response.source?.sha256||'');
 if(typeof response.checked_at!=='string'||!Number.isFinite(Date.parse(response.checked_at))||typeof response.version!=='string'||!response.version||response.version.length>200||!(official||identity))throw Error('Kurso patikros arba šaltinio kilmė nepatvirtinta.');
 const rate=response.rate;if(typeof rate!=='string'||!/^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(rate))throw Error('Netinkamas kurso formatas.');
 const [whole,fraction='']=rate.split('.');if(fraction.length>5||whole.replace(/^0+/,'').length+fraction.length>12||BigInt(whole+fraction)===0n)throw Error('Kursas neatitinka šio blanko tikslumo ribų.');
 // EX v3.10 R726LT (vol. III p.447), LT 1BE-33 §16.4.5:
 // DE14 09 is a rate agreed in advance by contract, not the official valuation rate.
 // Keep the existing official reference read, but fail before any proposal/mutation.
 if(target.de==='14 09 000 000'&&(official||identity))throw Error('Oficialus muitinės vertės perskaičiavimo kursas nėra sutartyje iš anksto nustatytas kursas. Jo į šį lauką įrašyti negalima. Įvestos reikšmės nepakeistos.');
 const oldNode=one(tree,'exchangeRate',false),old=oldNode?text(oldNode,'valiutos kursas'):'';
 return {ok:true,beforeTree:tree,treeSignature:JSON.stringify(tree),schemaSignature:JSON.stringify(spec.tree),response:structuredClone(response),on:response.on,currency,from:old,to:rate,requiresConfirmation:old!==''&&old!==rate};
}
export function prepareExchangeRate(tree,spec,response,options={}){try{return prepare(tree,spec,response,options)}catch(error){return {ok:false,error:error.message,beforeTree:tree}}}
export function applyExchangeRate(tree,spec,proposal,{readOnly=false,busy=false,confirmed=false}={}){
 try{
  if(!proposal?.ok||proposal.beforeTree!==tree||proposal.treeSignature!==JSON.stringify(tree)||proposal.schemaSignature!==JSON.stringify(spec?.tree))throw Error('Blankas arba profilis pasikeitė. Gaukite kursą iš naujo.');
  const current=prepare(tree,spec,proposal.response,{readOnly,busy,on:proposal.on});
  if(current.currency!==proposal.currency||current.from!==proposal.from||current.to!==proposal.to||current.requiresConfirmation!==proposal.requiresConfirmation)throw Error('Kurso pritaikymo sąlygos pasikeitė.');
  if(current.requiresConfirmation&&!confirmed)throw Error('Įrašyto kurso pakeitimą reikia patvirtinti.');
  if(current.from===current.to)return {ok:true,changed:false,tree};
  const children=[...tree.children],old=one(tree,'exchangeRate',false),value={tag:'exchangeRate',text:current.to,children:[]};
  if(old)children[children.indexOf(old)]={...old,text:current.to};
  else{const order=spec.tree.children.findIndex(n=>n.tag==='exchangeRate');let index=children.findIndex(n=>spec.tree.children.findIndex(s=>s.tag===n.tag)>order);if(index<0)index=children.length;children.splice(index,0,value)}
  return {ok:true,changed:true,tree:{...tree,children},reason:'Valiutos kursas iš žinyno: '+current.currency+', '+current.on+', '+current.response.version};
 }catch(error){return {ok:false,changed:false,tree,error:error.message}}
}
