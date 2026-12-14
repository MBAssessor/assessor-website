import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import './PartyDocuments.css';

// These rows belong to the organization card. Closing this dialog does not
// save the card or confirm representation; the parent's Save/CAS does that.
export default function PartyDocuments({rows,onChange,onClose,disabled=false}){
 const [selected,setSelected]=useState(rows.length?0:-1);
 const change=(index,key,value)=>{if(!disabled)onChange(rows.map((row,i)=>i===index?{...row,[key]:value}:row));};
 return <FieldDialog portal title="Dokumentai" className="registry-documents-dialog" onClose={onClose}>
  <div className="registry-documents-toolbar"><button type="button" aria-label="Pridėti dokumentą" disabled={disabled||rows.length>=100} onClick={()=>{onChange([...rows,{code:'',number:'',date:'',note:''}]);setSelected(rows.length);}}>＋</button><button type="button" aria-label="Pašalinti pasirinktą dokumentą" disabled={disabled||selected<0||selected>=rows.length} onClick={()=>{onChange(rows.filter((_,i)=>i!==selected));setSelected(rows.length>1?Math.max(0,selected-1):-1);}}>×</button></div>
  <div className="registry-documents-grid"><table aria-label="Organizacijos dokumentai"><colgroup><col className="document-marker"/><col className="document-code"/><col/><col className="document-date"/><col/></colgroup><thead><tr><th aria-label="Pasirinkta eilutė"/><th>Kodas</th><th>Numeris</th><th>Data</th><th>Pastaba</th></tr></thead><tbody>{rows.map((row,i)=><tr key={i} aria-selected={selected===i} onFocus={()=>setSelected(i)} onClick={()=>setSelected(i)}><td>{selected===i?'➜':''}</td>{[['code','Kodas',35],['number','Numeris',200],['date','Data',10],['note','Pastaba',500]].map(([key,label,maxLength])=><td key={key}><input aria-label={`Dokumentas ${i+1} · ${label}`} type={key==='date'?'date':'text'} value={row[key]||''} maxLength={maxLength} readOnly={disabled} onChange={e=>change(i,key,e.target.value)}/></td>)}</tr>)}</tbody></table></div>
  <p className="registry-documents-help">9L32 — sutartis su klientu. Įrašykite tikrą numerį ir datą; trūkstamų duomenų sistema nespėja. Pakeitimus išsaugokite organizacijos kortelėje. Sutarties taikymui lieka atskiras operatoriaus patvirtinimas.</p>
 </FieldDialog>;
}
