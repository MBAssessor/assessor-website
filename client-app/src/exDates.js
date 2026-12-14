import {paperField} from './paperBlankModel.js';
import {setLocalValue} from './exPaperData.js';

export const EX_DATE_KEYS=['principal_date','signature_date'];
export function monthDays(year,month){return [31,year%4===0&&(year%100!==0||year%400===0)?29:28,31,30,31,30,31,31,30,31,30,31][month-1]}
export function parseExDate(value){
 if(value==='')return null;
 const match=typeof value==='string'&&/^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
 if(!match)throw new Error('Įrašykite datą YYYY-MM-DD arba palikite tuščią.');
 const year=Number(match[1]),month=Number(match[2]),day=Number(match[3]);
 if(year<1||month<1||month>12||day<1||day>monthDays(year,month))throw new Error('Tokios kalendorinės datos nėra. Patikslinkite metus, mėnesį ir dieną.');
 return {year,month,day};
}
export function dateText({year,month,day}){return `${String(year).padStart(4,'0')}-${String(month).padStart(2,'0')}-${String(day).padStart(2,'0')}`}
export function localDateToday(now=new Date()){
 if(!(now instanceof Date)||!Number.isFinite(now.getTime()))throw new Error('Nepavyko nustatyti šiandienos datos.');
 const text=dateText({year:now.getFullYear(),month:now.getMonth()+1,day:now.getDate()});parseExDate(text);return text;
}
function utcDate(value){const p=parseExDate(value);if(!p)throw new Error('Pasirinkite kalendoriaus datą.');const date=new Date(0);date.setUTCFullYear(p.year,p.month-1,p.day);date.setUTCHours(0,0,0,0);return date}
export function shiftDate(value,days){const date=utcDate(value);date.setUTCDate(date.getUTCDate()+days);const year=date.getUTCFullYear();if(year<1||year>9999)return value;return dateText({year,month:date.getUTCMonth()+1,day:date.getUTCDate()})}
export function shiftMonth(value,months){const p=parseExDate(value),n=(p.year-1)*12+p.month-1+months;if(n<0||n>=9999*12)return value;const year=Math.floor(n/12)+1,month=n%12+1;return dateText({year,month,day:Math.min(p.day,monthDays(year,month))})}
export function calendarDays(value){
 const p=parseExDate(value),first=dateText({...p,day:1}),offset=(utcDate(first).getUTCDay()+6)%7;
 return Array.from({length:42},(_,i)=>{const date=utcDate(first);date.setUTCDate(1+i-offset);const year=date.getUTCFullYear();return year<1||year>9999?null:dateText({year,month:date.getUTCMonth()+1,day:date.getUTCDate()})});
}
export function exDateContextProblem(opened,current,key){
 if(!EX_DATE_KEYS.includes(key)||current.spec?.id!=='ex-ie515-3.10'||current.tree?.tag!=='Declaration')return 'Datos laukas nepasiekiamas šiame blanke.';
 if(current.readOnly||!paperField(current.spec,current.tree,'Declaration').node)return 'Ši deklaracija skirta tik peržiūrai.';
 // These two local paper values have no canonical field-condition mapping.
 // Background XML-condition results must not invalidate an unchanged calendar.
 if(opened.spec!==current.spec||opened.tree!==current.tree||['recordId','clientId','userId'].some(k=>opened[k]!==current[k]))return 'Deklaracija pasikeitė. Atverkite datą iš naujo.';
 return '';
}
export function commitExDate(opened,current,key,value){
 const problem=exDateContextProblem(opened,current,key);if(problem)throw new Error(problem);
 parseExDate(value);
 if((current.tree.paper_data?.values?.[key]??'')===value)return current.tree;
 return setLocalValue(current.spec,current.tree,'Declaration',key,value);
}
// Call only in the new blank branch. Copies, imports and opened drafts bypass it.
export function initializeNewExDates(spec,tree,now=new Date()){
 if(spec.id!=='ex-ie515-3.10'||Object.hasOwn(tree.paper_data?.values||{},'signature_date'))return tree;
 return setLocalValue(spec,tree,'Declaration','signature_date',localDateToday(now));
}
