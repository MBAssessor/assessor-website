import {exSheetLayout} from './exSheetLayout.js';

// View selection only. Item means the actual 1-based array position; imported
// goodsItemNumber text is never an index and is never rewritten here.
export function exGoodsNavigationTarget({item,goodsCount,action}={}){
 if(!Number.isSafeInteger(goodsCount)||goodsCount<1||goodsCount>999||!Number.isSafeInteger(item)||item<1||item>goodsCount)throw new Error('Pasirinkta prekė neegzistuoja.');
 switch(action){
  case 'first':return 1;
  case 'last':return goodsCount;
  case 'previous':return item===1?goodsCount:item-1;
  case 'next':return item===goodsCount?1:item+1;
  default:throw new Error('Neatpažintas prekių navigacijos veiksmas.');
 }
}

export function exSheetNavigationState({item,pageCounts}={}){
 return exSheetLayout({item,pageCounts,mode:'page'});
}

// Native BdDocumentNavigator.set_BisPageIndex ignores <2/nonexistent pages,
// retains the current good on the same page and selects FirstGood otherwise.
// A main-page jump remains the separate first-good action.
export function exSupplementPageTarget({item,pageCounts,value}={}){
 const current=exSheetNavigationState({item,pageCounts});
 const unchanged=reason=>({accepted:false,item,pageNumber:current.pageNumber,reason});
 if(!current.supported)return unchanged(current.reason);
 if(typeof value!=='string'||!/^\d{1,4}(?![\s\S])/.test(value))return unchanged('Įveskite papildomo lapo numerį.');
 const page=Number(value);
 if(page<2)return unchanged('Pagrindinį lapą atverkite mygtuku „Pirma prekė“.');
 if(page>current.pageCount)return unchanged('Tokio papildomo lapo nėra.');
 return {accepted:true,item:page===current.pageNumber?item:2+(page-2)*current.itemsPerSupplement,pageNumber:page,reason:''};
}

// A blur may commit a local input and replace tree before the deferred action.
// That is expected; ownership and the selected good must still be unchanged.
export function exSheetNavigationContextProblem(opened,current){
 return !opened||!current||['spec','recordId','clientId','userId','item','readOnly'].some(key=>opened[key]!==current[key])
  ?'Pasikeitė deklaracija arba pasirinkta prekė. Pakartokite navigacijos veiksmą.':'';
}

export function exFieldNavigationTarget({path,goodsPaths}={}){
 if(typeof path!=='string'||!(path==='Declaration'||path.startsWith('Declaration/'))||!Array.isArray(goodsPaths)||!goodsPaths.length)return {accepted:false,item:null,reason:'Nepavyko nustatyti laukelio vietos blanke.'};
 const found=goodsPaths.findIndex(base=>path===base||path.startsWith(base+'/'));
 if(found>=0)return {accepted:true,item:found+1,reason:''};
 if(/\/GoodsItem\[[^\]]+\](?:\/|$)/.test(path))return {accepted:false,item:null,reason:'Patikroje nurodyta prekė nebeegzistuoja. Pakartokite patikrą.'};
 return {accepted:true,item:1,reason:''};
}

// Call AFTER React has handled blur (one animation frame), immediately before
// changing goods/page/mode. Existing draft editors retain their own messages;
// ordinary validation issues on committed fields do not block navigation.
export function exSheetNavigationBlocker(editor,{pendingDates=false}={}){
 if(!editor?.isConnected)return {reason:'Blankas jau uždarytas.',element:null};
 const doc=editor.ownerDocument;
 if(doc?.querySelector('dialog[open]'))return {reason:'Pirmiausia užbaikite arba atšaukite atvertą langą.',element:null};
 const form=editor.closest('.customs-form')||editor;
 const pending=form.querySelector('[data-ex-date-pending="true"]');
 if(pendingDates||pending)return {reason:'Užbaikite datos įvedimą arba paspauskite Esc.',element:pending};
 const candidates=form.querySelectorAll('.ex-inner-package-field input[aria-invalid="true"], .ex-unit-field input[aria-invalid="true"], .ex-deferred-inline-edit input[aria-invalid="true"]');
 const invalid=[...candidates].find(element=>element.getClientRects().length>0);
 return invalid?{reason:'Patikslinkite pažymėtą reikšmę arba paspauskite Esc; nebaigtas pakeitimas paliktas laukelyje.',element:invalid}:null;
}
