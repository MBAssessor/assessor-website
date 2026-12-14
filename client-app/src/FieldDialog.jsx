import {createPortal} from 'react-dom';
import React, {useEffect, useId, useRef} from 'react';
import {useWorkWindowActive} from './WorkWindowContext';

// Native modal keeps focus in the picker and returns it to the invoking field.
export default function FieldDialog({title, onClose, children, className='', closeLabel='Uždaryti', footer, portal=false}) {
 const ref=useRef(null),opener=useRef(null),focused=useRef(null),id=useId();
 const active=useWorkWindowActive(),activeRef=useRef(active);activeRef.current=active;
 useEffect(()=>{const dialog=ref.current;if(!active){if(dialog.open)dialog.close();return;}if(!opener.current)opener.current=document.activeElement;dialog.showModal();if(focused.current?.isConnected)focused.current.focus();return()=>{if(dialog.contains(document.activeElement))focused.current=document.activeElement;if(dialog.open)dialog.close();if(activeRef.current&&opener.current?.isConnected)opener.current.focus()}},[active]);
 const content=<dialog ref={ref} className={'customs-dialog '+className} aria-labelledby={id} onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation()}} onCancel={e=>{e.preventDefault();e.stopPropagation();onClose()}}>
  <header><h3 id={id}>{title}</h3><button type="button" aria-label="Uždaryti langą" title="Uždaryti (Esc)" onClick={onClose}>×</button></header>
  {children}
  <footer>{footer??<button type="button" onClick={onClose}>{closeLabel}</button>}</footer>
 </dialog>;
 return portal?createPortal(content,document.body):content;
}
