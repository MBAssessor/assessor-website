import React,{useState,useEffect,useRef} from 'react';
import {useWorkWindow} from './WorkWindowContext';
import FieldDialog from './FieldDialog';
import PartyPicker from './PartyPicker';
import {partyFields} from './partyApplication';
import {paperField,blankNode,replacePaperNode} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {addGroup,removeGroup,groupRows,editorTarget} from './groupEditorModel';
import {goodsForPath} from './paperProjection';
import './GroupEditor.css';
import ExGoodsCount from './ExGoodsCount.jsx';
import {useDiscardConfirmation} from './DiscardChangesDialog';

export default function GroupEditor({ctx,path,onClose,renderField,restrictToPath=false,validateDraft,confirmDiscard=false,transformField}){
 const workWindow=useWorkWindow(),editorRef=useRef(null),windowActiveRef=useRef(workWindow.active);windowActiveRef.current=workWindow.active;
 const idPrefix=workWindow.id?'group-editor-'+workWindow.id+'-':'group-editor-';
 const [initial]=useState(ctx.tree),[draft,setDraft]=useState(ctx.tree),[active,setActive]=useState(()=>editorTarget(ctx.spec,ctx.tree,path)),[error,setError]=useState('');
 const f=paperField(ctx.spec,draft,active),rows=groupRows(ctx.spec,draft,active),schema=f.schema;
 const selected=f.node?(active==='Declaration'||/\[\d+\]$/.test(active)?active:active+'[1]'):rows[0]?.path||'',current=selected?paperField(ctx.spec,draft,selected):null;
 const context={...ctx,tree:draft,onChange:setDraft,goods:goodsForPath(ctx.spec,draft,selected,ctx.projection?.p.goods),idPrefix};
 if(transformField)context.changeField=(field,value)=>{try{setDraft(transformField(context,field,value));setError('')}catch(e){setError(e.message)}};
 useEffect(()=>{if(!workWindow.active)return;const frame=requestAnimationFrame(()=>{if(!windowActiveRef.current)return;const field=editorRef.current?.querySelector('#'+CSS.escape(idPrefix+path+'-input'));if(field&&!field.disabled){field.focus();field.scrollIntoView({block:'nearest'})}});return()=>cancelAnimationFrame(frame)},[path,workWindow.active,idPrefix]);
 const {requestClose:close,confirmation}=useDiscardConfirmation({dirty:confirmDiscard&&JSON.stringify(initial)!==JSON.stringify(draft),onClose});
 function apply(){try{const next=commitSupplementDraft(initial,ctx.tree,draft);if(validateDraft)validateDraft(next);if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}}
 function add(){try{const next=addGroup(ctx.spec,draft,active);setDraft(next.tree);setActive(next.path);setError('')}catch(e){setError(e.message)}}
 function remove(){try{setDraft(removeGroup(ctx.spec,draft,selected));setActive(active.replace(/\[\d+\]$/,''));setError('')}catch(e){setError(e.message)}}
 const scalar=schema.children.filter(s=>!s.children.length&&(!s.system||ctx.readOnly)),groups=schema.children.filter(s=>s.children.length&&(!s.system||ctx.readOnly));
 const managedGoods=ctx.spec.id==='ex-ie515-3.10'&&active.replace(/\[\d+\]$/,'')==='Declaration/GoodsShipment[1]/GoodsItem';
 const simple=groups.length===0&&schema.max>1&&scalar.length<=6;
 const title=schema.tag==='Declaration'?'Visi deklaracijos duomenys':schema.label;
 return <><FieldDialog title={title} className={'supplement-dialog group-editor '+(simple?'group-table-editor':'')} onClose={close} footer={<><span>Įrašų: {rows.length}</span>{!ctx.readOnly&&<button type="button" onClick={apply}>Pritaikyti</button>}<button type="button" onClick={close}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
 <div className="group-editor-tools"><button type="button" disabled={restrictToPath||active==='Declaration'} onClick={()=>setActive(active.slice(0,active.lastIndexOf('/'))||'Declaration')}>← Aukštyn</button>{schema.max>1&&<label>Įrašas <select aria-label="Grupės įrašas" value={selected} onChange={e=>setActive(e.target.value)}><option value="" disabled>Pasirinkite</option>{rows.map((r,i)=><option key={r.path} value={r.path}>{i+1}</option>)}</select></label>}{managedGoods&&<ExGoodsCount ctx={context} item={Number(selected.match(/\[(\d+)\]$/)?.[1]||1)} onApplied={index=>setActive('Declaration/GoodsShipment[1]/GoodsItem['+index+']')}/>} {!managedGoods&&!ctx.readOnly&&active!=='Declaration'&&<><button type="button" disabled={rows.length>=schema.max||f.ambiguous||schema.system} onClick={add}>Pridėti</button><button type="button" disabled={!selected||rows.length<=schema.min||schema.system} onClick={remove}>Pašalinti</button></>}</div>
 {error&&<p role="alert" className="document-draft-error">{error}</p>}
 <div ref={editorRef} className="group-editor-body">
 {!selected?<p>Įrašų dar nėra. Pasirinkite „Pridėti“.</p>:simple?<table aria-label={title}><thead><tr>{scalar.map(s=><th key={s.tag} data-column={s.tag}>{s.label}{s.min?' *':''}</th>)}</tr></thead><tbody>{rows.map((r,i)=><tr key={r.path} aria-selected={selected===r.path} onFocus={()=>setActive(r.path)}>{scalar.map(s=><td key={s.tag}>{renderField(context,r.path+'/'+s.tag+'[1]',`${s.label} · ${i+1}`)}</td>)}</tr>)}</tbody></table>:<>
 {partyFields.includes(schema.tag)&&<PartyPicker readOnly={ctx.readOnly} schema={schema} node={current?.node||blankNode(schema)} onChange={n=>setDraft(replacePaperNode(ctx.spec,draft,selected,n))}/>}
 <div className="group-editor-fields">{scalar.map(s=><div className="group-editor-row" key={s.tag}><label htmlFor={idPrefix+selected+'/'+s.tag+'[1]-input'} title={s.description||s.label}>{s.label}{s.min?' *':''}</label>{renderField(context,selected+'/'+s.tag+'[1]',s.label)}</div>)}</div>
 <div className="group-editor-groups">{groups.map(s=>{const n=current?.node?.children.filter(n=>n.tag===s.tag).length||0;return <button type="button" key={s.tag} onClick={()=>setActive(selected+'/'+s.tag+(n?'[1]':''))}><span>{s.label}{s.min?' *':''}</span><span>{n}　…</span></button>})}</div>
 </>}
 </div></FieldDialog>{confirmation}</>;
}
