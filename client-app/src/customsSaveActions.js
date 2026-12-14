export const CUSTOMS_SAVE_EVENT='customs-save-request';
export const CUSTOMS_SAVE_LABEL='Išsaugoti dabar (Ctrl+S)';

const reasons={
 ready:'', busy:'Palaukite, kol baigsis vykdomas blanko veiksmas.',
 blocked:'Pirmiausia užbaikite blanko įvedimą.',
 readonly:'Šis blankas atvertas tik peržiūrai.',
 loading:'Palaukite, kol blankas bus paruoštas.',
 saved:'Blankas jau išsaugotas. Palaukite, kol bus atvertas išsaugotas įrašas.',
};

function visible(node){
 if(!node?.isConnected||!node.getClientRects().length)return false;
 if(node.closest?.('[hidden], [inert], [aria-hidden="true"]'))return false;
 const style=node.ownerDocument?.defaultView?.getComputedStyle?.(node);
 return style?.visibility!=='hidden'&&style?.visibility!=='collapse';
}

// Count every visible registered EX form, including history/read-only forms.
// The shell never guesses which record to save when more than one is open.
export function customsSaveState(root){
 const forms=root?[...root.querySelectorAll('[data-customs-save-form="true"]')].filter(visible):[];
 const result={state:'absent',enabled:false,reason:'Atverkite redaguojamą deklaracijos blanką.',form:null,visibleCount:forms.length};
 if(!forms.length)return result;
 if(forms.length!==1)return {...result,state:'ambiguous',reason:'Atverti keli EX blankai. Išsaugokite pasirinkto blanko veiksmų juostoje.'};
 const form=forms[0];
 if((root.ownerDocument||form.ownerDocument)?.querySelector('dialog[open]'))return {...result,state:'dialog',form,reason:'Pirmiausia užbaikite arba atšaukite atvertą langą.'};
 const state=form.getAttribute('data-customs-save-state');
 if(!Object.hasOwn(reasons,state))return {...result,state:'blocked',form,reason:'Blankas dar neparuoštas išsaugoti.'};
 return {...result,state,form,enabled:state==='ready',reason:state==='ready'?'':form.getAttribute('data-customs-save-reason')||reasons[state]};
}

// The form owns blur, the latest tree, request locking and all authorization
// checks. Dispatching does not mean that a network save has completed.
export function requestCustomsSave(root,{source='toolbar',opener=null}={}){
 const current=customsSaveState(root);
 if(!current.enabled)return {...current,handled:false};
 if(!['toolbar','menu','keyboard'].includes(source))return {...current,handled:false,reason:'Neatpažinta išsaugojimo komanda.'};
 const EventClass=current.form.ownerDocument?.defaultView?.CustomEvent||globalThis.CustomEvent;
 if(!EventClass)return {...current,handled:false,reason:'Nepavyko perduoti išsaugojimo komandos blankui.'};
 const event=new EventClass(CUSTOMS_SAVE_EVENT,{cancelable:true,detail:{source,opener}});
 current.form.dispatchEvent(event);
 const handled=event.saveHandled===true;
 return {...current,handled,reason:handled?'':'Blankas nepriėmė išsaugojimo komandos. Pakartokite veiksmą blanko juostoje.'};
}

// Ctrl+S is a Web Assessor convenience. Native menu/toolbar save is verified;
// an identical native shortcut is not claimed. Suppress browser Save Page on
// repeat in an EX view, but never send another application save request.
export function handleCustomsSaveKey(event,root){
 if(event.defaultPrevented||!event.ctrlKey||event.metaKey||event.altKey||event.shiftKey||event.isComposing||event.keyCode===229||String(event.key).toLowerCase()!=='s')return {matched:false,handled:false,reason:''};
 const current=customsSaveState(root);
 if(!current.visibleCount)return {...current,matched:false,handled:false};
 event.preventDefault();
 if(event.repeat)return {...current,matched:true,handled:false,reason:''};
 if(!current.enabled)return {...current,matched:true,handled:false};
 return {...requestCustomsSave(root,{source:'keyboard',opener:event.target}),matched:true};
}
