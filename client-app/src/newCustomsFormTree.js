import {initialBdTree} from './bdTypeModel.js';
import {initializeNewExDates} from './exDates.js';
import {initializeNewExGoodsNumber} from './exContainerMode.js';
import {paperField,setPaperValue} from './paperBlankModel.js';

export function initializeStaffFieldDefaults(spec,tree,staffPreferences){
  const code=staffPreferences?.settings?.additional_declaration_type_default;
  const path='Declaration/additionalDeclarationType[1]';
  if(spec.id!=='ex-ie515-3.10'||typeof code!=='string'||!/^[A-Z0-9]$/.test(code))return tree;
  const field=paperField(spec,tree,path);
  if(field.value)return tree;
  return setPaperValue(spec,tree,path,code);
}

// A source-populated new draft and a manual new blank share initialization.
// The initializers preserve existing values; preferences remain explicit staff
// choices. An existing record or a read-only/related form must stay untouched.
export function initializeNewFormTree(spec,tree,{recordId=null,readOnly=false,messageMode=false,
  preferences={ask:true,defaults:null},staffPreferences=null,now=new Date()}={}) {
  if(recordId!=null||readOnly||messageMode||spec.mode!=='new_declaration')return tree;
  return initializeNewExDates(spec,
    initializeNewExGoodsNumber(spec,initializeStaffFieldDefaults(spec,initialBdTree(spec,tree,preferences),staffPreferences)),now);
}
