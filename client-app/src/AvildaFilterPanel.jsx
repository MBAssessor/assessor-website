import React from 'react';
import {validateFilters} from './emJournalFilterProfiles.mjs';
import {clearFilterSelection,hasFilterSelection} from './avildaFilterSelection.mjs';
import './AvildaFilterPanel.css';

const statuses=[['','Visos'],['draft','Juodraštis'],['validated','Patikrinta'],['frozen','Užfiksuota'],
 ['submitted','Pateikta'],['accepted','Priimta'],['rejected','Atmesta'],['closed','Uždaryta']];

export default function AvildaFilterPanel({value,onChange,busy=false}){
 const selected=hasFilterSelection(value)?'custom':'none';
 let invalid=false;try{validateFilters(value);}catch{invalid=true;}
 const change=(key,next)=>{if(!busy)onChange({...value,[key]:next});};
 return <section className="em-avilda-filter-panel" aria-label="Filtravimo parinktys">
  <fieldset disabled={busy} className="em-avilda-filter-selector">
   <legend>Filtras</legend>
   <label>Filtro pasirinkimas<select aria-label="Filtro pasirinkimas" value={selected} onChange={event=>{
    if(!busy&&event.target.value==='none')onChange(clearFilterSelection(value));
   }}>
    <option value="none">Nėra filtro</option>
    {selected==='custom'&&<option value="custom">Web Assessor atranka</option>}
    <option value="avilda_start" disabled>Pradžia — TODO</option>
    <option value="avilda_start_open" disabled>Pradžia ( — TODO</option>
   </select></label>
   <p className="em-avilda-filter-todo">TODO: abiejų „Pradžia“ parinkčių paskirtis dar nepatvirtinta.</p>
  </fieldset>
  <fieldset disabled={busy} className="em-avilda-filter-fields">
   <legend>Web Assessor atranka</legend>
   <label className="em-avilda-filter-query">LRN arba MRN<input type="text" maxLength={200} value={value.q} onChange={event=>change('q',event.target.value)}/></label>
   <label>Proceso būsena<select value={value.status} onChange={event=>change('status',event.target.value)}>
    {statuses.map(([key,label])=><option key={key} value={key}>{label}</option>)}
   </select></label>
   <label>Sukurta nuo (UTC)<input type="date" value={value.date_from} onChange={event=>change('date_from',event.target.value)}/></label>
   <label>Sukurta iki (UTC)<input type="date" value={value.date_to} onChange={event=>change('date_to',event.target.value)}/></label>
   <label>Pranešimų skaitymas<select value={value.reading} onChange={event=>change('reading',event.target.value)}>
    <option value="all">Visi</option><option value="unread">Neskaityti</option><option value="read">Skaityti</option>
   </select></label>
   <p className="em-avilda-filter-date-note">Datos taikomos deklaracijos sukūrimo laikui UTC, ne pranešimo gavimo datai.</p>
   {invalid&&<p role="alert" className="em-avilda-filter-error">Patikrinkite filtrų reikšmes ir datų intervalą prieš taikydami arba išsaugodami.</p>}
  </fieldset>
 </section>;
}
