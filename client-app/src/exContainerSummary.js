import {paperField} from './paperBlankModel.js';
import {exContainerState} from './exContainers.js';

const CONSIGNMENT='Declaration/GoodsShipment[1]/Consignment[1]';
const SHIPMENT='Declaration/GoodsShipment[1]';
const PREFIX='Kont.Nr.:';
const VARIOUS=PREFIX+'ĮVAIRŪS';
const children=(node,tag)=>(node?.children||[]).filter(n=>n.tag===tag);
function scalar(node,tag){
 const rows=children(node,tag);
 if(rows.length>1||rows.some(n=>typeof n.text!=='string'||!Array.isArray(n.children)||n.children.length))throw new Error('Konteinerių santrauka: nevienareikšmis '+tag+' laukas. Patikslinkite duomenis.');
 return rows[0]?.text||'';
}
function positiveNumber(text,label){
 const match=typeof text==='string'&&/^[0-9]{1,5}$/.exec(text);
 if(!match||match[0]!==text||BigInt(text)===0n)throw new Error('Konteinerių santrauka: netinkamas '+label+'. Patikslinkite numerius.');
 return BigInt(text).toString();
}
const marks=()=>({mode:'marks',lines:['',''],fullText:'',numbers:[],overflow:false,indicatorMismatch:false});

// Mirrors native Mode1's original -> words/punctuation -> UTF-16 characters
// attempts, using actual web measurements rather than claiming native DPI parity.
export function fitExContainerSummary(fullText,{measureText,widths=[365,430]}={}){
 if(typeof fullText!=='string'||/[\r\n\t\u0000-\u001f\u007f]/.test(fullText))throw new Error('Konteinerių santraukos tekstas netinkamas.');
 if(typeof measureText!=='function'||!Array.isArray(widths)||widths.length!==2||widths.some(w=>!Number.isFinite(w)||w<=0))throw new Error('Konteinerių santraukai reikia abiejų eilučių teksto matavimo.');
 const fits=(text,line)=>{
  const width=measureText(text,line);
  if(!Number.isFinite(width)||width<0)throw new Error('Konteinerių santraukos teksto matavimas nepavyko.');
  return width<=widths[line];
 };
 if(fits(fullText,0))return {lines:[fullText,''],overflow:false};
 function split(parts){
  let at=0;const lines=[];
  for(let line=0;line<2;line++){
   let text='';
   while(at<parts.length&&fits(text+parts[at],line)){text+=parts[at++];}
   lines.push(text);
  }
  return at===parts.length?lines:null;
 }
 // .NET \w includes Unicode letters, nonspacing marks, decimal digits and
 // connector punctuation. Captured delimiters are retained, never normalized.
 const byWords=split(fullText.split(/([^\p{L}\p{Mn}\p{Nd}\p{Pc}]+)/u));
 if(byWords)return {lines:byWords,overflow:false};
 const byChars=split(fullText.split(''));
 return byChars?{lines:byChars,overflow:false}:{lines:[VARIOUS,''],overflow:true};
}

// Read-only projection of the canonical EX equipment association. There is no
// paper_data write, D311SAR flag, shippingMarks fallback or container mutation.
export function exContainerSummary(spec,tree,goodsPath,options={}){
 const pathMatch=typeof goodsPath==='string'&&/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9][0-9]*\]$/.exec(goodsPath);
 if(spec?.id!=='ex-ie515-3.10'||!pathMatch||pathMatch[0]!==goodsPath)throw new Error('Pasirinkite EX prekės įrašą.');
 const goods=paperField(spec,tree,goodsPath),shipment=paperField(spec,tree,SHIPMENT),consignment=paperField(spec,tree,CONSIGNMENT);
 if(!goods.node||goods.ambiguous||!shipment.node||shipment.ambiguous||consignment.ambiguous||!consignment.schema)throw new Error('Prekės arba konteinerių duomenys nevienareikšmiai.');
 const equipment=children(consignment.node,'TransportEquipment');
 const sourceNumbers=equipment.map(node=>scalar(node,'containerIdentificationNumber'));
 const hasNumbers=sourceNumbers.some(number=>number.trim()!=='');
 // A new draft may have no goods number yet. No association is needed until an
 // actual container exists; seal-only equipment does not replace shipping marks.
 if(!hasNumbers)return marks();
 if(sourceNumbers.some(number=>number.trim()!==''&&/[\r\n\t\u0000-\u001f\u007f]/.test(number)))throw new Error('Konteinerio numeryje yra valdymo ženklų. Patikslinkite konteinerių sąrašą.');
 const goodsNumbers=children(shipment.node,'GoodsItem').map(node=>positiveNumber(scalar(node,'goodsItemNumber'),'32 prekės numeris'));
 const knownGoods=new Set(goodsNumbers);
 for(const node of equipment){
  positiveNumber(scalar(node,'sequenceNumber'),'transporto įrangos eilės numeris');
  for(const ref of children(node,'GoodsReference')){
   positiveNumber(scalar(ref,'sequenceNumber'),'prekės nuorodos eilės numeris');
   if(!knownGoods.has(positiveNumber(scalar(ref,'goodsItemNumber'),'prekės nuoroda')))throw new Error('Konteinerio nuoroda nurodo neegzistuojančią prekę. Patikslinkite duomenis.');
  }
 }
 const state=exContainerState(spec,tree,goodsPath);
 // Native EX import appends no-reference (all-goods) rows before explicit rows.
 // Stable partitions preserve source order and duplicate container numbers.
 const ordered=[...state.rows.filter(r=>r.implicit),...state.rows.filter(r=>!r.implicit)];
 const numbers=ordered.map(row=>row.number.trim()).filter(Boolean);
 if(!numbers.length)return marks();
 if(numbers.some(number=>/[\r\n\t\u0000-\u001f\u007f]/.test(number)))throw new Error('Konteinerio numeryje yra valdymo ženklų. Patikslinkite konteinerių sąrašą.');
 const fullText=PREFIX+numbers.join(','),display=fitExContainerSummary(fullText,options);
 return {mode:'containers',...display,fullText,numbers,indicatorMismatch:scalar(consignment.node,'containerIndicator')!=='1'};
}
