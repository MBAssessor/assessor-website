import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {useWorkWindowActive} from './WorkWindowContext';

// Measurements are CSS pixels at the reference sheet scale (125%).
export default function ExNativeDialog({title,width,height,anchor,scale=1.25,onClose,children,className='',untitled=false}){
 const ref=useRef(null),opener=useRef(null),focused=useRef(null),[position,setPosition]=useState({left:0,top:0,factor:1});
 const active=useWorkWindowActive(),activeRef=useRef(active);activeRef.current=active;
 useLayoutEffect(()=>{if(!active)return;const place=()=>{
  const factor=Math.min(scale/1.25,(window.innerWidth-12)/width,(window.innerHeight-12)/height);
  setPosition({factor,left:Math.max(6,Math.min(anchor?.left??(window.innerWidth-width*factor)/2,window.innerWidth-width*factor-6)),top:Math.max(6,Math.min(anchor?.top??(window.innerHeight-height*factor)/2,window.innerHeight-height*factor-6))});
 };place();window.addEventListener('resize',place);return()=>window.removeEventListener('resize',place)},[active,width,height,anchor,scale]);
 useEffect(()=>{const d=ref.current;if(!active){if(d.open)d.close();return;}if(!opener.current)opener.current=document.activeElement;if(!d.open)d.showModal();if(focused.current?.isConnected)focused.current.focus({preventScroll:true});return()=>{if(d.contains(document.activeElement))focused.current=document.activeElement;if(d.open)d.close();if(activeRef.current&&opener.current?.isConnected)opener.current.focus({preventScroll:true})}},[active]);
 return createPortal(<dialog ref={ref} aria-label={title} className={'ex-native-dialog '+className} style={{width,height,left:position.left,top:position.top,transform:`scale(${position.factor})`}} onCancel={e=>{e.preventDefault();e.stopPropagation();onClose()}} onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation()}}>
  {!untitled&&<header><span>{title}</span><button type="button" aria-label="Uždaryti langą" title="Uždaryti (Esc)" onClick={onClose}>×</button></header>}
  {children}
 </dialog>,document.body);
}
