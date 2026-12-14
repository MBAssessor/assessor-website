import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import {paperField,paperPaths} from './paperBlankModel';
import {commitSupplementDraft,supplementDocuments,documentKinds,documentParent} from './supplementLayout';
import {addDocumentDraft,removeDocumentDraft,documentEditFields} from './documentDraftModel';

export default function DocumentListEditor({ctx,item,onClose,renderField}){
 const [initial]=useState(ctx.tree),[draft,setDraft]=useState(ctx.tree),[selected,setSelected]=useState(''),[editing,setEditing]=useState(''),[kind,setKind]=useState('SupportingDocument'),[level,setLevel]=useState('goods'),[error,setError]=useState('');
 const p=ctx.projection?.p||paperPaths(ctx.spec,item),rows=supplementDocuments(ctx.spec,draft,item,p),parent=documentParent(ctx.spec,draft,level,kind,item,p);
 const draftCtx={...ctx,tree:draft,onChange:setDraft,idPrefix:'document-list-',goods:paperField(ctx.spec,draft,p.goods).node};
 const current=editing?paperField(ctx.spec,draft,editing):null;
 function add(){try{const next=addDocumentDraft(ctx.spec,draft,level,kind,item,p);setDraft(next.tree);setSelected(next.path);setEditing(next.path);setError('')}catch(e){setError(e.message)}}
 function remove(){try{setDraft(removeDocumentDraft(ctx.spec,draft,selected));setSelected('');setEditing('');setError('')}catch(e){setError(e.message)}}
 function apply(){try{const next=commitSupplementDraft(initial,ctx.tree,draft);if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}}
 const open=path=>{setSelected(path);setEditing(path)};
 return <FieldDialog title="Pateikiamų dokumentų (L44) sąrašas" className="supplement-dialog supplement-documents" onClose={onClose} footer={<><span>Viso: {rows.length}</span>{!ctx.readOnly&&<button type="button" onClick={apply}>Pritaikyti</button>}<button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  <div className="supplement-document-tools"><button type="button" disabled={!selected} onClick={()=>open(selected)}>Atverti</button>{!ctx.readOnly&&<><label>Sąrašas <select value={kind} onChange={e=>setKind(e.target.value)}>{documentKinds.map(([tag,label])=><option key={tag} value={tag}>{label}</option>)}</select></label><label>Lygmuo <select value={level} onChange={e=>setLevel(e.target.value)}><option value="goods">Prekė {item}</option><option value="shipment">Siunta</option>{p.house&&<option value="house">Dalinė siunta</option>}</select></label><button type="button" disabled={!parent} onClick={add}>Pridėti…</button><button type="button" disabled={!selected} onClick={remove}>Pašalinti</button></>}</div>
  {error&&<p role="alert" className="document-draft-error">{error}</p>}
  <div className="supplement-document-table document-edit-table"><table aria-label="Pateikiamų dokumentų sąrašas"><thead><tr><th>Kodas</th><th>Numeris</th><th title="Schemos laukas dateOfValidity">Galiojimo data</th><th>Siuntos lygmuo</th><th>Sąrašas</th></tr></thead><tbody>{rows.map((row,i)=><tr key={row.path} aria-selected={selected===row.path} onFocus={()=>setSelected(row.path)} onClick={()=>setSelected(row.path)}>
   <td>{renderField(draftCtx,row.path+'/type[1]',`Dokumentas ${i+1} · Kodas`)}</td><td>{renderField(draftCtx,row.path+'/referenceNumber[1]',`Dokumentas ${i+1} · Numeris`)}</td><td>{renderField(draftCtx,row.path+'/dateOfValidity[1]',`Dokumentas ${i+1} · Galiojimo data`)}</td><td><input type="checkbox" aria-label={`Dokumentas ${i+1} · Siuntos lygmuo`} checked={row.level==='shipment'} disabled/></td><td><button type="button" aria-label={'Atverti '+row.label+' '+(row.reference||row.code||'be numerio')} onClick={()=>open(row.path)}>{row.level==='house'?'Dalinė siunta · ':''}{row.label} …</button></td>
  </tr>)}{!rows.length&&<tr><td colSpan={5}>Įrašų dar nėra.</td></tr>}</tbody></table></div>
  {current?.node&&<FieldDialog title="Dokumento duomenys" className="supplement-dialog document-entry-dialog" onClose={()=>setEditing('')} footer={<><span>Pakeitimai lieka dokumentų sąraše.</span><button type="button" onClick={()=>setEditing('')}>Grįžti į sąrašą</button></>}><div className="supplement-body">
   {documentEditFields(current.schema).filter(s=>(!s.system||ctx.readOnly)&&!s.children.length).map(s=><div className={'supplement-row '+(['type','sequenceNumber','currency'].includes(s.tag)?'width-short':'width-long')} key={s.tag}><label htmlFor={'document-entry-'+editing+'/'+s.tag+'[1]-input'}>{s.label}{s.min?' *':''}</label>{renderField({...draftCtx,idPrefix:'document-entry-'},editing+'/'+s.tag+'[1]',s.label)}</div>)}
  </div></FieldDialog>}
 </FieldDialog>;
}
