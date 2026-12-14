import React,{useEffect,useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import FieldCodeChoices from './FieldCodeChoices';
import {paperField} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {exPackagingState,packagingFieldState,applyExPackaging,nativeInnerPackaging,setNativeInnerPackaging} from './exPackaging';
import './ExPackaging.css';

export function ExInnerPackageField({ctx,path,kind,label}){
 const value=nativeInnerPackaging(ctx.spec,ctx.tree,path)[kind], [draft,setDraft]=useState(value),[error,setError]=useState('');
 const local=nativeInnerPackaging(ctx.spec,ctx.tree,path),state=packagingFieldState(ctx.conditions||[],path,{sourceIndex:null,type:local.type,count:local.count,marks:''});
 const editable=!ctx.readOnly&&!state.disabled,field=paperField(ctx.spec,ctx.tree,path+'/Packaging[1]/typeOfPackages[1]'),goods=paperField(ctx.spec,ctx.tree,path).node;
 useEffect(()=>{setDraft(value);setError('')},[value,path,kind]);
 const commit=next=>{if(!editable)return;try{const tree=setNativeInnerPackaging(ctx.spec,ctx.tree,path,{[kind]:next},{readOnly:ctx.readOnly,conditions:ctx.conditions||[]});if(tree!==ctx.tree)ctx.onChange(tree);setDraft(nativeInnerPackaging(ctx.spec,tree,path)[kind]);setError('')}catch(e){setError(e.message)}};
 return <span className={'ex-inner-package-field '+(kind==='type'?'ex-inner-package-type':'')} title={error||state.reason||label}>
  <input aria-label={label} aria-invalid={Boolean(error)} inputMode={kind==='count'?'numeric':undefined} value={draft} maxLength={Math.max(kind==='count'?8:2,draft.length)} readOnly={!editable} onChange={e=>{setDraft(e.target.value);setError('')}} onBlur={()=>commit(draft)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();commit(draft)}if(e.key==='Escape'){setDraft(value);setError('')}if(e.key==='F3'&&kind==='type'){e.preventDefault();e.currentTarget.parentElement.querySelector('button')?.click()}}}/>
  {kind==='type'&&editable&&!state.prohibited&&field.available&&<FieldCodeChoices portal schema={field.schema} spec={ctx.spec} root={ctx.tree} goods={goods} value={value} onChange={commit}/>}
  {error&&<span className="ex-package-error-inline" role="alert">{error}</span>}
 </span>;
}

export default function ExPackaging({ctx,scale,anchor,onClose}){
 const [initial]=useState(ctx.tree),[path]=useState(ctx.projection.p.goods);
 const [source]=useState(()=>{try{return exPackagingState(ctx.spec,ctx.tree,path)}catch(e){return {rows:[],error:e.message,min:1,max:0}}});
 const [rows,setRows]=useState(source.rows),[selected,setSelected]=useState(0),[error,setError]=useState('');
 const stale=ctx.tree!==initial,locked=ctx.readOnly||stale||Boolean(source.error),conditions=ctx.conditions||[];
 const allowed=packagingFieldState(conditions,path),canAdd=!locked&&rows.length<source.max&&!allowed.disabled&&!allowed.prohibited;
 const rowState=(row,tag='')=>packagingFieldState(conditions,path,row.sourceIndex==null?null:source.rows[row.sourceIndex],tag);
 const update=(i,key,value)=>setRows(current=>current.map((r,j)=>j===i?{...r,[key]:value}:r));
 const add=()=>{if(!canAdd)return;setRows([...rows,{sourceIndex:null,sequence:'',type:'',count:'',marks:''}]);setSelected(rows.length)};
 const remove=()=>{if(locked||rows.length<=source.min||!rows[selected]||rowState(rows[selected]).disabled)return;setRows(rows.filter((_,i)=>i!==selected));setSelected(Math.max(0,selected-1))};
 const apply=()=>{if(locked)return;try{const next=applyExPackaging(ctx.spec,initial,path,rows,{readOnly:ctx.readOnly,conditions});ctx.onChange(commitSupplementDraft(initial,ctx.tree,next));onClose()}catch(e){setError(e.message)}};
 const typeSchema=source.schema?.children.find(s=>s.tag==='typeOfPackages');
 return <ExNativeDialog title="31 · Visos prekės pakuotės" width={760} height={500} scale={scale} anchor={anchor} onClose={onClose} className="ex-packaging">
  <div className="ex-packaging-tools"><button type="button" disabled={!canAdd} onClick={add}>＋ Pridėti</button><button type="button" disabled={locked||rows.length<=source.min||!rows[selected]||rowState(rows[selected]).disabled} onClick={remove}>Pašalinti eilutę</button><span>Viso: {rows.length} / {source.max}</span></div>
  <p className="ex-packaging-note">Kiekviena eilutė yra atskiras deklaracijos pakuotės įrašas. Blanko vidinės pakuotės kiekis ir rūšis pildomi atskirai.</p>
  {(source.error||error||stale)&&<p role="alert" className="ex-packaging-error">{source.error||error||(stale?'Deklaracija pasikeitė. Uždarykite langą ir atverkite jį iš naujo.':'')}</p>}
  <div className="ex-packaging-grid"><table aria-label="Visos prekės pakuotės"><colgroup><col style={{width:45}}/><col style={{width:105}}/><col style={{width:95}}/><col/></colgroup><thead><tr><th>Eilė</th><th>Skaičius</th><th>Rūšis</th><th>Ženklai ir numeriai</th></tr></thead><tbody>{rows.map((row,i)=>{
   const countState=rowState(row,'numberOfPackages'),typeState=rowState(row,'typeOfPackages'),marksState=rowState(row,'shippingMarks');
   return <tr key={row.sourceIndex==null?'new-'+i:'source-'+row.sourceIndex} aria-selected={selected===i} onClick={()=>setSelected(i)} onFocus={()=>setSelected(i)}><td>{row.sequence||'+'}</td>
    <td><input aria-label={'Pakuočių skaičius · '+(i+1)} title={countState.reason} inputMode="numeric" value={row.count} maxLength={Math.max(8,row.count.length)} readOnly={locked||countState.disabled} onChange={e=>update(i,'count',e.target.value)}/></td>
    <td><div className="ex-package-type"><input aria-label={'Pakuotės rūšis · '+(i+1)} title={typeState.reason} value={row.type} maxLength={Math.max(2,row.type.length)} readOnly={locked||typeState.disabled} onChange={e=>update(i,'type',e.target.value)}/>{!locked&&!typeState.disabled&&typeSchema&&<FieldCodeChoices portal schema={typeSchema} spec={ctx.spec} root={initial} goods={source.goods} value={row.type} onChange={value=>update(i,'type',value)}/>}</div></td>
    <td><textarea aria-label={'Pakuotės ženklai ir numeriai · '+(i+1)} title={marksState.reason} rows={2} value={row.marks} maxLength={Math.max(512,row.marks.length)} readOnly={locked||marksState.disabled} onChange={e=>update(i,'marks',e.target.value)}/></td>
   </tr>;
  })}</tbody></table></div>
  <footer><button type="button" disabled={locked} onClick={apply}>Taikyti</button><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer>
 </ExNativeDialog>;
}
