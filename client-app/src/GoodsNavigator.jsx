import {goodsSummary} from './goodsSummary';
import React,{useEffect,useState,useRef} from 'react';

// All item editors stay mounted: changing the selected item never edits the tree.
export default function GoodsNavigator({path,rows,children,tag='GoodsItem',onAdd,canAdd=false,onCopy}) {
 const [selected,setSelected]=useState(0),[query,setQuery]=useState('');
 const summaries=rows.map(({n},index)=>({...goodsSummary(n),index}));
 const normalize=value=>String(value).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
 const filtered=summaries.filter(item=>normalize([item.number,item.description,item.hs,item.cn,item.taric].join(' ')).includes(normalize(query.trim())));
 const nav=useRef(null),editor=useRef(null),previousCount=useRef(rows.length);
 const [focusRevision,setFocusRevision]=useState(0);
 const choose=index=>{setSelected(index);setFocusRevision(v=>v+1)};
 useEffect(()=>{if(rows.length>previousCount.current){setQuery('');choose(rows.length-1)}previousCount.current=rows.length},[rows.length]);
 useEffect(()=>{if(!focusRevision)return;const frame=requestAnimationFrame(()=>{const target=editor.current?.querySelector(':scope > div:not([hidden]) > section');target?.scrollIntoView({block:'start'});target?.focus()});return()=>cancelAnimationFrame(frame)},[focusRevision]);
 const current=Math.min(selected,Math.max(0,rows.length-1));
 useEffect(()=>{
  const navigate=e=>{
   const prefix=path+'/'+tag+'[';
   if(!e.detail?.startsWith(prefix))return;
   const item=Number(e.detail.slice(prefix.length).split(']')[0])-1;
   if(Number.isInteger(item)&&item>=0&&item<rows.length)setSelected(item);
  };
  const form=nav.current?.closest('.customs-form');
  form?.addEventListener('customs-field-navigation',navigate);
  return()=>form?.removeEventListener('customs-field-navigation',navigate);
 },[path,tag,rows.length]);
 if(!rows.length)return null;
 return <>
  <nav ref={nav} className="customs-goods-nav" aria-label="Prekių navigacija">
   {onCopy&&<button type="button" disabled={!canAdd} onClick={()=>onCopy(current)}>Kopijuoti pasirinktą prekę</button>}
   {onAdd&&<button type="button" disabled={!canAdd} onClick={onAdd}>Pridėti naują prekę</button>}
   <button type="button" disabled={current===0} onClick={()=>choose(0)}>Pirma prekė</button>
   <button type="button" disabled={current===0} onClick={()=>choose(current-1)}>← Ankstesnė prekė</button>
   <label>Prekė <select aria-label="Pasirinkti prekę" value={current} onChange={e=>choose(Number(e.target.value))}>
    {rows.map((_,i)=><option key={i} value={i}>{i+1} iš {rows.length}</option>)}
   </select></label>
   <button type="button" disabled={current===rows.length-1} onClick={()=>choose(current+1)}>Kita prekė →</button>
   <button type="button" disabled={current===rows.length-1} onClick={()=>choose(rows.length-1)}>Paskutinė prekė</button>
  </nav>
  <details className="customs-goods-list"><summary>Prekių sąrašas ({rows.length})</summary>
   <label>Ieškoti prekės sąraše<input type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Aprašymas, kodas arba deklaruotas numeris"/></label>
   <p role="status">Rodoma {filtered.length} iš {rows.length}. Pasirinkta prekė sąraše: {current+1}.</p>
   <div className="customs-goods-table"><table><caption>Šios prekių grupės įvesti duomenys</caption><thead><tr><th scope="col">Nr. sąraše</th><th scope="col">Deklaruotas Nr.</th><th scope="col">Aprašymas</th><th scope="col">HS / KN / TARIC</th><th scope="col">Bruto, kg</th><th scope="col">Neto, kg</th><th scope="col">Veiksmas</th></tr></thead>
   <tbody>{filtered.map(item=><tr key={item.index} className={current===item.index?'is-selected':undefined}><td>{item.index+1}</td><td>{item.number||'—'}</td><td>{item.description||'Neužpildyta'}</td><td>{[item.hs,item.cn,item.taric].map(x=>x||'—').join(' / ')}</td><td>{item.gross||'—'}</td><td>{item.net||'—'}</td><td><button type="button" aria-pressed={current===item.index} aria-label={'Pasirinkti prekę '+(item.index+1)} onClick={()=>choose(item.index)}>{current===item.index?'Pasirinkta':'Atverti'}</button></td></tr>)}</tbody></table></div>
   {!filtered.length&&<p>Paiešką atitinkančių prekių nėra.</p>}
  </details>
  <div ref={editor} className="customs-goods-editors">{React.Children.map(children,(child,i)=><div hidden={i!==current}>{child}</div>)}</div>
 </>;
}

