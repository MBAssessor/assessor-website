import {exCopyDefaults} from './exSelectiveCopy.js';
import {exSheetModeScope,exSheetModePreferenceKey} from './exSheetModePreferences.js';

export function exCopyPreferenceScope(ctx,me){
 const scope=exSheetModeScope(ctx,me);
 return scope?.profileId==='ex-ie515-3.10'?scope:null;
}
export function exCopyPreferenceKey(scope,mode){
 exCopyDefaults(mode);
 const base=exSheetModePreferenceKey(scope);
 return base&&scope.profileId==='ex-ie515-3.10'?base.replace('ex-sheet-mode:v1:','ex-copy-fields:v1:')+':'+(mode===6?'all':'template'):null;
}
function valid(mode,sections){
 const allowed=exCopyDefaults(mode);
 return Array.isArray(sections)&&sections.every(s=>allowed.includes(s))&&new Set(sections).size===sections.length;
}
export function readExCopyPreference(storage,scope,mode){
 const fallback={sections:exCopyDefaults(mode),canSave:false},key=exCopyPreferenceKey(scope,mode);
 if(!key)return {...fallback,status:'unscoped'};
 try{
  const raw=storage.getItem(key);if(raw===null)return {...fallback,status:'empty',canSave:true};
  if(typeof raw!=='string'||raw.length>512)return {...fallback,status:'invalid'};
  const value=JSON.parse(raw);
  if(!value||Array.isArray(value)||Object.keys(value).sort().join(',')!=='sections,version'||value.version!==1||!valid(mode,value.sections))return {...fallback,status:'invalid'};
  return {sections:exCopyDefaults(mode).filter(s=>value.sections.includes(s)),status:'saved',canSave:true};
 }catch{return {...fallback,status:'unavailable'}}
}
export function saveExCopyPreference(storage,scope,mode,sections){
 const current=readExCopyPreference(storage,scope,mode);
 if(!current.canSave)return current;
 if(!valid(mode,sections))return {...current,status:'invalid-selection',canSave:false};
 const selected=exCopyDefaults(mode).filter(s=>sections.includes(s));
 try{storage.setItem(exCopyPreferenceKey(scope,mode),JSON.stringify({version:1,sections:selected}));return {sections:selected,status:'saved',canSave:true};}
 catch{return {...current,status:'unavailable',canSave:false}}
}
export function readBrowserExCopyPreference(scope,mode){
 try{return readExCopyPreference(window.localStorage,scope,mode)}catch{return readExCopyPreference(undefined,scope,mode)}
}
export function saveBrowserExCopyPreference(scope,mode,sections){
 try{return saveExCopyPreference(window.localStorage,scope,mode,sections)}catch{return saveExCopyPreference(undefined,scope,mode,sections)}
}
