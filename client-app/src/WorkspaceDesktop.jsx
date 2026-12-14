import InstructionStartupNotices from './InstructionStartupNotices.jsx';
import React, {useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {Link, UNSAFE_NavigationContext, useLocation, useNavigate} from 'react-router-dom';
import {useAuth} from './auth';
import {WorkWindowContext} from './WorkWindowContext';
import {emptyWorkWindows, openWorkWindow, closeWorkWindow, workHref, workLocation, workIdentity, workOwner} from './workspaceWindows';
import {CUSTOMS_SAVE_LABEL, customsSaveState, requestCustomsSave, handleCustomsSaveKey} from './customsSaveActions';
import './WorkspaceTheme.css';

const staff = ['admin','manager'];
export default function WorkspaceDesktop(props) {
 const {me,loading,logout}=useAuth();
 if(loading)return <div className="login-loading" aria-busy="true"/>;
 if(!me)return props.children;
 return <DesktopSession key={workOwner(me)} {...props} me={me} logout={logout}/>;
}

function WindowPanel({item,active,children,open,close,guards,roots,onGuardChange}) {
 const rootRef=useRef(null), changed=useRef(new Set()), position=useRef({x:0,y:0,focus:null});
 const parentNavigation=useContext(UNSAFE_NavigationContext);
 const registerGuard=useCallback((token,value)=>{
  let entries=guards.current.get(item.id);
  if(!entries){entries=new Map();guards.current.set(item.id,entries);}
  if(value)entries.set(token,value);else entries.delete(token);
  onGuardChange();
 },[guards,item.id,onGuardChange]);
 useLayoutEffect(()=>{
  roots.current.set(item.id,{rootRef,changed,position});
  return()=>{roots.current.delete(item.id);guards.current.delete(item.id);};
 },[item.id,roots,guards]);
 useLayoutEffect(()=>{
  if(!active)return;
  window.scrollTo(position.current.x,position.current.y);
  const node=position.current.focus;
  if(node?.isConnected&&rootRef.current?.contains(node))node.focus({preventScroll:true});
 },[active]);
 const navigator=useMemo(()=>({...parentNavigation.navigator,
  push:(to,state)=>open({...to,state},{sourceId:item.id}),
  replace:(to,state)=>open({...to,state},{sourceId:item.id,replace:true}),
 }),[parentNavigation.navigator,open,item.id]);
 const navigation=useMemo(()=>({...parentNavigation,navigator}),[parentNavigation,navigator]);
 const context=useMemo(()=>({id:item.id,active,rootRef,registerGuard,
  openWindow:(to,options={})=>open(to,{...options,sourceId:item.id}),closeWindow:()=>close(item.id),
 }),[item.id,active,registerGuard,open,close]);
 function track(e){
  const node=e.target;
  if(!node.matches?.('input,textarea,select')||node.type==='hidden'||node.readOnly||node.disabled)return;
  if(node.closest('[data-workspace-managed="true"]')&&!node.closest('dialog,[role="dialog"]'))return;
  changed.current.add(node);
 }
 return <WorkWindowContext.Provider value={context}><UNSAFE_NavigationContext.Provider value={navigation}>
  <section ref={rootRef} id={item.id} className="desktop-work-panel desktop-page" hidden={!active} inert={!active?true:undefined}
   aria-label="Darbo lango turinys" onChangeCapture={track} onInputCapture={track} onFocusCapture={e=>{if(active)position.current.focus=e.target;}}>
   {React.cloneElement(children,{location:item.location})}
  </section>
 </UNSAFE_NavigationContext.Provider></WorkWindowContext.Provider>;
}

function DesktopSession({children,menus,titleFor,copyAdapter,me,logout}) {
 const location=useLocation(),navigate=useNavigate(),navigation=useContext(UNSAFE_NavigationContext);
 const initial=()=>openWorkWindow(emptyWorkWindows(),workLocation(location));
 const [state,setState]=useState(initial),stateRef=useRef(state);
 const guards=useRef(new Map()),roots=useRef(new Map()),header=useRef(null),chrome=useRef(null);
 const canCloseRef=useRef(()=>false);
 const [menu,setMenu]=useState(null),[error,setError]=useState(''),[saveState,setSaveState]=useState(()=>customsSaveState(null));
 const [,setGuardVersion]=useState(0);
 const onGuardChange=useCallback(()=>setGuardVersion(value=>value+1),[]);
 const commit=useCallback(next=>{
  // Capture before React hides the outgoing panel. A layout-effect cleanup
  // runs too late: hiding a tall document may already clamp window.scrollY.
  if(stateRef.current.activeId!==next.activeId){
   const previous=roots.current.get(stateRef.current.activeId);
   if(previous)previous.position.current={...previous.position.current,x:window.scrollX,y:window.scrollY};
  }
  stateRef.current=next;setState(next);return next;
 },[]);
 const updateURL=useCallback((next,replace=false)=>{
  const current=next.windows.find(item=>item.id===next.activeId);
  navigate(current?workHref(current.location):'/',{replace});
 },[navigate]);
 const open=useCallback((to,options={})=>{
  try{
   const current=stateRef.current;
   const activate=!options.sourceId||current.activeId===options.sourceId;
   const target=workLocation(to,navigation.basename);
   const source=current.windows.find(item=>item.id===options.sourceId);
   // Only an explicit successful-write callback may retire its own editor
   // before React has flushed that editor's final clean guard state.
   if(options.replace&&source&&source.identity!==workIdentity(target)&&!options.saved&&!canCloseRef.current([source.id]))return false;
   const next=commit(openWorkWindow(current,target,{...options,activate}));
   setMenu(null);setError(next.error);
   if(!next.error&&activate)updateURL(next,options.replace);
   return !next.error;
  }catch(e){setError(e.message);return false;}
 },[commit,navigation.basename,updateURL]);
 const check=useCallback(id=>{
  const entries=[...(guards.current.get(id)?.values()||[])];
  const panel=roots.current.get(id),root=panel?.rootRef.current;
  // React portal events still bubble through this panel. Connected tracked
  // controls belong to it even when a modal lives outside the panel DOM.
  const fallback=panel?[...panel.changed.current].some(node=>node.isConnected):false;
  return {pending:entries.some(entry=>entry.busy||entry.pending),dirty:fallback||entries.some(entry=>entry.dirty)||!!root?.querySelector('[data-dirty="true"]')};
 },[]);
 const canClose=useCallback(ids=>{
  const checks=ids.map(check);
  if(checks.some(value=>value.pending)){setError('Šiame lange vyksta išsaugojimas arba dar nežinoma jo baigtis. Palaukite ir sutikrinkite rezultatą prieš uždarydami.');return false;}
  return !checks.some(value=>value.dirty)||window.confirm('Yra pakeistų laukų. Jei jų neišsaugojote, pakeitimai bus prarasti. Uždaryti?');
 },[check]);
 canCloseRef.current=canClose;
 const close=useCallback(id=>{
  if(!canClose([id]))return false;
  const previous=stateRef.current,next=commit(closeWorkWindow(previous,id));
  if(previous.activeId===id)updateURL(next,true);
  return true;
 },[canClose,commit,updateURL]);
 useEffect(()=>{
  const previous=stateRef.current;
  const target=workLocation(location),active=previous.windows.find(item=>item.id===previous.activeId);
  if(active&&workHref(active.location)===workHref(target)||!active&&target.pathname==='/')return;
  const next=commit(openWorkWindow(previous,target));
  setMenu(null);setError(next.error);
  if(next.error)updateURL(previous,true);
 },[location,commit,updateURL]);
 useEffect(()=>{
  const before=e=>{if(stateRef.current.windows.some(item=>{const c=check(item.id);return c.dirty||c.pending;})){e.preventDefault();e.returnValue='';}};
  window.addEventListener('beforeunload',before);return()=>window.removeEventListener('beforeunload',before);
 },[check]);
 useEffect(()=>{
  if(!header.current)return;
  const node=header.current;
  const measure=()=>{if(node.isConnected)document.documentElement.style.setProperty('--workspace-top',`${node.getBoundingClientRect().height}px`);};
  const observer=new ResizeObserver(measure);observer.observe(node);measure();
  return()=>{observer.disconnect();document.documentElement.style.removeProperty('--workspace-top');};
 },[]);
 useEffect(()=>{
  const outside=e=>{if(!chrome.current?.contains(e.target))setMenu(null);};
  const key=e=>{
   const root=roots.current.get(stateRef.current.activeId)?.rootRef.current;
   const result=handleCustomsSaveKey(e,root);
   if(result.matched&&!result.handled&&result.reason)setError(result.reason);
   if(e.key==='Escape')setMenu(null);
  };
  document.addEventListener('pointerdown',outside);document.addEventListener('keydown',key);
  return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',key);};
 },[]);
 useEffect(()=>{
  const refresh=()=>{const next=customsSaveState(roots.current.get(stateRef.current.activeId)?.rootRef.current);setSaveState(prev=>prev.state===next.state&&prev.form===next.form&&prev.reason===next.reason?prev:next);};
  const observer=new MutationObserver(refresh);
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['data-customs-save-state','data-customs-save-form','data-customs-save-reason','open','hidden','inert']});
  refresh();return()=>observer.disconnect();
 },[state.activeId]);
 function follow(e,to){if(e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;e.preventDefault();open(to);}
 function save(source,opener){const result=requestCustomsSave(roots.current.get(stateRef.current.activeId)?.rootRef.current,{source,opener});if(!result.handled)setError(result.reason);else{setError('');setMenu(null);}}
 async function leave(){if(!canClose(stateRef.current.windows.map(item=>item.id)))return;try{await logout();navigate('/login',{replace:true});}catch(e){setError(e.message);}}
 const active=state.windows.find(item=>item.id===state.activeId),title=active?titleFor(active.location.pathname,active.location.search):'Darbo aplinka';
 const root=roots.current.get(state.activeId)?.rootRef.current;
 const link=(to,label,text)=> <Link to={to} title={label} aria-label={label} onClick={e=>follow(e,to)}>{text}</Link>;
 return <div className="assessor-desktop">
  <div className="desktop-work-header" ref={header}><header ref={chrome} className="desktop-chrome">
   <div className="desktop-title"><span className="desktop-mark" aria-hidden="true">A</span><span>Web Assessor</span><span className="desktop-account">{me.email}</span><button onClick={leave}>Atsijungti</button></div>
   <nav className="desktop-menu" aria-label="Pagrindinis meniu">{menus.map((group,index)=><div className="desktop-menu-group" key={group.label}>
    <button aria-expanded={menu===index} onClick={()=>setMenu(menu===index?null:index)}>{group.label}</button>
    {menu===index&&<div className="desktop-menu-popup">{group.items.filter(([, ,roles])=>!roles||roles.includes(me.role_name)).map(([label,to,,copyMode,action])=>to?<Link key={label} to={to} onClick={e=>follow(e,to)}>{label}</Link>:<button key={label} disabled={action==='save'?!saveState.enabled:!copyMode||!copyAdapter?.available(root)?.enabled} onClick={e=>{if(action==='save')save('menu',e.currentTarget);else if(!copyAdapter?.open(copyMode,e.currentTarget,root))setError(copyAdapter?.available(root)?.reason||'Veiksmas neprieinamas.');setMenu(null);}}>{label}</button>)}</div>}
   </div>)}</nav>
   <div className="desktop-tools" aria-label="Įrankių juosta">
    {link('/declarations/new','Nauja deklaracija',<svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24"><path fill="currentColor" d="M11 4h2v16h-2zM4 11h16v2H4z"/></svg>)}{link('/records-archive','Deklaracijų archyvas',<svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" d="M4 4h16v5H4zM5 9v11h14V9M9 13h6v3H9z"/></svg>)}
    <button className="desktop-save" disabled={!saveState.enabled} title={saveState.enabled?CUSTOMS_SAVE_LABEL:saveState.reason} aria-label={CUSTOMS_SAVE_LABEL} onClick={e=>save('toolbar',e.currentTarget)}><svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24"><path fill="currentColor" d="M3 2h15l4 4v16H2V2h1zm3 1v7h11V3H6zm0 11v7h12v-7H6z"/><path fill="white" d="M13 4h3v5h-3z"/></svg></button>
    <button disabled title="Spausdinimas šioje juostoje dar neprijungtas"><svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" d="M6 3h12v6H6zM5 14h14v7H5zM5 9H4a2 2 0 0 0-2 2v4h3M19 9h1a2 2 0 0 1 2 2v4h-3M9 18h6"/></svg></button>{link('/declarations/xml','Peržiūrėti XML','XML')}
    {staff.includes(me.role_name)&&link('/admin/submissions-monitor','EM-Vartai',<svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24"><path fill="currentColor" d="M3 7h13l-3-3 1.4-1.4L20.8 9 14.4 15.4 13 14l3-3H3zM21 17H8l3 3-1.4 1.4L3.2 15l6.4-6.4L11 10l-3 3h13z"/></svg>)}{link('/reference-data','Žinynai ir klasifikatoriai',<svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" d="M4 5h4v14H4zM10 3h4v16h-4zM16 6h4v13h-4zM3 21h18"/></svg>)}
    <button disabled={!active} title="Uždaryti darbo langą" aria-label="Uždaryti darbo langą" onClick={()=>close(state.activeId)}><svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="1.8"/><path d="M7 12h10" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"/></svg></button>
   </div>
  </header>
  <InstructionStartupNotices me={me}/>
  <div className="desktop-work-tabs" aria-label="Darbo langai"><Link to="/" onClick={e=>follow(e,'/')} className={!active?'active':''}>Darbo aplinka</Link>
   {state.windows.map(item=><div key={item.id} className={'desktop-work-tab '+(item.id===state.activeId?'active':'')}>
    <button aria-current={item.id===state.activeId?'page':undefined} aria-controls={item.id} onClick={()=>{commit({...stateRef.current,activeId:item.id,recent:[...stateRef.current.recent.filter(id=>id!==item.id),item.id]});updateURL(stateRef.current);}}>{titleFor(item.location.pathname,item.location.search)}{/\/(?:drafts|orders|records|projects)\/\d+$/.test(item.location.pathname)?' #'+item.location.pathname.split('/').at(-1):''}{check(item.id).dirty?' *':''}</button>
    <button className="desktop-tab-close" aria-label={'Uždaryti '+titleFor(item.location.pathname,item.location.search)} onClick={()=>close(item.id)}>×</button>
   </div>)}<span className="desktop-window-count">{state.windows.length}/8</span>
  </div></div>
  {error&&<div className="desktop-work-error" role="alert">{error}<button onClick={()=>setError('')} aria-label="Paslėpti pranešimą">×</button></div>}
  <main className={active?'desktop-work-main':'desktop-canvas'} aria-label={title}>
   {state.windows.map(item=><WindowPanel key={item.id} item={item} active={item.id===state.activeId} open={open} close={close} guards={guards} roots={roots} onGuardChange={onGuardChange}>{children}</WindowPanel>)}
  </main>
  <footer className="desktop-status"><span>Prisijungta prie Web Assessor</span><span>{title} · {state.windows.length}/8 langų</span></footer>
 </div>;
}
