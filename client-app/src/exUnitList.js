import {normalizeExUnitCode,normalizeExUnitQuantity} from './exUnitModel.js';

export const EX_UNIT_COLUMNS=Object.freeze([
 Object.freeze({key:'title',label:'',width:150}),
 Object.freeze({key:'quantity',label:'Kiekis',width:150}),
 Object.freeze({key:'unit',label:'Mato vnt.',width:70}),
]);

// Descriptor dimensions are logical units. ExNativeDialog takes reference
// pixels at 125%. No unit-list override was found in user 51 ListWidth/Height.
export function exUnitListGeometry({savedWidth=0,savedHeight=0}={}){
 const valid=value=>Number.isFinite(value)&&value>0?value:0;
 const width=Math.max(valid(savedWidth)||EX_UNIT_COLUMNS.reduce((sum,column)=>sum+column.width+4,25),300);
 const height=Math.max(valid(savedHeight),400);
 return {width:width*1.25,height:height*1.25,columns:EX_UNIT_COLUMNS.map(column=>column.width*1.25)};
}

export function unitRowViews(rows,states,{showInactive=false,readOnly=false}={}){
 const visible=[],inactive=[];
 rows.forEach((row,index)=>{
  const state=row._main?states[row._main]||{editable:false,reason:'Nežinoma pagrindinė eilutė.'}:{editable:true,reason:''};
  const view={row,index,editable:Boolean(state.editable&&!readOnly),reason:state.reason||'',
   hasValue:Boolean(String(row.quantity??'').trim()||String(row.unit??'').trim()),inactive:Boolean(row._main&&!state.editable)};
  if(view.inactive)inactive.push(view);
  if(!view.inactive||showInactive)visible.push(view);
 });
 return {visible,inactive};
}

export function firstUnitColumn(row){return row?._main?1:0}

export function applyUnitCell(row,key,value,{editable=true}={}){
 if(!editable)throw new Error('Ši matavimo vienetų eilutė neaktyvi.');
 if(!['title','quantity','unit'].includes(key))throw new Error('Nežinomas vienetų stulpelis.');
 if(row._main&&key==='title')throw new Error('Pagrindinio laukelio žymos pakeisti negalima.');
 if(typeof value!=='string')throw new Error('Įveskite tekstinę reikšmę.');
 if(key==='title'&&value.length>200)throw new Error('Aprašymas negali viršyti 200 ženklų.');
 const text=key==='quantity'?normalizeExUnitQuantity(value,{positive:row._main==='41',label:row.title||'Kiekis'}):key==='unit'?normalizeExUnitCode(value):value;
 return {...row,[key]:text};
}

export function removeUnitRow(rows,index,{readOnly=false}={}){
 if(readOnly)throw new Error('Sąrašą leidžiama tik peržiūrėti.');
 if(!Number.isInteger(index)||!rows[index]||rows[index]._main)throw new Error('Pagrindinių 41 ir 31.3 eilučių pašalinti negalima.');
 return rows.filter((_,i)=>i!==index);
}

// Movement follows visible rows, whose indexes still refer to the full draft.
// Inactive/main-label cells cannot become editing targets; hidden data stays.
export function nextUnitCell(views,rowIndex,column,{backwards=false}={}){
 const cells=views.flatMap(view=>view.editable?EX_UNIT_COLUMNS.map((_,i)=>i).filter(i=>i>=firstUnitColumn(view.row)).map(i=>({rowIndex:view.index,column:i})):[]);
 const current=cells.findIndex(cell=>cell.rowIndex===rowIndex&&cell.column===column);
 if(current<0)return null;
 return cells[current+(backwards?-1:1)]||null;
}

export function unitListKey({key,index=0,count=0,column=0,editing=false,canEdit=false,canAdd=false,canRemove=false,ctrlKey=false,metaKey=false}){
 if((ctrlKey||metaKey)&&key==='Enter')return {action:'apply'};
 if(editing){
  if(key==='Escape')return {action:'cancelCell'};
  if(key==='Enter'||key==='Tab')return {action:'commitNext'};
  if(key==='F3')return {action:'chooseUnit'};
  return null;
 }
 if(['ArrowUp','ArrowDown','Home','End'].includes(key)&&count){
  const next=key==='Home'?0:key==='End'?count-1:index+(key==='ArrowDown'?1:-1);
  return {action:'select',index:Math.max(0,Math.min(count-1,next))};
 }
 if((key==='ArrowLeft'||key==='ArrowRight')&&count)return {action:'column',column:Math.max(0,Math.min(2,column+(key==='ArrowRight'?1:-1)))};
 if((key==='Insert'||key==='+')&&canAdd)return {action:'add'};
 if(key==='Delete'&&canRemove)return {action:'remove'};
 if((key==='Enter'||key==='F2')&&canEdit)return {action:'edit'};
 if(key==='F3'&&canEdit)return {action:'chooseUnit'};
 return null;
}
