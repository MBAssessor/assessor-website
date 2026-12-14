import Ex1CollectionReport from './Ex1CollectionReport.jsx';
import React,{useMemo,useState} from 'react';
import {fieldNavigation} from './customsPresentation';
export default function ValidationReport({report,spec,tree,onNavigate,compact=false,showCollection=true}){
 const [query,setQuery]=useState(''),[page,setPage]=useState(0);
 const paths=useMemo(()=>new Map(fieldNavigation(spec,tree).map(f=>[f.path,f])),[spec,tree]);
 const normalize=v=>String(v).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
 const items=report.issues.map(issue=>({...issue,context:paths.get(issue.path)?.context||'Bendrieji deklaracijos duomenys',label:paths.get(issue.path)?.label||issue.label}));
 const filtered=items.filter(x=>normalize([x.label,x.context,x.message,x.path,x.de||''].join(' ')).includes(normalize(query.trim())));
 const last=Math.max(0,Math.ceil(filtered.length/50)-1),current=Math.min(page,last);
 return <section className="customs-validation" aria-label="Užpildymo patikros pastabos">
 {showCollection&&<Ex1CollectionReport report={report.collection_report} onNavigate={onNavigate}/>}
 <h4>Užpildymo patikra: {report.issue_count} pastabų</h4>
 {compact&&<p>Dalinė patikra{report.conditional_checks?.rules?.length>0&&` · ${report.conditional_checks.rules.length} EX taisyklių`}</p>}
 <details className="customs-validation-scope" open={!compact}><summary>Patikros apimtis ir ribos</summary><p>{report.notice}</p>
 {report.conditional_checks?.rules?.length>0&&<div className="customs-conditional-coverage"><p>Įdiegta {report.conditional_checks.rules.length} EX sąlyginių taisyklių. Rezultatai ir priežastys rodomi prie laukų. Tai dalinė patikra.</p>
 {report.conditional_checks.pending_fields>0&&<p>Laukų, kurių sąlygai nustatyti dar trūksta duomenų: {report.conditional_checks.pending_fields}.</p>}
 {report.conditional_checks.notes?.map(note=><p key={note}>{note}</p>)}
 <details><summary>Patikrų šaltinis ir apimtis</summary>{report.conditional_checks.source} · {report.conditional_checks.rules.join(', ')}</details></div>}
 {report.classifier_checks?.unavailable_lists?.length>0&&<p>Automatiškai nepatikrinti žinynai: {report.classifier_checks.unavailable_lists.join(', ')}. Šiuos kodus reikia patikrinti atskirai.</p>}
 </details>
 <label>Ieškoti patikros pastabose<input type="search" value={query} onChange={e=>{setQuery(e.target.value);setPage(0)}} placeholder="Laukas, prekė, grupė arba klaidos tekstas"/></label>
 <p role="status">Rasta: {filtered.length}. {filtered.length>0&&<>Rodoma {current*50+1}–{Math.min((current+1)*50,filtered.length)}.</>}</p>
 <ol start={current*50+1}>{filtered.slice(current*50,(current+1)*50).map((x,i)=><li key={x.path+'-'+i}><button type="button" onClick={()=>onNavigate(x.path)}>{x.label}<small>{x.context}</small></button><p>{x.message}</p>{x.kind==='conditional'&&<small>{x.rules.join(', ')} · iMDAS 3.10, III tomas, p. {x.source_pages.join(', ')}</small>}<details><summary>Duomenų elemento nuoroda</summary>{x.path}{x.de&&' · DE '+x.de}</details></li>)}</ol>
 {!filtered.length&&<p>{items.length?'Pastabų pagal šią paiešką nerasta.':'Šios patikros pastabų nėra.'}</p>}
 {last>0&&<nav aria-label="Pastabų puslapiai"><button type="button" disabled={!current} onClick={()=>setPage(current-1)}>Ankstesnės pastabos</button><span>Puslapis {current+1} iš {last+1}</span><button type="button" disabled={current===last} onClick={()=>setPage(current+1)}>Kitos pastabos</button></nav>}
 </section>;
}
