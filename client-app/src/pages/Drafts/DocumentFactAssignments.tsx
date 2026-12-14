import React,{useState} from 'react';
import {goodsOriginalUrl} from '../../documentRegisterGoods.js';

export default function DocumentFactAssignments({state,disabled,onAssign}:{state:any;disabled:boolean;onAssign:(proposal:any)=>boolean}){
  const [choices,setChoices]=useState<Record<string,any>>({});
  const candidates=state?.document_fact_proposals?.candidates||[];
  if(!candidates.length)return null;
  const input={background:'#fff',color:'#202a30',border:'1px solid #64748b',padding:6};
  const update=(id,key,value)=>setChoices(previous=>({...previous,[id]:{...previous[id],[key]:value,reviewed:key==='reviewed'?value:false}}));
  return <fieldset disabled={disabled} style={{background:'#f2f4f5',border:'1px solid #aeb7bf',padding:12}}>
    <legend>Dokumento fakto priskyrimas konkrečiai INV prekei</legend>
    <p>Pasirinkite prekę ir patikrinkite originalą. Kodas CMR dokumente nėra galutinės muitinės klasifikacijos patvirtinimas. Esamos reikšmės neperrašomos.</p>
    {candidates.map(candidate=>{
      const choice=choices[candidate.candidate_id]||{},label=candidate.field==='origin'?'Dokumente nurodyta kilmė':'Kodas originaliame CMR';
      return <fieldset key={candidate.candidate_id} style={{border:'1px solid #c3ccd2',margin:'8px 0',padding:10}}>
        <legend>{label}: {candidate.value}</legend>
        <p>{candidate.document_kind} · {candidate.document_number||'numeris TODO'} · {candidate.evidence.page} psl. · citata: {candidate.evidence.raw_value} · <a href={`${goodsOriginalUrl(candidate.evidence.document_id)}#page=${candidate.evidence.page}`} target="_blank" rel="noreferrer">Originalas</a></p>
        <label>Konkreti išsaugota INV prekė <select style={input} value={choice.targetLineId||''} onChange={event=>update(candidate.candidate_id,'targetLineId',event.target.value)}>
          <option value="">Pasirinkite patikrinę dokumentų ryšį</option>
          {state.lines.filter(row=>row[candidate.field]==null||row[candidate.field]==='').map((row,index)=><option key={row.line_id} value={row.line_id}>INV prekė {index+1}: {row.description}</option>)}
        </select></label>
        <label style={{display:'block',marginTop:8}}>Ryšio paaiškinimas <input style={{...input,width:'95%'}} value={choice.reason||''} maxLength={700} onChange={event=>update(candidate.candidate_id,'reason',event.target.value)}/></label>
        <label style={{display:'block',marginTop:8}}><input type="checkbox" checked={choice.reviewed===true} onChange={event=>update(candidate.candidate_id,'reviewed',event.target.checked)}/> Patikrinau, kad šis dokumento faktas priklauso pasirinktai INV prekei</label>
        <button type="button" style={{...input,background:'#075985',color:'#fff',marginTop:8}} disabled={!choice.targetLineId||!choice.reviewed||(choice.reason||'').trim().length<3}
          onClick={()=>{if(onAssign({candidateId:candidate.candidate_id,...choice}))update(candidate.candidate_id,'reviewed',false)}}>Papildyti tuščią pasirinktos prekės lauką</button>
      </fieldset>;
    })}
  </fieldset>;
}
