import {paperField,setPaperValue} from './paperBlankModel.js';

export const EX_REGION_PATH='IE515.Declaration.GoodsShipment.GoodsItem.regionOfDispatch';
export function exOriginItemPath(spec,path,tag){
 if(spec?.id!=='ex-ie515-3.10')return null;
 const match=path.match(new RegExp('^(Declaration/GoodsShipment\\[[1-9]\\d*\\]/GoodsItem\\[[1-9]\\d*\\])/'+tag+'\\[1\\]$'));
 return match?.[1]||null;
}
export function exOriginRegionState(spec,tree,path,readOnly=false){
 const item=exOriginItemPath(spec,path,'regionOfDispatch');
 if(!item)return {supported:false,editable:false,required:false};
 const country=paperField(spec,tree,item+'/countryOfOrigin[1]'),region=paperField(spec,tree,path);
 const lt=!country.ambiguous&&country.value==='LT';
 return {supported:true,editable:lt&&!readOnly&&!region.ambiguous&&region.available,required:lt,
  value:region.value,origin:country.value,notice:lt?'34b · Kilmės regionas privalomas. Pasirinkite galiojantį 7LT kodą pagal gamintojo buveinės apskritį; eksportuotojo buveinė taikoma tik pagrįstais kelių apskričių prekių atvejais.':'34b aktyvus tik kai tos pačios prekės34a yra LT. Pakeitus kilmę į kitą šalį regionas išvalomas kartu su pakeitimu.'};
}
export function changeExOrigin(spec,tree,path,value,{readOnly=false}={}){
 const item=exOriginItemPath(spec,path,'countryOfOrigin');
 if(!item||readOnly)throw new Error('Negalima pakeisti šios prekės kilmės.');
 const previous=paperField(spec,tree,path);if(previous.ambiguous)throw new Error('Kilmės šalis nevienareikšmė.');
 if(previous.value===value)return tree;
 let next=setPaperValue(spec,tree,path,value);
 // One explicit change, one form snapshot. Opening records never edits data.
 if(value!=='LT')next=setPaperValue(spec,next,item+'/regionOfDispatch[1]','');
 return next;
}
export function exRegionResponse(data,day){
 if(!data||data.list_id!=='7LT'||data.on!==day||data.field?.path!==EX_REGION_PATH||typeof data.available!=='boolean'||!Array.isArray(data.items)||data.items.length>50||typeof data.has_more!=='boolean')throw new Error('Netinkamas 7LT kodatoriaus atsakymas. Esama reikšmė išsaugota.');
 if((!data.available&&data.items.length)||data.items.some(r=>typeof r.code!=='string'||!r.code||r.code.length>9||typeof r.label!=='string'))throw new Error('Netaisyklingas 7LT įrašas.');
 return data;
}
export function exRegionContext(ctx,path,day){return JSON.stringify([ctx.spec.id,ctx.recordId,ctx.clientId,ctx.userId,ctx.readOnly,path,ctx.tree,day]);}
export function exRegionSelectionAllowed(opened,current,code,data,day){
 return opened===current&&typeof code==='string'&&data?.available===true&&data.on===day&&data.list_id==='7LT'&&data.items.some(r=>r.code===code);
}
