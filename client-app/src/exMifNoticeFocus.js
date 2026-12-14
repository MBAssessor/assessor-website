// Return from the web MIF notice after its opener disappears on recalculation.
// Navigation only: never change data, activate a goods page or open a dialog.
export function focusExMifNoticeReturn({opened,current,root,opener}){
 if(!opened||!current||opened.spec?.id!=='ex-ie515-3.10'||
  ['spec','recordId','clientId','userId','path','readOnly','idPrefix'].some(key=>opened[key]!==current[key])||
  !/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d{0,2}\]$/.test(opened.path||'')||!root?.isConnected)return false;
 const doc=root.ownerDocument;
 if(!doc||doc.querySelectorAll('dialog[open]').length)return false;
 // A user-selected field after closing takes priority over delayed restoration.
 if(doc.activeElement&&doc.activeElement!==doc.body&&doc.activeElement!==opener)return false;
 const visible=target=>target?.isConnected&&root.contains(target)&&!target.disabled&&typeof target.focus==='function'&&
  !target.closest('[hidden],[inert],[aria-hidden="true"]')&&target.getClientRects().length>0;
 const target=visible(opener)?opener:doc.getElementById((opened.idPrefix||'paper-')+opened.path+'/statisticalValue[1]-input');
 if(!visible(target))return false;
 target.focus({preventScroll:true});
 if(doc.activeElement!==target)return false;
 target.scrollIntoView?.({block:'nearest',inline:'nearest'});
 return true;
}

export function queueExMifNoticeReturn(options,{schedule=callback=>requestAnimationFrame(callback),cancelScheduled=id=>cancelAnimationFrame(id)}={}){
 let cancelled=false;
 const id=schedule(()=>{if(!cancelled)focusExMifNoticeReturn({...options,current:options.getCurrent()})});
 return ()=>{cancelled=true;cancelScheduled(id)};
}
