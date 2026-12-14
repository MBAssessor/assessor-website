import React,{useEffect,useState,useCallback,useRef} from 'react';
import {api} from './api';
import {useAuth} from './auth';
import {journalList,journalHistory,journalContent,transportLabel,processLabel,responseLabel,sourceLabel} from './emJournalContract.mjs';
import JournalColumnSettings from './JournalColumnSettings';
import EmDeclarationPreview from './EmDeclarationPreview';
import EmRecordMessages from './EmRecordMessages';
import EmTransportOriginal from './EmTransportOriginal';
import AvildaFilterPanel from './AvildaFilterPanel';
import JournalColumnResize from './JournalColumnResize';
import MessageReading from './MessageReading';
import JournalFilterProfiles from './JournalFilterProfiles';
import {defaultPrintSettings} from './emJournalPrint.mjs';
import {defaultFilters,defaultSettings,validateFilters,readFilterProfiles,activeFilters,activeSettings} from './emJournalFilterProfiles.mjs';
import {defaultColumns,copyColumns,visibleColumns,columnLabel,cellStyle} from './emJournalColumns.mjs';
import {collectFilteredPrint,requestPrintStream} from './emJournalPrintAll.mjs';
import DailyJournalPrint from './DailyJournalPrint';
import {guardDailyPrintTotal} from './emJournalPrintScope.mjs';
import './EmDeclarationJournal.css';
const date=x=>x ? new Date(x).toLocaleString('lt-LT') : '—';
const initial=defaultFilters();
const base='/api/v1/admin/em_journal';
export default function EmDeclarationJournal({onConnection,onQueue}) {
  const {me,loading}=useAuth();
  if(loading) return <p role="status">Tikrinamas vietinis seansas…</p>;
  if(!me?.id||!me?.client_id) return <p role="alert">Žurnalui būtinas aktyvus darbuotojo seansas.</p>;
  return <PersonalJournal key={me.client_id+':'+me.id} session={me} onConnection={onConnection} onQueue={onQueue}/>;
}
export function readPreferences(value,session){
  if(!value||Object.keys(value).sort().join(',')!=='actor_user_id,client_id,columns,format,revision'||
    value.format!=='em_journal_columns_v1'||value.client_id!==session.client_id||value.actor_user_id!==session.id||
    !Number.isInteger(value.revision)||value.revision<0||value.revision>2147483647||
    (value.revision===0&&value.columns!==null))throw new Error('Nepavyko patikrinti asmeninių nuostatų.');
  return {...value,columns:value.revision===0?null:copyColumns(value.columns)};
}
function PersonalJournal({session,onConnection,onQueue}){
  const [profile,setProfile]=useState(null),[problem,setProblem]=useState(''),[reload,setReload]=useState(0);
  const [filterProfiles,setFilterProfiles]=useState(null);
  useEffect(()=>{
    const control=new AbortController();let live=true;setProfile(null);setFilterProfiles(null);setProblem('');
    Promise.all([api(base+'/preferences/me',{signal:control.signal}),api(base+'/filter_profiles/me',{signal:control.signal})]).then(([columns,profiles])=>{
      const checked=readPreferences(columns,session);readFilterProfiles(profiles,session);if(live){setProfile(checked);setFilterProfiles(profiles);}})
      .catch(e=>{if(live)setProblem(e.message);});
    return()=>{live=false;control.abort();};
  },[session,reload]);
  async function save(columns){
    const value=readPreferences(await api(base+'/preferences/me',{method:'PUT',body:JSON.stringify({
      expected_revision:profile.revision,expected_client_id:session.client_id,expected_actor_user_id:session.id,columns})}),session);
    if(value.revision!==profile.revision+1||JSON.stringify(value.columns)!==JSON.stringify(columns))throw new Error('Išsaugojimo rezultatas nepatvirtintas.');
    setProfile(value);return value.columns;
  }
  if(!profile||!filterProfiles)return <section aria-label="Asmeninės žurnalo nuostatos">
    {problem?<><p role="alert">Nepavyko įkelti jūsų žurnalo nuostatų.</p><button type="button" onClick={()=>setReload(x=>x+1)}>Bandyti įkelti dar kartą</button></>:<p role="status">Įkeliamos jūsų žurnalo nuostatos…</p>}
  </section>;
  return <Journal key={reload} session={session} onConnection={onConnection} onQueue={onQueue} initialColumns={profile.columns} filterProfiles={filterProfiles} onSaveColumns={save} onReloadColumns={()=>setReload(x=>x+1)}/>;
}
export function Journal({session,initialColumns,filterProfiles,onSaveColumns,onReloadColumns,onConnection,onQueue}) {
  const selectedProfile=filterProfiles?.profiles.find(p=>p.id===filterProfiles.active_profile_id);
  const [columns,setColumns]=useState(()=>selectedProfile?.columns?copyColumns(selectedProfile.columns):initialColumns?copyColumns(initialColumns):defaultColumns());
  const [settings,setSettings]=useState(()=>filterProfiles?{...activeSettings(filterProfiles)}:defaultSettings());
  const pageSize=settings.max_records;
  const [printOpen,setPrintOpen]=useState(false),[printOptions,setPrintOptions]=useState(defaultPrintSettings);

  const [draft,setDraft]=useState(()=>filterProfiles?{...activeFilters(filterProfiles)}:initial),[filters,setFilters]=useState(()=>filterProfiles?{...activeFilters(filterProfiles)}:initial);
  const collectPrint=useCallback((signal,onProgress,{allowLarge=false}={})=>collectFilteredPrint(requestPrintStream,filters,columns,session,signal,(done,total)=>{guardDailyPrintTotal(total,allowLarge);onProgress?.(done,total);}),[filters,columns,session]);
  const [profileBusy,setProfileBusy]=useState(false);
  const columnWriter=useRef(null),columnWrite=useRef({busy:false,blocked:false});
  const [columnSaving,setColumnSaving]=useState(false),[columnProblem,setColumnProblem]=useState(''),[columnNotice,setColumnNotice]=useState('');
  const [columnResizing,setColumnResizing]=useState(false);
  const registerColumnSave=useCallback(writer=>{columnWriter.current=writer;},[]);
  async function saveColumnLayout(value){
    if(columnWrite.current.busy||columnWrite.current.blocked||profileBusy||columnResizing)throw new Error('Pirmiausia užbaikite pločio keitimą arba įkelkite išsaugotas nuostatas.');
    columnWrite.current.busy=true;setColumnSaving(true);setColumnNotice('');
    try{
      const save=columnWriter.current||onSaveColumns;
      if(!save)throw new Error('Asmeninių nuostatų išsaugojimas neprieinamas.');
      const saved=copyColumns(await save(copyColumns(value)));setColumns(saved);setColumnNotice('Stulpelių plotis išsaugotas jūsų paskyrai.');return saved;
    }catch(e){
      columnWrite.current.blocked=true;setColumnProblem(e.status===409?'Nuostatos pakeistos kitame lange. Įkelkite išsaugotas nuostatas.':'Išsaugojimas nepatvirtintas. Įkelkite išsaugotas nuostatas prieš kitą pakeitimą.');throw e;
    }finally{columnWrite.current.busy=false;setColumnSaving(false);}
  }
  const previewWidth=(id,width)=>setColumns(value=>value.map(c=>c.id===id?{...c,width}:c));
  async function commitWidth(id,width,previous){
    const value=columns.map(c=>c.id===id?{...c,width}:c);
    try{await saveColumnLayout(value);}catch{previewWidth(id,previous);}
  }
  const [verifiedTransportCopies,setVerifiedTransportCopies]=useState([]);
  const handleVerifiedReceipt=useCallback(receipt=>{
    if(receipt?.client_id!==session.client_id||receipt?.actor_user_id!==session.id)return;
    setVerifiedTransportCopies(previous=>[...previous.filter(item=>!(item.record_id===receipt.record_id&&item.submission_id===receipt.submission_id&&item.source_message_id===receipt.source_message_id)),receipt]);
  },[session.client_id,session.id]);
  const [windowView,setWindowView]=useState('journal');
  const windowBar=useRef(null);
  useEffect(()=>{windowBar.current?.scrollIntoView?.({block:'nearest'});},[windowView]);
  const [focusedRow,setFocusedRow]=useState(null),[messageRecord,setMessageRecord]=useState(null);
  const [recordWindows,setRecordWindows]=useState([]),[windowNotice,setWindowNotice]=useState('');
  function openMessages(row){setFocusedRow(row);setMessageRecord(row);setRid(row.id);setWindowView('messages');}
  function openDeclaration(row){
    if(!row)return;
    if(!recordWindows.some(r=>r.id===row.id)&&recordWindows.length>=8){setWindowNotice('Atverta 8 deklaracijų. Uždarykite vieną kortelę prieš atverdami kitą.');return;}
    setRecordWindows(rows=>rows.some(r=>r.id===row.id)?rows:[...rows,{...row}]);setWindowNotice('');setWindowView('record-'+row.id);
  }
  function closeDeclaration(id){setRecordWindows(rows=>rows.filter(r=>r.id!==id));if(windowView==='record-'+id)setWindowView('journal');}
  const [filterOpen,setFilterOpen]=useState(false);
  const [filterProblem,setFilterProblem]=useState('');
  const [offset,setOffset]=useState(0),[refresh,setRefresh]=useState(0);
  const [list,setList]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [rid,setRid]=useState(null),[history,setHistory]=useState(null),[sid,setSid]=useState(null);
  const [collapsedSubmissions,setCollapsedSubmissions]=useState([]);
  useEffect(()=>{setCollapsedSubmissions([]);},[rid]);
  const [readingReload,setReadingReload]=useState(0);
  const [msg,setMsg]=useState(null),[content,setContent]=useState(null);
  const [detailError,setDetailError]=useState(''),[detailBusy,setDetailBusy]=useState(false);
  const [contentError,setContentError]=useState(''),[contentBusy,setContentBusy]=useState(false);
  useEffect(()=>{
    const control=new AbortController();let live=true;
    setBusy(true);setError('');setList(null);setFocusedRow(null);
    const query=new URLSearchParams({...filters,offset:String(offset),limit:String(pageSize),record_window:settings.record_window});
    for(const [key,value] of [...query]) if(!value) query.delete(key);
    api(base+'?'+query,{signal:control.signal}).then(x=>{
      if(live) setList(journalList(x,session,filters.reading,settings.record_window));
    }).catch(e=>{if(live) setError(e.message);}).finally(()=>{if(live)setBusy(false);});
    return()=>{live=false;control.abort();};
  },[filters,offset,refresh,session,pageSize,settings.record_window]);
  useEffect(()=>{
    setHistory(null);setSid(null);setMsg(null);setContent(null);setDetailError('');
    if(rid===null){setDetailBusy(false);return;}
    const control=new AbortController();let live=true;setDetailBusy(true);
    api(base+'/'+rid+'/submissions',{signal:control.signal}).then(x=>{
      if(live){const h=journalHistory(x,session,rid);setHistory(h);
        const first=h.items.find(t=>t.messages.length)||h.items[0];setSid(first?.submission_id??null);setMsg(first?.messages[0]??null);}
    }).catch(e=>{if(live)setDetailError(e.message);}).finally(()=>{if(live)setDetailBusy(false);});
    return()=>{live=false;control.abort();};
  },[rid,session,readingReload]);
  useEffect(()=>{
    setContent(null);setContentError('');
    if(!msg||sid===null||rid===null){setContentBusy(false);return;}
    const control=new AbortController();let live=true;setContentBusy(true);
    api(base+'/'+rid+'/submissions/'+sid+'/messages/'+msg.id,{signal:control.signal}).then(x=>{
      if(live)setContent(journalContent(x,session,rid,sid,msg));
    }).catch(e=>{if(live)setContentError(e.message);}).finally(()=>{if(live)setContentBusy(false);});
    return()=>{live=false;control.abort();};
  },[rid,sid,msg,session]);
  const viewHistory=history?.record_id===rid?history:null;
  const selected=viewHistory?.items.find(t=>t.submission_id===sid);
  const viewContent=content?.record_id===rid&&content?.submission_id===sid&&content?.id===msg?.id?content:null;
  const record=messageRecord?.id===rid?messageRecord:list?.items.find(r=>r.id===rid);
  function applyFilter(event){
    event.preventDefault();if(profileBusy)return;
    try{
      const value=validateFilters(draft);setFilterProblem('');setOffset(0);setFilters(value);
    }catch{setFilterProblem('Patikrinkite filtrą: pradžios data turi būti ne vėlesnė už pabaigos datą, datos turi būti galiojančios. Ankstesnė atranka nepakeista.');}
  }
  const shown=visibleColumns(columns);
  const personalReading=selected?.messages.find(m=>m.id===msg?.id)?.reading;
  function confirmedReading(reading){
    if(filters.reading!=='all'){setRefresh(x=>x+1);return;}
    setHistory(h=>h?.record_id===rid?{...h,items:h.items.map(t=>t.submission_id===sid?{...t,
      messages:t.messages.map(m=>m.id===msg.id?{...m,reading}:m)}:t)}:h);
    setList(l=>l?{...l,items:l.items.map(r=>r.id===rid&&r.transport.submission_id===sid&&r.response.id===msg.id?
      {...r,response:{...r.response,reading}}:r)}:l);
  }
  const readBadge=reading=><span className={'em-reading '+(reading.is_read?'is-read':'is-unread')}>{reading.is_read?'Skaityta':'Neskaityta'}</span>;
  function cell(r,id){
    switch(id){
      case 'open':return <button type="button" onClick={()=>openMessages(r)}>Atverti #{r.id}</button>;
      case 'lrn':return r.lrn||'—';
      case 'mrn':return r.mrn||'—';
      case 'type':return r.record_type;
      case 'created':return date(r.created_at);
      case 'transport':return <>{transportLabel(r.transport)}<small>Siuntimas: {r.transport.submission_id??'—'} · {sourceLabel(r.transport)}</small></>;
      case 'response':return <>{responseLabel(r)}<small>Pranešimas: {r.response.id??'—'}</small>{r.response.id!==null&&readBadge(r.response.reading)}</>;
      case 'process':return processLabel(r);
      case 'consignor':return r.consignor||'—';
      case 'consignee':return r.consignee||'—';
      case 'declarant':return r.declarant||'—';
      case 'carrier':return <span title={r.carrier_source==='schema_unavailable'?'Šioje kopijoje vežėjo duomenų laukas dar neprieinamas.':'Vežėjas iš deklaracijoje išsaugotų dalyvio duomenų.'}>{r.carrier||'—'}</span>;
      case 'office':return r.customs_office_code||'—';
      case 'responseDate':return date(r.response.created_at);
      default:throw new Error('Nežinomas žurnalo stulpelis.');
    }
  }
  return <section className="em-panel em-journal" aria-label="Deklaracijų žurnalas">
    <nav ref={windowBar} className="em-open-windows" aria-label="Atverti EM langai">
      <button type="button" aria-pressed={windowView==='journal'} onClick={()=>setWindowView('journal')}>EM žurnalas</button>
      {rid!==null&&<span><button type="button" aria-pressed={windowView==='messages'} onClick={()=>setWindowView('messages')}>Pranešimų žurnalas · {record?.lrn||'#'+rid}</button><button type="button" aria-label="Uždaryti pranešimų žurnalą" onClick={()=>{setRid(null);setMessageRecord(null);setWindowView('journal');}}>×</button></span>}
      {recordWindows.map(r=><span key={r.id}><button type="button" aria-pressed={windowView==='record-'+r.id} onClick={()=>setWindowView('record-'+r.id)}>Deklaracija · {r.lrn||'#'+r.id}</button><button type="button" aria-label={`Uždaryti deklaraciją #${r.id}`} onClick={()=>closeDeclaration(r.id)}>×</button></span>)}
    </nav>
    {windowNotice&&<p role="status">{windowNotice}</p>}
    <div className="em-window-page" hidden={windowView!=='journal'}>
    <div className="em-native-ribbon">
      <div className="em-native-group" role="group" aria-label="Veiksmai">
        <a href="/client/declarations/new" className="em-native-command"><span aria-hidden="true">📄</span>Naujas</a>
        <button className="em-native-command" type="button" disabled={!focusedRow} onClick={()=>openDeclaration(focusedRow)}><span aria-hidden="true">✎</span>Peržiūra</button>
        <button className="em-native-command" type="button" disabled title="Deklaracijų šalinimas EM žurnale neprijungtas"><span aria-hidden="true">✕</span>Pašalinti</button>
        <button className="em-native-command" type="button" onClick={onQueue}><span aria-hidden="true">▤</span>Veiksmai</button>
        <button className="em-native-command" type="button" disabled={busy||profileBusy} onClick={()=>{setPrintOptions({...defaultPrintSettings(),...settings.print_settings});setPrintOpen(true);}}><span aria-hidden="true">▣</span>Ataskaitos</button>
        <span className="em-ribbon-caption">Veiksmai</span>
      </div>
      <div className="em-native-group" role="group" aria-label="MDAS/NTKS">
        <button className="em-native-command" type="button" disabled={busy} onClick={()=>setRefresh(x=>x+1)}><span aria-hidden="true">⟳</span>Atnaujinti</button>
        <button className="em-native-command" type="button" disabled title="TODO: automatinė muitinės sinchronizacija šiame žurnale neprijungta"><span aria-hidden="true">⇅</span>Sinchronizuoti</button>
        <button className="em-native-command" type="button" onClick={onConnection}><span aria-hidden="true">⚙</span>Parametrai</button>
        <span className="em-ribbon-caption">MDAS/NTKS</span>
      </div>
    <div className="em-journal-controls">
      <div className="em-list-ribbon" role="group" aria-label="Sąrašas">
        <button type="button" disabled={profileBusy} aria-expanded={filterOpen} aria-controls="em-journal-filters" onClick={()=>setFilterOpen(x=>!x)}>
          <span aria-hidden="true" className="em-filter-funnel">▽</span>Filtras</button>
        <label>Pranešimai<select disabled={profileBusy} aria-label="Pranešimų skaitymas" value={filters.reading} onChange={e=>{
          const reading=e.target.value;setOffset(0);setDraft(d=>({...d,reading}));setFilters(f=>({...f,reading}));
        }}><option value="all">Visi</option><option value="unread">Neskaityti</option><option value="read">Skaityti</option></select></label>
        {filterProfiles&&<JournalFilterProfiles session={session} initialDocument={filterProfiles} filters={filters} settings={settings} columns={columns} onCollectPrint={collectPrint} printScope={{filters,total:list?.total??null}} onBusy={setProfileBusy} onRegisterColumnSave={registerColumnSave} onSaveDefaultColumns={onSaveColumns} disabled={columnSaving||columnResizing||!!columnProblem}
          onApply={(values,options=defaultSettings(),profileColumns=null)=>{setOffset(0);setDraft({...values});setFilters({...values});setSettings({...options});setColumns(profileColumns?copyColumns(profileColumns):initialColumns?copyColumns(initialColumns):defaultColumns());}}/>}
        <span className="em-ribbon-caption">Sąrašas</span>
      </div>
      <JournalColumnSettings value={columns} onApply={v=>setColumns(copyColumns(v))} onSave={saveColumnLayout} onReload={onReloadColumns}/>
      <details className="em-journal-help"><summary>Žurnalo pagalba</summary>
        <p>Transportas, gautas pranešimas ir proceso būsena vertinami atskirai. MRN, prisijungimas ar HTTP atsakymas nepatvirtina deklaracijos priėmimo. Lentelėje rodomas naujausias siuntimas ir tik jo atsakymas; ankstesni — atvėrus deklaracijos istoriją. Skaitymo žymos yra asmeninės. Vien atvėrimas jų nekeičia; jos nėra muitinės patvirtinimas.</p>
        <p>Datos filtruojamos pagal UTC, o lentelėje rodomos vietos laiku. Slenkant lentelę pirmi du matomi stulpeliai lieka vietoje. {onSaveColumns?'Stulpelių nustatymai išsaugomi jūsų paskyrai.':'Stulpelių nustatymai galioja tik šiame lange.'}</p>
        <p>Skaitymo filtras tikrina lentelėje rodomą naujausią susietą gautą pranešimą pagal jūsų žymas. Deklaracijos be tokio atsakymo rodomos tik pasirinkus „Visi“. Ankstesni pranešimai matomi istorijoje.</p>
      </details>
    </div>
    </div>
    {printOpen&&<DailyJournalPrint filters={filters} total={list?.total??null} busy={busy} value={printOptions} onChange={setPrintOptions} onCollect={collectPrint} onClose={()=>setPrintOpen(false)} onApply={values=>{setOffset(0);setList(null);setDraft({...values});setFilters({...values});}}/>}
    <p className="em-native-connection">Prisijungta prie Web Assessor</p>
    <form id="em-journal-filters" hidden={!filterOpen} className="em-advanced-filters" onSubmit={applyFilter}>
      <fieldset disabled={profileBusy} className="em-profile-filter-fields">
        <AvildaFilterPanel value={draft} busy={profileBusy} onChange={value=>{setDraft(value);setFilterProblem('');}}/>
        <details><summary>Rūšiavimas</summary><div className="em-toolbar">
          <label>Rikiuoti<select value={draft.sort} onChange={e=>setDraft(d=>({...d,sort:e.target.value}))}>
            <option value="last_message_at">Paskutinio susieto atsakymo data</option><option value="created_at">Sukūrimo data</option><option value="updated_at">Keitimo data</option><option value="lrn">LRN</option><option value="mrn">MRN</option>
          </select></label>
          <label>Kryptis<select value={draft.direction} onChange={e=>setDraft(d=>({...d,direction:e.target.value}))}><option value="desc">Mažėjančiai</option><option value="asc">Didėjančiai</option></select></label>
        </div></details>
        <div className="em-toolbar">
          <button type="submit" disabled={busy}>Taikyti filtrą</button>
          <button type="button" disabled={busy} onClick={()=>{setDraft({...filters});setFilterProblem('');}}>Atkurti taikomą filtrą</button>
          <span>Pakeitimai taikomi paspaudus „Taikyti filtrą“. Profilis automatiškai neperrašomas.</span>
        </div>
        {filterProblem&&<p role="alert">{filterProblem}</p>}
      </fieldset>
    </form>
    {columnSaving&&<p role="status">Išsaugomas stulpelio plotis…</p>}{columnNotice&&<p role="status">{columnNotice}</p>}
    {columnProblem&&<p role="alert">{columnProblem} <button type="button" onClick={onReloadColumns}>Įkelti išsaugotas nuostatas</button></p>}
    {busy&&<p role="status">Įkeliamos deklaracijos…</p>}{error&&<p role="alert">{error}</p>}
    {list&&<>{settings.show_count&&<p role="status">Rasta: {list.total}. Rodoma nuo {list.items.length?(settings.record_window==='last'?Math.max(list.total-offset-pageSize,0)+1:offset+1):0} iki {list.items.length?(settings.record_window==='last'?list.total-offset:offset+list.items.length):0}.</p>}
      {!list.items.length&&<p>Pagal pasirinktą filtrą įrašų nėra.</p>}
      {!!list.items.length&&<div className="em-grid-scroll" tabIndex={0} aria-label="Deklaracijų lentelė">
        <table className="em-table em-configurable-table" style={{width:shown.reduce((sum,c)=>sum+c.width,0),'--em-first-width':(shown[0]?.width||0)+'px'}}>
        <caption className="em-sr-only">Deklaracijos ir atskiros būsenų kilmės</caption>
        <colgroup>{shown.map(c=><col key={c.id} style={{width:c.width}}/>)}</colgroup>
        <thead><tr>{shown.map(c=><th scope="col" key={c.id} style={cellStyle(c)}><span className="em-column-title">{columnLabel(c.id)}</span><JournalColumnResize label={columnLabel(c.id)} width={c.width} disabled={profileBusy||columnSaving||columnResizing||!!columnProblem} onResizing={setColumnResizing} onPreview={width=>previewWidth(c.id,width)} onCommit={(width,previous)=>commitWidth(c.id,width,previous)}/></th>)}</tr></thead>
        <tbody>{list.items.map(r=><tr key={r.id} tabIndex={0} aria-selected={focusedRow?.id===r.id} onFocus={event=>{if(event.target===event.currentTarget)setFocusedRow(r);}} onClick={()=>setFocusedRow(r)} onDoubleClick={event=>{if(!event.target.closest('button,a,input,select,textarea'))openMessages(r);}} onKeyDown={event=>{
          if(event.target!==event.currentTarget||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
          if(event.key==='Enter'){event.preventDefault();openMessages(r);}
          if(event.key===' '){event.preventDefault();setFocusedRow(r);}
          const row=event.currentTarget;
          const next=event.key==='ArrowDown'?row.nextElementSibling:event.key==='ArrowUp'?row.previousElementSibling:event.key==='Home'?row.parentElement?.firstElementChild:event.key==='End'?row.parentElement?.lastElementChild:null;
          if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){event.preventDefault();next?.focus();}
        }}>
          {shown.map(c=><td key={c.id} style={cellStyle(c)}>{cell(r,c.id)}</td>)}
        </tr>)}</tbody></table></div>}
      <div className="em-toolbar">
        <button type="button" disabled={busy||offset===0} onClick={()=>setOffset(x=>Math.max(0,x-pageSize))}>Ankstesni</button>
        <button type="button" disabled={busy||offset+pageSize>=list.total} onClick={()=>setOffset(x=>x+pageSize)}>Kiti</button>
      </div></>}
    <p className="em-journal-row-help">Spustelėkite eilutę ir pasirinkite „Peržiūra“ deklaracijai. Dukart spustelėkite eilutę arba paspauskite Enter pranešimų žurnalui.</p>
    </div>
    {recordWindows.map(r=><section key={r.id} hidden={windowView!=='record-'+r.id} className="em-window-page em-record-window" aria-label={`Deklaracijos #${r.id} langas`}>
      <div className="em-toolbar"><button type="button" onClick={()=>setWindowView('journal')}>Grįžti į EM žurnalą</button><button type="button" onClick={()=>openMessages(r)}>Pranešimų žurnalas</button><button type="button" onClick={()=>closeDeclaration(r.id)}>Uždaryti deklaraciją</button></div>
      <EmDeclarationPreview record={r} session={session}/>
    </section>)}
    {rid!==null&&<section hidden={windowView!=='messages'} className="em-journal-detail em-window-page" aria-label="Deklaracijos pranešimų istorija">
      <h4>Deklaracija #{rid} · {record?.lrn||'LRN nenurodytas'}</h4>
      <div className="em-toolbar"><button type="button" onClick={()=>setWindowView('journal')}>Grįžti į EM žurnalą</button><button type="button" disabled={!record} onClick={()=>openDeclaration(record)}>Atverti deklaraciją šalia</button></div>
      <h5>Pateikimų pranešimai</h5>
      {detailBusy&&<p role="status">Įkeliama siuntimų istorija…</p>}{detailError&&<p role="alert">{detailError}</p>}
      {viewHistory&&!viewHistory.items.length&&<p>Deklaracijos siuntimų nėra. Įrašai pagal LRN neieškomi.</p>}
      {viewHistory&&!!viewHistory.items.length&&<div className="em-journal-split">
        <nav aria-label="Konkretūs siuntimai" tabIndex={0}>{viewHistory.items.map(t=><div key={t.submission_id} className="em-message-tree-branch"><div className="em-message-tree-heading"><button type="button" className="em-message-tree-toggle"
          aria-label={`${collapsedSubmissions.includes(t.submission_id)?'Išskleisti':'Suskleisti'} siuntimo #${t.submission_id} pranešimus`}
          aria-expanded={!collapsedSubmissions.includes(t.submission_id)} aria-controls={`em-submission-${rid}-${t.submission_id}-messages`}
          onClick={()=>setCollapsedSubmissions(ids=>ids.includes(t.submission_id)?ids.filter(id=>id!==t.submission_id):[...ids,t.submission_id])}><span aria-hidden="true">{collapsedSubmissions.includes(t.submission_id)?'▸':'▾'}</span></button><button type="button"
          aria-current={sid===t.submission_id?'true':undefined}
          onClick={()=>{setContent(null);setMsg(t.messages[0]??null);setSid(t.submission_id);}}>
          Siuntimas #{t.submission_id} · versijos duomenys #{t.dataset_id}<small>{date(t.created_at)} · {transportLabel(t)}</small>
        </button></div><ul id={`em-submission-${rid}-${t.submission_id}-messages`} hidden={collapsedSubmissions.includes(t.submission_id)}>{t.messages.map(m=><li key={m.id}><button type="button" aria-pressed={sid===t.submission_id&&msg?.id===m.id}
          onClick={()=>{setContent(null);setSid(t.submission_id);setMsg(m);}}>#{m.id} · {m.message_type||'Tipas nežinomas'} · {m.direction==='inbound'?'Gautas':'Išsiunčiamas'} · {date(m.created_at)}</button> {readBadge(m.reading)}</li>)}</ul></div>)}</nav>
        <div className="em-message-content" role="region" aria-label="Pasirinkto siuntimo pranešimo peržiūra" tabIndex={0}><h5>Siuntimo #{sid} pranešimai</h5>
          {selected&&!selected.messages.length&&<p>Šio konkretaus siuntimo pranešimų nėra.</p>}
          {contentBusy&&<p role="status">Įkeliamas pasirinkto pranešimo turinys…</p>}
          {contentError&&<p role="alert">{contentError}</p>}
          {viewContent&&<section aria-label="Pasirinkto pranešimo turinys"><p>Pranešimas #{viewContent.id} · siuntimas #{viewContent.submission_id}</p>
            {personalReading&&<MessageReading key={[session.client_id,session.id,rid,sid,msg.id,personalReading.revision].join(':')}
              session={session} rid={rid} sid={sid} message={viewContent} reading={personalReading}
              onChanged={confirmedReading} onReload={()=>setReadingReload(x=>x+1)}/>}
            <p className="em-hash">SHA-256: {viewContent.sha256}</p><pre>{viewContent.payload_text}</pre>
            <p>Atvaizduojamas saugomas tekstas. XML turinys nevykdomas.</p>
            {msg?.direction==='inbound'&&<EmTransportOriginal key={[session.client_id,session.id,rid,sid,msg.id].join(':')} recordId={rid} submissionId={sid} messageId={msg.id} direction={msg.direction} session={session} onLinked={handleVerifiedReceipt}/>}
          </section>}
        </div></div>}
      <details className="em-archive-copies" key={`archive-${session.client_id}-${session.id}-${rid}`}>
        <summary>Archyvo pranešimai ir originalai</summary>
        <EmRecordMessages key={[session.client_id,session.id,rid,verifiedTransportCopies.filter(item=>item.record_id===rid).map(item=>item.archive_message_id).sort().join(',')].join(':')} recordId={rid} session={session} verifiedTransportCopies={verifiedTransportCopies}/>
      </details>
    </section>}
  </section>;
}
