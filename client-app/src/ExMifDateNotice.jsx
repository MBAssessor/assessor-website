import React,{useState,useRef,useEffect} from 'react';
import {useAuth} from './auth';
import {queueExMifNoticeReturn} from './exMifNoticeFocus';
import ExMif from './ExMif.jsx';
import {mifDateSelectionStatus} from './exMifDateSelection';
import {mifCalculationStatus} from './exMifCalculationStatus';
import {mifGoodsInputStatus} from './exMifGoodsInputStatus';
import useExLocalDay from './useExLocalDay';

export default function ExMifDateNotice({ctx}){
 const {me}=useAuth();
 const now=useExLocalDay(),status=mifDateSelectionStatus(ctx.tree,undefined,now);
 const calculation=mifCalculationStatus(ctx.spec,ctx.tree);
 const goodsInputs=mifGoodsInputStatus(ctx.spec,ctx.tree);
 const serverIssues=ctx.mifIssues||[];
 const [open,setOpen]=useState(false);
 const context={spec:ctx.spec,recordId:ctx.recordId,clientId:ctx.clientId??me?.client_id,userId:me?.id,path:ctx.projection?.p?.goods,readOnly:ctx.readOnly,idPrefix:ctx.idPrefix};
 const latest=useRef(context),returnSession=useRef(null);latest.current=context;
 useEffect(()=>{if(open||!returnSession.current)return;const session=returnSession.current;returnSession.current=null;return queueExMifNoticeReturn({...session,getCurrent:()=>latest.current})},[open]);
 const show=e=>{e.currentTarget.focus();returnSession.current={opened:context,opener:e.currentTarget,root:e.currentTarget.closest('.customs-form')};setOpen(true)};
 return <>
  {(status.notice||calculation.notice||goodsInputs.notice||serverIssues.length>0)&&<div className="ex-mif-date-notice" role="status" data-mif-date-state={status.kind} data-mif-calculation-state={calculation.kind} data-mif-goods-input-state={goodsInputs.kind} data-mif-server-issue-count={serverIssues.length}>
   <div className="ex-mif-notice-messages">
    {status.notice&&<p>{status.message}</p>}
    {calculation.notice&&<>
     <p>{calculation.kind==='incomplete'
      ?'INV valiuta arba vietinis MĮF kursas neįvestas iki galo arba netaisyklingas. Negalima sutikrinti su ankstesniu MĮF skaičiavimu; 46 laukelio vertės neperskaičiuotos.'
      :'INV valiuta arba vietinis MĮF kursas skiriasi nuo ankstesnio MĮF skaičiavimo. Žemiau nurodytų prekių 46 laukelio vertes reikia peržiūrėti.'}</p>
     {calculation.affected.length>0&&<details><summary>Paveiktos prekės: {calculation.affected.length}</summary><ul>{calculation.affected.map(item=><li key={item.path}>
      Prekė {item.number}: skaičiuota 1 EUR = {item.previous.rate} {item.previous.currency}; blanke 1 EUR = {calculation.current.rate||calculation.current.normalizedRate} {calculation.current.currency}.
     </li>)}</ul></details>}
    </>}
    {(goodsInputs.affected.length>0||goodsInputs.incomplete.length>0)&&<>
     <p>{goodsInputs.incomplete.length?'35 laukelio bruto masė arba 42 laukelio faktūrinė vertė neįvesta iki galo arba netaisyklinga. Negalima visiškai sutikrinti su ankstesniu MĮF skaičiavimu.':'35 laukelio bruto masė arba 42 laukelio faktūrinė vertė pasikeitė po MĮF skaičiavimo.'} 46 laukelio rezultatai neperskaičiuoti; peržiūrėkite MĮF.{ctx.tree.paper_data?.mif?.distribute?' Kai išlaidos paskirstomos, patikrinkite ir kitų prekių 46 laukelius.':''}</p>
     {goodsInputs.affected.length>0&&<details><summary>Prekės su pakeistais skaičiavimo duomenimis: {goodsInputs.affected.length}</summary><ul>{goodsInputs.affected.map(item=><li key={item.path}>Prekė {item.number}: {item.changes.map(key=>`${key==='gross'?'35 bruto masė':'42 faktūrinė vertė'}: ${item.previous[key]} → ${item.current[key]}`).join('; ')}.</li>)}</ul></details>}
     {goodsInputs.incomplete.length>0&&<p>Neužbaigtos reikšmės: {goodsInputs.incomplete.map(item=>'prekė '+item.number+' ('+item.problems.map(key=>key==='gross'?'35':'42').join(', ')+')').join('; ')}.</p>}
    </>}
    {goodsInputs.unallocated.length>0&&<p>Bendras MĮF išlaidų paskirstymas jau išsaugotas, tačiau prekės {goodsInputs.unallocated.map(item=>item.number).join(', ')} neturi MĮF skaičiavimo. Peržiūrėkite bendrą MĮF ir perskaičiuokite paskirstymą. Kitų prekių 46 laukelio vertės automatiškai nepakeistos.</p>}
    {serverIssues.length>0&&<details><summary>Serverio MĮF patikros pastabos: {serverIssues.length}</summary><ul>{serverIssues.map(issue=><li key={issue.path+'\n'+issue.message}>Prekė {issue.number}: {issue.message}</li>)}</ul></details>}
   </div><button type="button" onClick={show}>Peržiūrėti MĮF</button>
  </div>}
  {open&&<ExMif ctx={ctx} onClose={()=>setOpen(false)}/>}
 </>;
}
