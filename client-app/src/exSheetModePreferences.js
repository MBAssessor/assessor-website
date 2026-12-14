export const DEFAULT_EX_SHEET_MODE='page';
const modes=new Set(['page','one-item']);
const own=(value,key)=>Object.prototype.hasOwnProperty.call(value,key);
const id=value=>{
 if(typeof value==='number')return Number.isSafeInteger(value)&&value>0?String(value):null;
 if(typeof value!=='string'||value.length>128||!/^[A-Za-z0-9][A-Za-z0-9._-]*$(?![\s\S])/.test(value))return null;
 if(/^\d+$(?![\s\S])/.test(value))return BigInt(value)>0n?String(BigInt(value)):null;
 return value;
};

export function isExSheetMode(value){return modes.has(value)}

// This is a viewer preference, never an identity inferred from declaration data.
// Explicit context identifiers may narrow the active viewer environment.
export function exSheetModeScope(ctx,me,{loading=false}={}){
 if(loading||!me||ctx?.spec?.record_type!=='EX')return null;
 const userId=id(me.id),clientId=id(ctx?.clientId??me.client_id),profileId=id(ctx.spec.id);
 if(!userId||!clientId||!profileId||!profileId.startsWith('ex-'))return null;
 if(ctx.userId!=null&&id(ctx.userId)!==userId)return null;
 return {clientId,userId,profileId};
}

export function exSheetModePreferenceKey(scope){
 if(!scope)return null;
 const clientId=id(scope.clientId),userId=id(scope.userId),profileId=id(scope.profileId);
 return clientId&&userId&&profileId&&profileId.startsWith('ex-')
  ? 'assessor:ex-sheet-mode:v1:'+JSON.stringify([clientId,userId,profileId]):null;
}

export function readExSheetModePreference(storage,scope){
 const key=exSheetModePreferenceKey(scope),fallback={mode:DEFAULT_EX_SHEET_MODE,canSave:false};
 if(!key)return {...fallback,status:'unscoped'};
 try{
  const raw=storage.getItem(key);
  if(raw===null)return {...fallback,status:'empty',canSave:true};
  if(typeof raw!=='string'||raw.length>256)return {...fallback,status:'invalid'};
  let value;try{value=JSON.parse(raw)}catch{return {...fallback,status:'invalid'}}
  if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==2||!own(value,'version')||!own(value,'mode')||value.version!==1||!isExSheetMode(value.mode))return {...fallback,status:'invalid'};
  return {mode:value.mode,status:'saved',canSave:true};
 }catch{return {...fallback,status:'unavailable'}}
}

export function saveExSheetModePreference(storage,scope,mode){
 if(!isExSheetMode(mode))return {mode:DEFAULT_EX_SHEET_MODE,status:'invalid-mode',canSave:false};
 const current=readExSheetModePreference(storage,scope);
 // Unknown versions/corrupt values stay untouched; the current view still works.
 if(!current.canSave)return {...current,mode};
 try{
  storage.setItem(exSheetModePreferenceKey(scope),JSON.stringify({version:1,mode}));
  return {mode,status:'saved',canSave:true};
 }catch{return {mode,status:'unavailable',canSave:false}}
}

export function readBrowserExSheetModePreference(scope){
 if(!exSheetModePreferenceKey(scope))return readExSheetModePreference(undefined,scope);
 try{return readExSheetModePreference(window.localStorage,scope)}
 catch{return readExSheetModePreference(undefined,scope)}
}
export function saveBrowserExSheetModePreference(scope,mode){
 if(!exSheetModePreferenceKey(scope))return saveExSheetModePreference(undefined,scope,mode);
 try{return saveExSheetModePreference(window.localStorage,scope,mode)}
 catch{return saveExSheetModePreference(undefined,scope,mode)}
}
