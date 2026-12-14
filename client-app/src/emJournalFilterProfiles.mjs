import {copyColumns} from './emJournalColumns.mjs';
import {validatePrintSettings} from './emJournalPrint.mjs';
export const defaultFilters=()=>({q:'',status:'',date_from:'',date_to:'',sort:'last_message_at',direction:'desc',reading:'all'});
export const defaultSettings=()=>({show_count:true,unique_records:false,max_records:50,record_window:'first',private:true});
const fail=()=>{throw new Error('Nepavyko patikrinti filtrų profilių.');};
const keys=(v,wanted)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).sort().join(',')===wanted.split(',').sort().join(',');
export function validateSettings(v){
 if((!keys(v,'show_count,unique_records,max_records,record_window,private')&&!keys(v,'show_count,unique_records,max_records,record_window,private,print_settings'))||typeof v.show_count!=='boolean'||typeof v.unique_records!=='boolean'||
 !Number.isInteger(v.max_records)||v.max_records<1||v.max_records>100||!['first','last'].includes(v.record_window)||v.private!==true)fail();
 return {...v,...(v.print_settings!==undefined?{print_settings:validatePrintSettings(v.print_settings)}:{})};
}
export function validateFilters(v){
 if(!keys(v,'q,status,date_from,date_to,sort,direction,reading')||typeof v.q!=='string'||v.q.length>200||/[\x00-\x1f]/.test(v.q)||
  !['','draft','validated','frozen','submitted','accepted','rejected','closed'].includes(v.status)||
  !['created_at','updated_at','lrn','mrn','last_message_at'].includes(v.sort)||!['asc','desc'].includes(v.direction)||!['all','unread','read'].includes(v.reading))fail();
 for(const value of [v.date_from,v.date_to])if(typeof value!=='string'||(value!==''&&(!/^\d{4}-\d{2}-\d{2}$/.test(value)||!Number.isFinite(Date.parse(value))||new Date(value).toISOString().slice(0,10)!==value)))fail();
 if(v.date_from&&v.date_to&&v.date_from>v.date_to)fail();
 return {...v};
}
export const sameFilters=(a,b)=>JSON.stringify(validateFilters(a),Object.keys(defaultFilters()).sort())===JSON.stringify(validateFilters(b),Object.keys(defaultFilters()).sort());
export function readFilterProfiles(v,session){
 if(!keys(v,'format,revision,profiles,active_profile_id,client_id,actor_user_id')||v.format!=='em_journal_filters_v1'||
  v.client_id!==session.client_id||v.actor_user_id!==session.id||!Number.isSafeInteger(v.revision)||v.revision<0||v.revision>2147483647||!Array.isArray(v.profiles)||v.profiles.length>20)fail();
 const ids=new Set(),names=new Set();
 for(const p of v.profiles){
  if((!keys(p,'id,name,filters')&&!keys(p,'id,name,filters,settings,columns'))||typeof p.id!=='string'||!/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(p.id)||
   typeof p.name!=='string'||!p.name.length||p.name.length>80||p.name.trim()!==p.name||/[\x00-\x1f]/.test(p.name)||ids.has(p.id)||names.has(p.name.toLowerCase()))fail();
  ids.add(p.id);names.add(p.name.toLowerCase());validateFilters(p.filters);
  if(p.settings!==undefined)validateSettings(p.settings);
  if(p.columns!==undefined&&p.columns!==null)copyColumns(p.columns);
 }
 if(v.active_profile_id!==null&&!ids.has(v.active_profile_id))fail();
 if(v.revision===0&&(v.profiles.length||v.active_profile_id!==null))fail();
 return {...v,profiles:v.profiles.map(p=>({...p,filters:{...p.filters},settings:validateSettings(p.settings||defaultSettings()),columns:p.columns?copyColumns(p.columns):null}))};
}
export const activeFilters=doc=>doc.profiles.find(p=>p.id===doc.active_profile_id)?.filters||defaultFilters();
export const activeSettings=doc=>doc.profiles.find(p=>p.id===doc.active_profile_id)?.settings||defaultSettings();
