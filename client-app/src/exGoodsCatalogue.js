import {paperField,replacePaperNode} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';

function validChoice(choice,targetClientId){
 if(!choice||choice.selectable!==true||typeof choice.id!=='string'||!choice.id||!Number.isSafeInteger(choice.version)||choice.version<1||!Number.isSafeInteger(targetClientId)||targetClientId<1||choice.client_id!==targetClientId)throw new Error('Pasirinkite aktyvų šios kliento aplinkos prekių katalogo įrašą.');
 if(!/^[0-9]{8}$/.test(choice.code)||typeof choice.source_code!=='string'||!/^(?:[0-9]{8}|[0-9]{10})$/.test(choice.source_code)||choice.source_code.slice(0,8)!==choice.code)throw new Error('Katalogo EX kodas netinkamas.');
 if(typeof choice.description!=='string'||!choice.description.trim()||choice.description.length>510||/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(choice.description))throw new Error('Katalogo aprašas netinkamas.');
}

export function goodsCataloguePreview(spec,tree,path,choice,{targetClientId,changeCode=true,changeDescription=true,readOnly=false,conditions=[]}={}){
 if(spec.id!=='ex-ie515-3.10'||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(path))throw new Error('Pasirinkite EX prekės įrašą.');
 if(readOnly)throw new Error('Blankas atvertas tik peržiūrai.');
 if(typeof changeCode!=='boolean'||typeof changeDescription!=='boolean'||(!changeCode&&!changeDescription))throw new Error('Pasirinkite kodą ir (arba) aprašą.');
 validChoice(choice,targetClientId);
 const item=paperField(spec,tree,path);
 if(!item.node||item.ambiguous)throw new Error('Prekės įrašas nerastas arba nevienareikšmis.');
 const changes=[
  {path:path+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]',value:choice.code.slice(0,6),enabled:changeCode},
  {path:path+'/CommodityCode[1]/combinedNomenclatureCode[1]',value:choice.code.slice(6),enabled:changeCode},
  {path:path+'/descriptionOfGoods[1]',value:choice.description,enabled:changeDescription},
 ];
 for(const change of changes){
  const field=paperField(spec,tree,change.path);
  if(!field.available||!field.schema||field.schema.children.length||field.ambiguous)throw new Error('Prekės laukas nerastas arba nevienareikšmis.');
  change.before=field.value;change.after=change.enabled?change.value:field.value;
  if(change.before===change.after)continue;
  if(field.schema.facets?.maxLength&&change.after.length>Number(field.schema.facets.maxLength))throw new Error('Katalogo reikšmė viršija EX lauko ilgį. Reikšmė nebus trumpinama.');
  if(change.path.endsWith('/descriptionOfGoods[1]')&&change.after!==change.after.trim())throw new Error('EX aprašas negali prasidėti arba baigtis tarpu. Patikslinkite katalogo kortelę arba pasirinkite tik kodą.');
  const parts=change.path.split('/');
  for(let end=2;end<=parts.length;end++){
   const state=conditionalFieldState(conditions,parts.slice(0,end).join('/'),change.before);
   if(state.prohibited||state.disabled)throw new Error(state.reason||'Šis laukas pagal procedūrą neaktyvus.');
  }
 }
 return {codeBefore:changes[0].before+changes[1].before,codeAfter:changes[0].after+changes[1].after,
  descriptionBefore:changes[2].before,descriptionAfter:changes[2].after,changes:changes.filter(c=>c.before!==c.after)};
}

export function applyGoodsCatalogue(spec,initial,current,path,choice,options={}){
 if(current!==initial)throw new Error('Deklaracija pasikeitė. Atverkite prekių katalogą iš naujo.');
 const preview=goodsCataloguePreview(spec,initial,path,choice,options);
 let next=initial;
 for(const change of preview.changes){const field=paperField(spec,next,change.path);next=replacePaperNode(spec,next,change.path,{...(field.node||{}),tag:field.schema.tag,text:change.after,children:[]})}
 return next;
}
