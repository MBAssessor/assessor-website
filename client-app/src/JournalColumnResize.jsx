import React,{useEffect,useRef} from 'react';
import {useWorkWindowActive} from './WorkWindowContext';
const clamp=value=>Math.max(30,Math.min(640,Math.round(value)));
// Measure only this rendered table page, independently of its clipped cell widths.
// Recreate text and presentation in inert spans; never copy HTML, controls or URLs.
export function measureColumnContentWidth(handle){
 const header=handle.closest('th'),table=header?.closest('table'),document=handle.ownerDocument;
 if(!header||!table||!document?.body||!document.defaultView)return null;
 const styleOf=node=>document.defaultView.getComputedStyle(node);
 const properties=['fontFamily','fontSize','fontWeight','fontStyle','fontVariant','letterSpacing','textTransform',
  'paddingLeft','paddingRight','borderLeftWidth','borderRightWidth','borderLeftStyle','borderRightStyle','marginLeft','marginRight'];
 function textPresentation(node){
  if(node.nodeType===3)return document.createTextNode(node.textContent);
  if(node.nodeType!==1||node.classList.contains('em-column-resize'))return null;
  const style=styleOf(node);if(node.hidden||style.display==='none')return null;
  const span=document.createElement('span');
  for(const property of properties)span.style[property]=style[property];
  span.style.display=['block','flex','grid','list-item'].includes(style.display)?'block':'inline-block';
  span.style.whiteSpace='pre';
  for(const child of node.childNodes){const copy=textPresentation(child);if(copy)span.appendChild(copy);}
  return span;
 }
 const measure=document.createElement('div');
 Object.assign(measure.style,{position:'fixed',left:'-100000px',top:'0',visibility:'hidden',pointerEvents:'none',width:'max-content',maxWidth:'none',whiteSpace:'pre'});
 const cells=[header,...Array.from(table.tBodies).flatMap(body=>Array.from(body.rows).filter(row=>!row.hidden&&styleOf(row).display!=='none').map(row=>row.cells[header.cellIndex]).filter(Boolean))];
 let width=30;
 document.body.appendChild(measure);
 try{
  for(const cell of cells){
   const copy=textPresentation(cell);if(!copy)continue;
   measure.appendChild(copy);width=Math.max(width,Math.ceil(copy.getBoundingClientRect().width));measure.removeChild(copy);
  }
 }finally{measure.remove();}
 return clamp(width);
}
export default function JournalColumnResize({label,width,disabled,onPreview,onCommit,onResizing}){
 const active=useWorkWindowActive(),activeRef=useRef(active),drag=useRef(null);activeRef.current=active;
 function finish(cancel,event){
  const state=drag.current;if(!state||(event?.pointerId!==undefined&&event.pointerId!==state.pointer))return;
  drag.current=null;
  state.resizing?.(false);
  if(state.element.hasPointerCapture?.(state.pointer))state.element.releasePointerCapture(state.pointer);
  if(cancel)state.preview(state.width);
  else if(state.current!==state.width)state.commit(state.current,state.width);
 }
 useEffect(()=>{
  if(!active){if(drag.current)finish(true);return;}
  const escape=event=>{if(activeRef.current&&event.key==='Escape'&&drag.current){event.preventDefault();finish(true);}};
  window.addEventListener('keydown',escape);
  return()=>{window.removeEventListener('keydown',escape);if(drag.current)finish(true);};
 },[active]);
 return <span role="separator" aria-label={label+': keisti plotį'} aria-orientation="vertical"
  aria-valuemin={30} aria-valuemax={640} aria-valuenow={width} aria-disabled={disabled}
  title="Tempkite stulpelio kraštą. Dukart spustelėkite – plotis pagal matomas eilutes. Klaviatūra: ← / →, Home / End. Escape – atšaukti."
  tabIndex={disabled?-1:0} className="em-column-resize"
  onPointerDown={event=>{
   if(!activeRef.current||disabled||event.button!==0||drag.current)return;
   event.preventDefault();event.stopPropagation();event.currentTarget.focus();
   event.currentTarget.setPointerCapture(event.pointerId);
   drag.current={pointer:event.pointerId,element:event.currentTarget,x:event.clientX,width,current:width,preview:onPreview,commit:onCommit,resizing:onResizing};
   onResizing?.(true);
  }}
  onPointerMove={event=>{
   const state=drag.current;if(!activeRef.current||!state||state.pointer!==event.pointerId)return;
   state.current=clamp(state.width+event.clientX-state.x);state.preview(state.current);
  }}
  onPointerUp={event=>finish(!activeRef.current,event)} onPointerCancel={event=>finish(true,event)}
  onLostPointerCapture={event=>finish(true,event)}
  onDoubleClick={event=>{
   if(!activeRef.current||disabled||drag.current)return;event.preventDefault();event.stopPropagation();
   const next=measureColumnContentWidth(event.currentTarget);
   if(next!==null&&next!==width){onPreview(next);onCommit(next,width);}
  }}
  onKeyDown={event=>{
   if(!activeRef.current||disabled||drag.current)return;
   const next=event.key==='Home'?30:event.key==='End'?640:event.key==='ArrowLeft'?clamp(width-(event.shiftKey?10:1)):event.key==='ArrowRight'?clamp(width+(event.shiftKey?10:1)):null;
   if(next===null)return;event.preventDefault();event.stopPropagation();
   if(next!==width){onPreview(next);onCommit(next,width);}
  }}/>;
}
