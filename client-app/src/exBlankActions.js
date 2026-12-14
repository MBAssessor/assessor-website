import {exSheetNavigationBlocker} from './exSheetNavigation.js';
export const EX_COPY_EVENT='assessor:ex-selective-copy';
export const EX_COPY_ACTIONS=[
 {mode:2,label:'Kopijuoti iš pirmos prekės pagal šabloną'},
 {mode:4,label:'Kopijuoti iš ankstesnės prekės pagal šabloną'},
 {mode:5,label:'Kopijuoti į visas kitas prekes pagal šabloną'},
 {mode:6,label:'Peržiūrėti bendrų laukų taikymą visoms prekėms'},
];
function target(root){
 if(root.querySelector('dialog[open]'))return null;
 const sheets=[...root.querySelectorAll('.customs-form .ex-native-sheet[data-ex-copy="ready"]')].filter(node=>node.isConnected&&node.getClientRects().length);
 return sheets.length===1?sheets[0]:null;
}
export function exCopyAvailability(root=document){
 if(!root?.querySelector)return {enabled:false,reason:'Atverkite redaguojamą EX blanką.',sheet:null};
 const sheet=target(root);
 if(!sheet)return {enabled:false,reason:'Atverkite redaguojamą EX blanką ir uždarykite kitą jo dialogą.',sheet:null};
 const blocker=exSheetNavigationBlocker(sheet);
 return {enabled:!blocker,reason:blocker?.reason||'',sheet:blocker?null:sheet};
}
export function canOpenExCopy(root=document){return exCopyAvailability(root).enabled;}
export function openExCopy(mode,opener,root=document){
 if(!EX_COPY_ACTIONS.some(action=>action.mode===mode))return false;
 const {sheet}=exCopyAvailability(root);if(!sheet)return false;
 return !sheet.dispatchEvent(new CustomEvent(EX_COPY_EVENT,{cancelable:true,detail:{mode,opener}}));
}
