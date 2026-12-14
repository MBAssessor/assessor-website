import React from 'react';
export const archives=[['','Visi dokumentai'],['IM','Importas (IM)'],['EX','Eksportas (EX)'],['TR','Tranzitas (TR)'],['TIR','TIR'],['LSD','Laikinasis saugojimas (LS)'],['CMR','Transporto dokumentai (CMR)']];
export const archiveLabel=value=>archives.find(([type])=>type===value)?.[1]||'Visi dokumentai';
export default function ArchiveSections({value,onChange}){
 return <nav aria-label="Dokumentų archyvai" style={{display:'flex',flexWrap:'wrap',gap:8,margin:'16px 0'}}>
 {archives.map(([type,label])=><button key={type} type="button" aria-pressed={value===type} onClick={()=>onChange(type)} style={{border:value===type?'2px solid #93c5fd':'1px solid #475569',background:value===type?'#1e3a8a':'#111827',color:'#f8fafc',padding:'10px 14px',borderRadius:8,fontWeight:value===type?700:400}}>{label}</button>)}
 </nav>;
}
