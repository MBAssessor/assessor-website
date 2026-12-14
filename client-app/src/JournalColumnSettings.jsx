import React,{useState} from 'react';
import {defaultColumns,copyColumns,moveColumn,validateColumns,columnLabel} from './emJournalColumns.mjs';
export default function JournalColumnSettings({value,onApply,onSave,onReload}){
  const [draft,setDraft]=useState(null),[notice,setNotice]=useState('');
  const [saving,setSaving]=useState(false),[saveError,setSaveError]=useState(''),[blocked,setBlocked]=useState(false);
  const open=()=>{setDraft(copyColumns(value));setNotice('');};
  const cancel=()=>{setDraft(null);setNotice('Juodraščio pakeitimai netaikyti.');};
  const edit=(id,patch)=>setDraft(current=>current.map(c=>c.id===id?{...c,...patch}:c));
  let error='';
  if(draft)try{validateColumns(draft);}catch(e){error=e.message;}
  async function persist(){
    if(saving||blocked)return;
    setSaving(true);setSaveError('');
    try{const saved=await onSave(copyColumns(draft));onApply(copyColumns(saved));setDraft(null);setNotice('Stulpelių nustatymai išsaugoti jūsų paskyrai.');}
    catch(e){setBlocked(true);setSaveError(e.status===409?'Nuostatos pakeistos kitame lange. Įkelkite išsaugotas nuostatas.':'Išsaugojimas nepatvirtintas. Įkelkite išsaugotas nuostatas prieš kitą bandymą.');}
    finally{setSaving(false);}
  }
  return <div className="em-columns">
    <button type="button" disabled={saving} aria-expanded={draft!==null} onClick={()=>draft?cancel():open()}>Stulpeliai</button>
    {notice&&<p role="status">{notice}</p>}
    {saveError&&<p role="alert">{saveError}</p>}
    {onReload&&<button type="button" disabled={saving} onClick={onReload}>Įkelti išsaugotas nuostatas</button>}
    {draft&&<section className="em-columns-panel" aria-label="Žurnalo stulpelių nustatymai">
      <h4>Stulpelių juodraštis</h4>
      <p className="em-note">{onSave?'Taikant nustatymai išsaugomi tik jūsų paskyrai. Kiti darbuotojai turi savo nustatymus.':'Nustatymai galioja tik šiame lange; ilgalaikio išsaugojimo nėra. Perkrovus puslapį arba uždarius darbo sritį grįžta numatytieji.'}</p>
      <p>Lentelė pasikeis tik paspaudus „Taikyti“. Plotis — 30–640 px.</p>
      <fieldset disabled={saving} className="em-column-fields">
      <div className="em-grid-scroll" tabIndex={0} aria-label="Stulpelių juodraščio lentelė">
        <table className="em-columns-editor"><thead><tr>
          <th scope="col">Eilė</th><th scope="col">Stulpelis</th><th scope="col">Matomas</th>
          <th scope="col">Plotis (px)</th><th scope="col">Laužyti eilutes</th><th scope="col">Perkelti</th>
        </tr></thead><tbody>{draft.map((c,index)=><tr key={c.id}>
          <td>{index+1}</td><th scope="row">{columnLabel(c.id)}</th>
          <td><input type="checkbox" aria-label={columnLabel(c.id)+': matomas'} checked={c.visible}
            onChange={e=>edit(c.id,{visible:e.target.checked})}/></td>
          <td><input type="number" min={30} max={640} step={1} aria-label={columnLabel(c.id)+': plotis'}
            value={c.width??''} onChange={e=>edit(c.id,{width:e.target.value===''?null:Number(e.target.value)})}/></td>
          <td><input type="checkbox" aria-label={columnLabel(c.id)+': laužyti eilutes'} checked={c.wrap}
            onChange={e=>edit(c.id,{wrap:e.target.checked})}/></td>
          <td><button type="button" aria-label={columnLabel(c.id)+' aukštyn'} disabled={index===0}
            onClick={()=>setDraft(v=>moveColumn(v,c.id,-1))}>↑</button>{' '}
            <button type="button" aria-label={columnLabel(c.id)+' žemyn'} disabled={index===draft.length-1}
              onClick={()=>setDraft(v=>moveColumn(v,c.id,1))}>↓</button></td>
        </tr>)}</tbody></table>
      </div>
      {error&&<p role="alert">{error}</p>}
      <div className="em-toolbar">
        <button type="button" disabled={!!error||saving||blocked} onClick={onSave?persist:()=>{
          onApply(copyColumns(draft));setDraft(null);setNotice('Stulpelių nustatymai pritaikyti tik šiame lange.');
        }}>Taikyti stulpelius</button>
        <button type="button" onClick={cancel}>Atšaukti stulpelių pakeitimus</button>
        <button type="button" onClick={()=>{setDraft(defaultColumns());setNotice('Numatytieji parengti juodraštyje. Lentelę pakeis „Taikyti“.');}}>Numatytieji juodraštyje</button>
      </div>
      </fieldset>
    </section>}
  </div>;
}
