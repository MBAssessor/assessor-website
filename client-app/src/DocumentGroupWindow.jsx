import {focusCustomsField} from './focusCustomsField';
import React,{useCallback,useEffect,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {documentColumns,documentSummary,documentWindowTags} from './documentSummary';
export {documentWindowTags};
import {documentDuplicateWarnings} from './documentDuplicateWarnings';
export default function DocumentGroupWindow({title,path,count,schema,rows=[],issues=[],profileId,readOnly,onAdd,onMove,onTransfer,onChangeCategory,renderCell,children,transferLabel='Į kitą lygį'}){
 const [open,setOpen]=useState(false),[target,setTarget]=useState(''),[revision,setRevision]=useState(0),[query,setQuery]=useState('');
 const columns=documentColumns(schema);
 const [editingIndex,setEditingIndex]=useState(null);
 const summaries=documentSummary(rows,columns,query,editingIndex);
 const duplicateWarnings=documentDuplicateWarnings({profileId,path,tag:schema.tag,rowCount:rows.length,issues});
 const canMove=!readOnly&&schema.tag==='SupportingDocument'&&typeof onMove==='function';
 function move(index,direction){
  if(!canMove||!Number.isInteger(index)||![-1,1].includes(direction)||index<0||index>=rows.length||index+direction<0||index+direction>=rows.length)return;
  onMove(index,direction);setTarget('');setEditingIndex(null);
 }
 const navigateTo=useCallback(value=>{setTarget(value);setRevision(v=>v+1)},[]);
 const anchor=useRef(null), table=useRef(null);
 const [previousCount,setPreviousCount]=useState(count);
 // Reconcile a changed collection before committing its selection and focus.
 if(count!==previousCount){
  setPreviousCount(count);
  setEditingIndex(null);
  if(open&&count>previousCount){setQuery('');navigateTo(path+'['+count+']')}
  else if(count<previousCount)setTarget('');
 }
 const item=path.match(/GoodsItem\[(\d+)\]/)?.[1];
 const context=item?'Prekė '+item:'Siuntos duomenys';
 const issueCount=issues.filter(x=>x.path===path||x.path.startsWith(path+'[')).length;
 useEffect(()=>{const form=anchor.current?.closest('.customs-form');const navigate=e=>{if(e.detail===path||e.detail?.startsWith(path+'[')){navigateTo(e.detail);setOpen(true)}};form?.addEventListener('customs-field-navigation',navigate);return()=>form?.removeEventListener('customs-field-navigation',navigate)},[path,navigateTo]);
 useEffect(()=>{if(!open||!target||target===path)return;const frame=requestAnimationFrame(()=>focusCustomsField(anchor.current?.closest('.customs-form'),target));return()=>cancelAnimationFrame(frame)},[open,target,revision,path]);
 return <div ref={anchor} className="customs-document-window">
 <button type="button" aria-haspopup="dialog" onClick={()=>{setTarget('');setOpen(true)}}>{title} · Įrašų: {count}{issueCount?' · Pastabų: '+issueCount:''}</button>
 {open&&<FieldDialog title={title+' — '+context} className="customs-document-dialog" onClose={()=>setOpen(false)}>
 <p>{readOnly?'Duomenų peržiūra.': 'Pakeitimai lieka atvertame blanke uždarius šį langą. Išsaugokite juodraštį pagrindiniame blanke.'}</p>
 <div className="customs-document-actions">{!readOnly&&<button type="button" disabled={count>=schema.max} onClick={onAdd}>Pridėti įrašą</button>}<button type="button" onClick={()=>{table.current?.scrollIntoView({block:'start'});table.current?.focus()}}>Grįžti į įrašų sąrašą</button><span>Įrašų: {count} / {schema.max}</span></div>
 {canMove&&<p>Dokumentas perkeliamas viena vieta visame sąraše, taip pat ir naudojant paiešką. Jo eilės numeris nesikeičia.</p>}
 {duplicateWarnings.size>0&&<p role="status" className="customs-document-duplicate-notice">Užpildymo patikra pažymėjo pasikartojančius įrašus ({duplicateWarnings.size}). Atverkite pažymėtą eilutę ir palyginkite klaidoje nurodytus įrašus. Duomenys automatiškai nekeičiami.</p>}
 <label className="customs-document-search">Ieškoti įrašuose <input type="search" value={query} onChange={e=>setQuery(e.target.value)}/></label>
 <div ref={table} tabIndex={-1} className="customs-document-table" aria-label="Dokumentų įrašų sąrašas"><table><caption>{title}: rodoma {summaries.length} iš {rows.length} įrašų</caption><thead><tr><th scope="col">Eilutė</th>{columns.map(c=><th scope="col" key={c.tag}>{c.label}</th>)}<th scope="col">Veiksmas</th></tr></thead><tbody>
 {summaries.map(row=><tr key={row.index} className={[target.startsWith(path+'['+(row.index+1)+']')?'is-selected':'',duplicateWarnings.has(row.index)?'has-duplicate-warning':''].filter(Boolean).join(' ')||undefined}><th scope="row">{row.index+1}{duplicateWarnings.has(row.index)&&<span className="customs-document-duplicate-label">Patikra: pasikartojimas</span>}</th>{row.values.map((v,i)=><td key={columns[i].tag} onFocusCapture={e=>{if(['INPUT','SELECT'].includes(e.target.tagName)){setEditingIndex(row.index);setTarget(path+'['+(row.index+1)+']/'+columns[i].tag+'[1]')}}} onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setEditingIndex(null)}}>{!readOnly&&renderCell?.(row.index,columns[i])||(v===''?'—':v)}</td>)}<td><button type="button" onClick={()=>navigateTo(path+'['+(row.index+1)+']')}>Atverti įrašą {row.index+1}</button>{canMove&&<><button type="button" aria-label={`Perkelti įrašą ${row.index+1} aukštyn`} disabled={row.index===0} onClick={()=>move(row.index,-1)}>Aukštyn</button><button type="button" aria-label={`Perkelti įrašą ${row.index+1} žemyn`} disabled={row.index===rows.length-1} onClick={()=>move(row.index,1)}>Žemyn</button></>}{!readOnly&&onTransfer&&<button type="button" aria-label={transferLabel==='Į kitą lygį'?`Perkelti įrašą ${row.index+1} į kitą lygį`:`Perkelti įrašą ${row.index+1}: ${transferLabel}`} onClick={()=>{setOpen(false);onTransfer(row.index)}}>{transferLabel}</button>}{!readOnly&&onChangeCategory&&<button type="button" aria-label={`Keisti įrašo ${row.index+1} kategoriją`} onClick={()=>{setOpen(false);onChangeCategory(row.index)}}>Į papildomą nuorodą</button>}</td></tr>)}
 {!summaries.length&&<tr><td colSpan={columns.length+2}>{rows.length?'Paiešką atitinkančių įrašų nėra.':'Įrašų dar nėra. Pridėkite juos žemiau.'}</td></tr>}
 </tbody></table></div>
 {children}
 </FieldDialog>}
 </div>;
}
