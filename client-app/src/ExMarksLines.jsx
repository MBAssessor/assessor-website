import React,{useLayoutEffect,useMemo,useRef,useState} from 'react';
import {paperField} from './paperBlankModel';
import {paperValue} from './exPaperData';
import {exMarksLines} from './exMarksLines';

export default function ExMarksLines({ctx,path,renderField}){
 const root=useRef(null),[focused,setFocused]=useState(false);
 const [metrics,setMetrics]=useState({font:'14px Arial',widths:[363,428]});
 const measure=useMemo(()=>{const c=document.createElement('canvas').getContext('2d');if(!c)return null;c.font=metrics.font;return text=>c.measureText(text).width},[metrics.font]);
 const marksPath=path+'/Packaging[1]/shippingMarks[1]';
 const value=paperField(ctx.spec,ctx.tree,marksPath).value||'';
 const second=paperValue(paperField(ctx.spec,ctx.tree,path).node,'package_marks_second_line');
 let projection;
 try{projection=exMarksLines(value,second,{measureText:measure,widths:metrics.widths})}
 catch{projection={lines:[value,second],overflow:false,projected:false}}
 useLayoutEffect(()=>{
  const inputs=root.current?.querySelectorAll('input');if(!inputs||inputs.length<2)return;
  const update=()=>{const style=getComputedStyle(inputs[0]);const widths=[...inputs].slice(0,2).map(e=>{const s=getComputedStyle(e);return e.clientWidth-parseFloat(s.paddingLeft||0)-parseFloat(s.paddingRight||0)});setMetrics(p=>p.font===style.font&&p.widths.every((w,i)=>w===widths[i])?p:{font:style.font,widths})};
  update();const observer=new ResizeObserver(update);inputs.forEach(e=>observer.observe(e));return()=>observer.disconnect();
 },[]);
 const rows=(paperField(ctx.spec,ctx.tree,path).node?.children||[]).filter(n=>n.tag==='Packaging');
 const pallet=rows[0]?.children?.find(n=>n.tag==='typeOfPackages')?.text==='PX';
 const label=pallet?'31 · Pirmos paletės žyma':'31 · Pirmos pakuotės ženklai';
 const title=rows.length>1?`${pallet?'Pirmos paletės žyma':'Pirmos pakuotės ženklai'}: ${value}. Visos ${rows.length} atskiros žymos išsaugotos pakuočių sąraše (Σ-Pak).`:projection.projected?value+'\n'+(projection.overflow?'Visas tekstas netelpa dviejose eilutėse. ':'')+'Visas tekstas – paspaudus pirmą eilutę arba pakuočių sąraše.':undefined;
 return <div ref={root} style={{display:'contents'}}>
  <div className="ex-native-control" style={{left:45,top:460,width:365,height:19}}>
   {renderField(ctx,marksPath,label,false,{tabIndex:-1,displayValue:focused?undefined:projection.lines[0],displayTitle:title,onFocus:()=>setFocused(true),onBlur:()=>setFocused(false)})}
  </div>
  <div className="ex-native-control" style={{left:45,top:479,width:430,height:19}}>
   <input aria-label="31 · Vietų aprašymas, antra eilutė" value={projection.lines[1]} readOnly tabIndex={-1} title={title||'Išsaugota antroji ženklų eilutė – tik peržiūrai.'}/>
  </div>
 </div>;
}
