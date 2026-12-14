import React,{useLayoutEffect,useMemo,useRef,useState} from 'react';
import {exContainerSummary} from './exContainerSummary';
import {exContainerModeState} from './exContainerMode';

// This is a display projection only. Packaging marks and TransportEquipment
// remain canonical and are edited through their existing guarded editors.
export default function ExContainerSummary({ctx,path,children}){
 const first=useRef(null),second=useRef(null);
 const [metrics,setMetrics]=useState({font:'14px Arial',widths:[363,428]});
 const measure=useMemo(()=>{
  const canvas=document.createElement('canvas'),context=canvas.getContext('2d');
  if(!context)return null;
  context.font=metrics.font;
  return text=>context.measureText(text).width;
 },[metrics.font]);
 const projection=useMemo(()=>{
  if(!ctx.goods)return {mode:'marks'};
  try{
   const state=exContainerModeState(ctx.spec,ctx.tree,path);
   if(state.mode==='marks')return {mode:'marks'};
   if(!state.hasContainers)return {mode:'containers',lines:['',''],fullText:''};
   return exContainerSummary(ctx.spec,ctx.tree,path,{measureText:measure,widths:metrics.widths});
  }
  catch(error){return {mode:'error',error:error.message,lines:['Patikslinkite konteinerių duomenis','']}}
 },[ctx.spec,ctx.tree,ctx.goods,path,measure,metrics]);
 useLayoutEffect(()=>{
  if(projection.mode==='marks'||!first.current||!second.current)return;
  const update=()=>{
   const a=first.current,b=second.current;if(!a||!b)return;
   const style=getComputedStyle(a),width=e=>{const s=getComputedStyle(e);return Math.max(0,e.clientWidth-parseFloat(s.paddingLeft||0)-parseFloat(s.paddingRight||0))};
   const next={font:style.font,widths:[width(a),width(b)]};
   setMetrics(previous=>previous.font===next.font&&previous.widths.every((w,i)=>w===next.widths[i])?previous:next);
  };
  update();const observer=new ResizeObserver(update);observer.observe(first.current);observer.observe(second.current);
  return()=>observer.disconnect();
 },[projection.mode]);
 if(projection.mode==='marks')return children;
 const title=projection.error||[projection.fullText,projection.indicatorMismatch?'19 laukelio požymis neatitinka įrašytų konteinerių. Patikslinkite deklaracijos duomenis.':'','Visi numeriai – „Kont“ lange. Ženklai išsaugoti pakuočių duomenyse.'].filter(Boolean).join('\n');
 return <>
  {[first,second].map((ref,i)=><div key={i} className="ex-native-control" style={{left:45,top:460+i*19,width:i?430:365,height:19}}>
   <input ref={ref} aria-label={'31 · Konteinerių santrauka, '+(i?'antra':'pirma')+' eilutė'} title={title} value={projection.lines[i]} readOnly tabIndex={-1} aria-invalid={projection.mode==='error'||projection.indicatorMismatch||undefined}/>
  </div>)}
  {projection.mode==='error'&&<span role="alert" style={{position:'absolute',left:45,top:460,width:365,height:19,overflow:'hidden',pointerEvents:'none',color:'transparent'}}>{projection.error}</span>}
 </>;
}
