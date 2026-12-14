import React,{useEffect,useRef,useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import FieldDialog from './FieldDialog';
import {paperField,paperPaths} from './paperBlankModel';
import {ex44Kinds,ex44Layouts,ex44Rows,ex44Targets,ex44Value,ex44DocumentDate,ex44PathState,guardEx44Changes,addEx44Row,removeEx44Row,moveEx44Row,ex44Duplicates,removeEx44Duplicates,commitEx44Form} from './ex44Documents';
import './ExRecipients.css';
import './Ex44Dialog.css';

const fieldsText=node=>node.children.filter(child=>child.tag!=='sequenceNumber'&&(child.text||child.children.length)).map(child=>child.tag+': '+(child.children.length?JSON.stringify(child):child.text)).join(' · ');

// Shared native list shell; actual values remain in their original IE515 groups.
export default function Ex44Dialog({ctx,item=1,mode='documents',scale=1.25,size,onClose,renderField}){
 const [initial]=useState(ctx.tree),[initialItem]=useState(item),[initialMode]=useState(mode),[draft,setDraft]=useState(ctx.tree);
 const [selected,setSelected]=useState(''),[cell,setCell]=useState(null),[entry,setEntry]=useState(''),[kind,setKind]=useState(mode==='additional'?'AdditionalInformation':'SupportingDocument'),[scope,setScope]=useState('goods');
 const [error,setError]=useState(''),[confirm,setConfirm]=useState(null),[dedup,setDedup]=useState(null),[chosen,setChosen]=useState([]);
 const grid=useRef(null);
 useEffect(()=>{if(!cell)return;const frame=requestAnimationFrame(()=>grid.current?.querySelector('.ex44-cell input,.ex44-cell textarea')?.focus());return()=>cancelAnimationFrame(frame)},[cell]);
 const layout=ex44Layouts[mode]||ex44Layouts.documents,additional=mode==='additional',first=item===1,stale=ctx.tree!==initial||item!==initialItem||mode!==initialMode;
 let rows=[],targets=[],loadError='';
 try{rows=ex44Rows(ctx.spec,draft,item,mode);targets=ex44Targets(ctx.spec,draft,item,mode)}catch(e){loadError=e.message}
 const locked=Boolean(ctx.readOnly||stale||loadError),row=rows.find(r=>r.path===selected),current=rows.find(r=>r.path===entry);
 const options={readOnly:locked,conditions:ctx.conditions||[]},newTarget=targets.find(target=>target.kind===kind&&target.scope===scope);
 const canAdd=!locked&&newTarget&&!ex44PathState(options.conditions,newTarget.parentPath+'/'+kind).prohibited;
 const paths=paperPaths(ctx.spec,item),draftCtx={...ctx,tree:draft,onChange:next=>attempt(()=>setDraft(guardEx44Changes(draft,next,options))),readOnly:locked,idPrefix:'ex44-',goods:paperField(ctx.spec,draft,paths.goods).node};
 const kinds=additional?[['AdditionalInformation','Papildoma informacija']]:ex44Kinds;
 const widths=additional?(first?[75,250,125]:[75,250]):(first?[75,250,125,125,188]:[75,250,125,188]);
 const width=size?.width??(first?layout.width:layout.laterWidth),height=size?.height??layout.height,editableTags=additional?['code','text']:['type','referenceNumber','dateOfValidity'];
 const attempt=fn=>{try{fn();setError('')}catch(e){setError(e.message)}};
 function add(){if(!canAdd)return;attempt(()=>{const next=addEx44Row(ctx.spec,draft,item,mode,kind,scope,options);setDraft(next.tree);setSelected(next.path);setCell([next.path,editableTags[0]])})}
 function apply(){if(locked)return;attempt(()=>{const next=commitEx44Form(ctx.spec,initial,ctx.tree,draft,item,mode,options);if(next!==ctx.tree)ctx.onChange(next);onClose()})}
 function remove(){if(locked||!row)return;setConfirm({type:'remove',row})}
 function move(target){if(locked)return;setConfirm({type:'move',row:target,scope:target.scope==='shipment'?'goods':'shipment'})}
 function confirmAction(){if(locked||!confirm)return;attempt(()=>{
  if(confirm.type==='remove'){setDraft(removeEx44Row(ctx.spec,draft,confirm.row.path,item,mode,options));setSelected('')}
  else{const next=moveEx44Row(ctx.spec,draft,confirm.row.path,confirm.scope,item,mode,options);setDraft(next.tree);setSelected(next.path)}
  setConfirm(null);setCell(null);
 })}
 function duplicates(){attempt(()=>{setDedup(ex44Duplicates(ctx.spec,draft,item,mode));setChosen([])})}
 function deduplicate(){if(locked)return;attempt(()=>{setDraft(removeEx44Duplicates(ctx.spec,draft,chosen,item,mode,options));setDedup(null);setSelected('');setCell(null)})}
 function canMove(target){const destination=targets.find(t=>t.kind===target.kind&&t.scope!==target.scope);return !locked&&destination&&!ex44PathState(options.conditions,destination.parentPath+'/'+target.kind).prohibited}
 function key(event,index){if(event.target!==event.currentTarget)return;
  if(event.key==='Insert'){event.preventDefault();add()}
  if(event.key==='Delete'){event.preventDefault();remove()}
  if(['Enter','F2'].includes(event.key)){event.preventDefault();if(!locked)setCell([rows[index].path,editableTags[0]]);else setEntry(rows[index].path)}
  if(['ArrowUp','ArrowDown'].includes(event.key)){event.preventDefault();const n=Math.max(0,Math.min(rows.length-1,index+(event.key==='ArrowDown'?1:-1)));setSelected(rows[n].path);event.currentTarget.parentElement.children[n]?.focus()}
 }
 function valueCell(target,tag,label){
  const available=target.schema.children.some(field=>field.tag===tag),value=ex44Value(target.node,tag),editing=cell?.[0]===target.path&&cell?.[1]===tag;
  return <td key={tag} onDoubleClick={()=>{if(!locked&&available)setCell([target.path,tag])}}>{available?(editing&&!locked?<div className="ex44-cell" onKeyDown={event=>{if(event.key==='Enter'&&event.target.tagName==='INPUT'&&event.target.closest('.ex44-cell')===event.currentTarget){event.preventDefault();setCell(null)}}}>{renderField(draftCtx,target.path+'/'+tag+'[1]',label,tag==='text')}</div>:<span title={value}>{value||'\u00a0'}</span>):<span aria-label={label+' netaikoma'} className="ex44-na">—</span>}</td>;
 }
 function dateCell(target){
  const date=ex44DocumentDate(target.node);
  return date?<td title={`${date.label} data iš originalo; dokumentas ${date.source.document_id}, p. ${date.source.page}. Vietinis rekvizitas, ne XML galiojimo data.`}><span>{date.value}<small> · {date.label.toLowerCase()}</small></span></td>:valueCell(target,'dateOfValidity','Galiojimo data');
 }
 return <>
 <ExNativeDialog title={layout.title} width={width} height={height} scale={scale} className="ex-recipients-native ex44-dialog" onClose={onClose}>
  <div className="ex-recipients-tools"><button type="button" aria-label="Pritaikyti sąrašą" title="Pritaikyti ir grįžti" disabled={locked} onClick={apply}>←</button><button type="button" aria-label="Nauja eilutė" title="Nauja (Insert)" disabled={!canAdd} onClick={add}>＋</button><button type="button" aria-label="Atverti visus eilutės duomenis" title="Visi eilutės duomenys" disabled={!row} onClick={()=>setEntry(row.path)}>…</button><button type="button" aria-label="Pašalinti eilutę" title="Pašalinti (Delete)" disabled={locked||!row} onClick={remove}>×</button><button type="button" className="ex44-review-button" disabled={Boolean(loadError)} onClick={duplicates}>Dublikatų patikra</button></div>
  {!ctx.readOnly&&<div className="ex44-new-controls">{!additional&&<label>Sąrašas <select aria-label="Naujo dokumento sąrašas" value={kind} disabled={locked} onChange={event=>setKind(event.target.value)}>{kinds.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>}<label>Naujas įrašas <select aria-label="Naujo įrašo lygmuo" value={scope} disabled={locked||!first} onChange={event=>setScope(event.target.value)}><option value="goods">Prekė {item}</option>{first&&<option value="shipment">Siunta</option>}</select></label></div>}
  {(error||loadError||stale)&&<p role="alert" className="ex-recipient-error">{stale?'Deklaracija arba pasirinkta prekė pasikeitė. Atverkite langą iš naujo.':loadError||error}</p>}
  <div ref={grid} className="ex44-grid"><table aria-label={layout.title} style={additional?{width:'100%'}:undefined}><colgroup><col style={{width:17}}/>{widths.map((columnWidth,index)=><col key={index} style={{width:additional&&index===1?undefined:columnWidth}}/>)}</colgroup><thead><tr><th/>{additional?<><th>Kodas</th><th>Tekstas</th></>:<><th>Pavad.</th><th>Numeris</th><th title="Patikrinta dokumento data ir paskirtis; jei jos nėra, atskira XML galiojimo data">Dokumento data</th></>}{first&&<th title="Žymima pagal tikrą dokumento vietą XML; tai nėra Avildos vietinė žyma.">Siuntos lygmuo</th>}{!additional&&<th>Sąrašas</th>}</tr></thead><tbody>
   {rows.map((target,index)=><tr key={target.path} tabIndex={0} aria-selected={selected===target.path} onClick={()=>setSelected(target.path)} onFocus={()=>setSelected(target.path)} onKeyDown={event=>key(event,index)}><td>{selected===target.path?'›':''}</td>
    {additional?<>{valueCell(target,'code','Papildomos informacijos kodas')}{valueCell(target,'text','Papildomos informacijos tekstas')}</>:<>{valueCell(target,'type','Dokumento kodas')}{valueCell(target,'referenceNumber','Dokumento numeris')}{dateCell(target)}</>}
    {first&&<td><input type="checkbox" aria-label={`Eilutė ${index+1} · Siuntos lygmuo`} checked={target.scope==='shipment'} disabled={!canMove(target)} onChange={()=>move(target)}/></td>}{!additional&&<td><span title={target.label}>{target.label}</span></td>}
   </tr>)}
   {canAdd&&<tr tabIndex={0} aria-label="Pridėti eilutę" onDoubleClick={add} onKeyDown={event=>{if(event.target===event.currentTarget&&['Insert','Enter'].includes(event.key)){event.preventDefault();add()}}}><td>+</td><td colSpan={widths.length}/></tr>}
  </tbody></table></div>
  {!additional&&<p className="ex44-hint">Dokumento data ir jos paskirtis rodomos iš patikrinto originalo šaltinio. Tai vietinis rekvizitas; į XML galiojimo datą ji neperkeliama. Jei šaltinio datos nėra, rodoma tik atskirai įvesta galiojimo data. Siuntos žyma atitinka tikrą XML lygmenį.</p>}
  {!first&&<p className="ex44-hint">Siuntos lygmens įrašai tvarkomi pirmos prekės lange.</p>}
  {additional&&!ctx.readOnly&&<p className="ex44-hint">Visiškai tuščios papildomos informacijos eilutės nebus įrašytos.</p>}
  <footer><span>Viso: {rows.length}</span>{!ctx.readOnly&&<button type="button" disabled={locked} onClick={apply}>Pritaikyti</button>}<button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer>
 </ExNativeDialog>
 {current&&<FieldDialog portal title={additional?'Papildomos informacijos duomenys':'Dokumento duomenys'} className="supplement-dialog ex44-entry" onClose={()=>setEntry('')} footer={<button type="button" onClick={()=>setEntry('')}>Grįžti į sąrašą</button>}>
  <p>Pakeitimai taikomi kartu su visu sąrašu. Uždarius pagrindinį langą mygtuku „Nutraukti“, jie nebus pritaikyti.</p>
  {ex44DocumentDate(current.node)&&<p>Dokumento data: {ex44DocumentDate(current.node).value} · Paskirtis: {ex44DocumentDate(current.node).label}. Šaltinis: dokumentas {ex44DocumentDate(current.node).source.document_id}, puslapis {ex44DocumentDate(current.node).source.page}. Į XML galiojimo datą neperkeliama.</p>}
  {current.schema.children.filter(field=>!field.children.length).map(field=><label key={field.tag}>{field.label||field.tag}{renderField({...draftCtx,idPrefix:'ex44-entry-'},current.path+'/'+field.tag+'[1]',field.label||field.tag,field.tag==='text')}</label>)}
  {current.node.children.some(child=>!current.schema.children.some(field=>field.tag===child.tag))&&<p>Papildomi neatpažinti duomenys išsaugomi nepakeisti: {fieldsText(current.node)}</p>}
 </FieldDialog>}
 {confirm&&<FieldDialog portal title={confirm.type==='remove'?'Pašalinti pasirinktą įrašą?':'Pakeisti įrašo lygmenį?'} className="ex44-confirm" onClose={()=>setConfirm(null)} footer={<><button type="button" disabled={locked} onClick={confirmAction}>{confirm.type==='remove'?'Pašalinti':'Perkelti'}</button><button type="button" onClick={()=>setConfirm(null)}>Nutraukti</button></>}>
  <p>{confirm.row.label} · {confirm.row.scope==='shipment'?'Siunta':'Prekė '+item}</p><p>{fieldsText(confirm.row.node)}</p>
  {confirm.type==='move'&&<p>Įrašas bus perkeltas į {confirm.scope==='shipment'?'siuntos':'šios prekės'} lygmenį. Jei naujas lygmuo nepalaiko užpildytų papildomų laukų, pakeitimas nebus atliktas. Dokumento numeris ir data nekeičiami. Jei eilutės numeris užimtas arba netinkamas, paskiriamas laisvas eilutės numeris.</p>}
  {confirm?.type==='move'&&confirm.row.kind==='Authorisation'&&<p>Leidimams siuntos ir prekės lygiu taikomi skirtingi klasifikatoriai. Kodas bus išsaugotas toks pats; po perkėlimo jį būtina patikrinti pasirinkto lygmens klasifikatoriuje.</p>}
  {error&&<p role="alert" className="ex-recipient-error">{error}</p>}
 </FieldDialog>}
 {dedup&&<FieldDialog portal title="Dublikatų peržiūra" className="ex44-duplicates" onClose={()=>setDedup(null)} footer={<><button type="button" disabled={locked||!chosen.length} onClick={deduplicate}>Pašalinti pasirinktus sutampančius įrašus</button><button type="button" onClick={()=>setDedup(null)}>Grįžti</button></>}>
  <p>Dokumentų numeriai nekeičiami. Pašalinti galima tik to paties sąrašo ir lygmens įrašus, kurių visi duomenys, išskyrus eilutės numerį, sutampa. Įrašai su skirtingais papildomais duomenimis paliekami.</p>
  {!dedup.length?<p>Sutampančių įrašų nerasta.</p>:<table><thead><tr><th>Pašalinti</th><th>Įrašas</th><th>Visi duomenys</th></tr></thead><tbody>{dedup.flatMap(group=>group.rows.map((target,index)=><tr key={target.path}><td><input type="checkbox" aria-label={'Pašalinti dubliuotą įrašą '+target.path} disabled={locked||!group.removable.includes(target.path)} checked={chosen.includes(target.path)} onChange={event=>setChosen(values=>event.target.checked?[...values,target.path]:values.filter(value=>value!==target.path))}/></td><td>{target.label} · {target.scope==='shipment'?'Siunta':'Prekė '+item} · Eil. {target.sequence}{index===0?' · Paliekamas':!group.removable.includes(target.path)?' · Skiriasi papildomi duomenys':''}</td><td>{fieldsText(target.node)}</td></tr>))}</tbody></table>}
  {error&&<p role="alert" className="ex-recipient-error">{error}</p>}
 </FieldDialog>}
 </>;
}

