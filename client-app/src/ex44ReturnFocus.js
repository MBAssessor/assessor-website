// DocumentsListButtonClick IL300–396 focuses D34A for native EK/IM after
// the documents list closes. This helper supports only our mapped EX D34A.
export function ex44ReturnFocusPath(spec,item,mode='documents'){
 if(spec?.id!=='ex-ie515-3.10'||mode!=='documents'||!Number.isInteger(item)||item<1)return null;
 return `Declaration/GoodsShipment[1]/GoodsItem[${item}]/countryOfOrigin[1]`;
}

export function focusEx44ReturnField({spec,item,mode='documents',root,getCurrentItem=()=>item,idPrefix='paper-'}){
 const path=ex44ReturnFocusPath(spec,item,mode);
 if(!path||!root?.isConnected||getCurrentItem()!==item)return false;
 const doc=root.ownerDocument,target=doc?.getElementById(idPrefix+path+'-input');
 if(!target||!root.contains(target)||target.disabled||typeof target.focus!=='function')return false;
 if(target.closest?.('[hidden],[inert],[aria-hidden="true"]')||target.getClientRects?.().length===0)return false;
 // Never steal focus from another modal opened while the old list was closing.
 if(Array.from(doc.querySelectorAll?.('dialog[open]')||[]).some(dialog=>!dialog.contains(target)))return false;
 target.focus(); // Read-only inputs remain valid focus destinations, as in native.
 return doc.activeElement===target;
}

// Call after setList(null) / setDetail(null). Frame scheduling lets the native
// dialog cleanup restore its opener before we focus the native next field.
// The returned cancellation function is safe to call during page teardown.
export function queueEx44ReturnFocus(options,{schedule=callback=>requestAnimationFrame(callback),cancelScheduled=id=>cancelAnimationFrame(id)}={}){
 if(!ex44ReturnFocusPath(options.spec,options.item,options.mode))return ()=>{};
 let cancelled=false;
 const id=schedule(()=>{if(!cancelled)focusEx44ReturnField(options)});
 return ()=>{cancelled=true;cancelScheduled(id)};
}
