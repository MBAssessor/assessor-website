import React,{createContext,useContext,useEffect,useId,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {useAuth} from './auth';
import {calendarDays,commitExDate,dateText,exDateContextProblem,localDateToday,monthDays,parseExDate,shiftDate,shiftMonth} from './exDates';
import './ExDateField.css';

const months=['Sausis','Vasaris','Kovas','Balandis','Gegužė','Birželis','Liepa','Rugpjūtis','Rugsėjis','Spalis','Lapkritis','Gruodis'];
export const ExDateDraftContext=createContext(null);
function validOrToday(value){try{if(parseExDate(value))return value}catch{}return localDateToday()}
function Calendar({label,opened,current,dateKey,initial,anchor,onApply,onClose}){
 const [active,setActive]=useState(()=>validOrToday(initial)),[error,setError]=useState(''),grid=useRef(null),p=parseExDate(active),today=localDateToday(),problem=exDateContextProblem(opened,current,dateKey);
 const [yearText,setYearText]=useState(String(p.year));
 useEffect(()=>setYearText(String(p.year)),[p.year]);
 useEffect(()=>{const dialog=grid.current?.closest('dialog');if(!dialog)return;const place=()=>{const box=dialog.getBoundingClientRect();dialog.style.margin='0';dialog.style.left=Math.max(4,Math.min(anchor.left,document.documentElement.clientWidth-box.width-4))+'px';dialog.style.top=Math.max(4,Math.min(anchor.bottom+2,document.documentElement.clientHeight-box.height-4))+'px'};place();window.addEventListener('resize',place);return()=>window.removeEventListener('resize',place)},[anchor]);
 useEffect(()=>{grid.current?.querySelector('[tabindex="0"]')?.focus()},[]);
 const move=(value,focus=true)=>{setActive(value);if(focus)requestAnimationFrame(()=>grid.current?.querySelector(`[data-date="${value}"]`)?.focus())};
 const apply=value=>{try{onApply(commitExDate(opened,current,dateKey,value));onClose()}catch(e){setError(e.message)}};
 const key=e=>{let next;switch(e.key){case 'ArrowLeft':next=shiftDate(active,-1);break;case 'ArrowRight':next=shiftDate(active,1);break;case 'ArrowUp':next=shiftDate(active,-7);break;case 'ArrowDown':next=shiftDate(active,7);break;case 'Home':next=dateText({...p,day:1});break;case 'End':next=dateText({...p,day:monthDays(p.year,p.month)});break;case 'PageUp':next=shiftMonth(active,e.ctrlKey?-12:-1);break;case 'PageDown':next=shiftMonth(active,e.ctrlKey?12:1);break;default:return}e.preventDefault();e.stopPropagation();move(next)};
 const yearChange=()=>{const year=Number(yearText);if(!/^\d{1,4}$/.test(yearText)||year<1||year>9999){setYearText(String(p.year));return}move(dateText({year,month:p.month,day:Math.min(p.day,monthDays(year,p.month))}),false)};
 return <FieldDialog portal title={label+' · kalendorius'} className="ex-date-calendar" onClose={onClose} footer={<><button type="button" disabled={Boolean(problem)} onClick={()=>apply(today)}>Šiandien</button><button type="button" disabled={Boolean(problem)} onClick={()=>apply('')}>Išvalyti</button><button type="button" onClick={onClose}>Nutraukti</button></>}>
  <div className="ex-date-month"><button type="button" aria-label="Ankstesnis mėnuo" disabled={p.year===1&&p.month===1} onClick={()=>move(shiftMonth(active,-1),false)}>‹</button><select aria-label="Mėnuo" value={p.month} onChange={e=>{const month=Number(e.target.value);move(dateText({...p,month,day:Math.min(p.day,monthDays(p.year,month))}),false)}}>{months.map((name,i)=><option key={name} value={i+1}>{name}</option>)}</select><input aria-label="Metai" inputMode="numeric" maxLength={4} value={yearText} onChange={e=>setYearText(e.target.value)} onBlur={yearChange} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();yearChange()}}}/><button type="button" aria-label="Kitas mėnuo" disabled={p.year===9999&&p.month===12} onClick={()=>move(shiftMonth(active,1),false)}>›</button></div>
  <table ref={grid} role="grid" aria-label={months[p.month-1]+' '+p.year} onKeyDown={key}><thead><tr>{['Pr','An','Tr','Kt','Pn','Št','Sk'].map(day=><th key={day} scope="col">{day}</th>)}</tr></thead><tbody>{Array.from({length:6},(_,row)=><tr key={row}>{calendarDays(active).slice(row*7,row*7+7).map((value,col)=><td key={col}>{value&&<button type="button" data-date={value} aria-label={value} aria-pressed={active===value} aria-current={today===value?'date':undefined} tabIndex={active===value?0:-1} className={parseExDate(value).month===p.month?'':'ex-date-other-month'} disabled={Boolean(problem)} onClick={()=>apply(value)}>{parseExDate(value).day}</button>}</td>)}</tr>)}</tbody></table>
  {(error||problem)&&<p role="alert">{problem||error}</p>}
 </FieldDialog>;
}
function DateEditor({ctx,dateKey,label,context}){
 const value=ctx.tree.paper_data?.values?.[dateKey]??'',input=useRef(null),id=useId(),current=useRef(context),[calendar,setCalendar]=useState(null);
 const store=useContext(ExDateDraftContext),draftKey=JSON.stringify([context.recordId,context.spec.id,context.clientId,context.userId,dateKey,context.readOnly]);
 const entry=store.drafts[draftKey],pending=Boolean(entry&&entry.base===value&&!ctx.readOnly),draft=pending?entry.value:value,error=pending?entry.error:'';
 current.current=context;
 useEffect(()=>{if(entry&&!pending)store.setDraft(draftKey,null)},[value,entry,pending]);
 useEffect(()=>{input.current?.setCustomValidity(pending?(error||'Užbaikite datos įvedimą arba paspauskite Esc.'):'' )},[pending,error]);
 function change(text){try{const next=commitExDate(context,current.current,dateKey,text);store.setDraft(draftKey,null);if(next!==ctx.tree)ctx.onChange(next)}catch(e){store.setDraft(draftKey,{base:value,value:text,error:e.message})}}
 function cancelEdit(){store.setDraft(draftKey,null);input.current?.setCustomValidity('')}
 function open(){if(ctx.readOnly)return;setCalendar({opened:context,initial:draft,anchor:input.current.getBoundingClientRect()})}
 function inputKey(e){
  if(e.key==='F3'){e.preventDefault();e.stopPropagation();open()}
  if(e.key==='Escape'&&pending){e.preventDefault();e.stopPropagation();cancelEdit()}
  if(e.key==='Enter'){e.preventDefault();e.stopPropagation();if(pending)input.current?.reportValidity()}
  if(!ctx.readOnly&&['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();e.stopPropagation();try{parseExDate(draft);change(draft?shiftDate(draft,e.key==='ArrowDown'?1:-1):localDateToday())}catch(err){store.setDraft(draftKey,{base:value,value:draft,error:err.message})}}
 }
 return <div className="ex-date-field">
  <input ref={input} aria-label={label} title={label+' · YYYY-MM-DD; F3 – kalendorius; ↓/↑ – kita / ankstesnė diena; Esc – atšaukti įvedimą'} value={draft} readOnly={ctx.readOnly} maxLength={10} autoComplete="off" aria-invalid={pending&&Boolean(error)} aria-describedby={pending&&error?id:undefined} data-ex-date-pending={pending?'true':'false'} onChange={e=>change(e.target.value)} onKeyDown={inputKey}/>
  <button type="button" aria-label={label+' · atverti kalendorių'} title="Kalendorius (F3)" disabled={ctx.readOnly} onMouseDown={e=>e.preventDefault()} onClick={open}>↓</button>
  {pending&&error&&<div id={id} className="ex-date-error" role="alert">{error} Ankstesnė data nepakeista. Esc – atšaukti.</div>}
  {calendar&&<Calendar {...calendar} label={label} current={context} dateKey={dateKey} onApply={next=>{store.setDraft(draftKey,null);if(next!==ctx.tree)ctx.onChange(next)}} onClose={()=>{setCalendar(null);requestAnimationFrame(()=>input.current?.focus())}}/>}
 </div>;
}
export default function ExDateField({ctx,dateKey,label}){
 const {me}=useAuth(),context={spec:ctx.spec,tree:ctx.tree,recordId:ctx.recordId,clientId:ctx.clientId??me?.client_id,userId:me?.id,readOnly:ctx.readOnly,conditions:ctx.conditions||[]};
 return <DateEditor key={JSON.stringify([context.recordId,context.spec.id,context.clientId,context.userId,dateKey,context.readOnly])} ctx={ctx} context={context} dateKey={dateKey} label={label}/>;
}
