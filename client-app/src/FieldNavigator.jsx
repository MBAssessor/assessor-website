import React,{useMemo,useState} from 'react';
import {fieldNavigation} from './customsPresentation';
export default function FieldNavigator({spec,tree,readOnly,onNavigate}){
 const [query,setQuery]=useState('');
 const entries=useMemo(()=>fieldNavigation(spec,tree,readOnly),[spec,tree,readOnly]);
 const normalize=s=>String(s).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/\s+/g,' ').trim();
 const term=normalize(query);
 const found=term?entries.filter(e=>normalize([e.label,e.de,e.box?'BD '+e.box:'',e.context].join(' ')).includes(term)):[];
 return <div className="customs-field-search">
 <label>Rasti deklaracijos lauką<input type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Pavadinimas, DE kodas arba BD numeris"/></label>
 {term&&<><p role="status">Rasta: {found.length}{found.length>30?' · rodomi pirmi 30, patikslinkite paiešką':''}</p>
 <ul>{found.slice(0,30).map(e=><li key={e.path}><button type="button" onClick={()=>onNavigate(e.path)}>{e.box&&'BD '+e.box+' · '}{e.label}{e.de&&' · DE '+e.de}<small>{e.context||'Bendrieji deklaracijos duomenys'}</small></button></li>)}</ul>
 {!found.length&&<p>Tokio lauko atvertose duomenų grupėse nėra. Galite ieškoti grupės pavadinimo ir joje pridėti duomenis.</p>}</>}
 </div>;
}
