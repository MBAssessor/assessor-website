import {paperField,setPaperValue,replacePaperNode} from './paperBlankModel.js';

function checked(spec,tree,path,choice){
 if(spec.id!=='ex-ie515-3.10'||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(path))throw new Error('Pasirinkite EX prekės įrašą.');
 const field=paperField(spec,tree,path);
 if(!field.node||field.ambiguous)throw new Error('Prekės įrašas nerastas arba nevienareikšmis.');
 if(!choice||choice.selectable!==true||!Number.isSafeInteger(choice.id)||choice.id<1||!/^\d{8}$/.test(choice.code)||!/^[A-Z0-9]{3,4}$/.test(choice.unit))throw new Error('Pasirinkite prekės kodą, o ne hierarchijos antraštę.');
 return field.node;
}

export function exCommoditySelectionPreview(spec,tree,path,choice,{updateUnit=false,clearQuantity=false}={}){
 const node=checked(spec,tree,path,choice),commodity=path+'/CommodityCode[1]';
 const value=subpath=>{const f=paperField(spec,tree,subpath);if(!f.available||f.ambiguous)throw new Error('Prekės duomenys nevienareikšmiai.');return f.value};
 const codeBefore=value(commodity+'/harmonisedSystemSubheadingCode[1]')+value(commodity+'/combinedNomenclatureCode[1]');
 const unitBefore=node.paper_data?.values?.supplementary_unit||'',quantityBefore=value(path+'/supplementaryUnits[1]');
 if(typeof updateUnit!=='boolean'||typeof clearQuantity!=='boolean'||(clearQuantity&&!updateUnit))throw new Error('Kiekį galima išvalyti tik aiškiai pritaikant vieneto pakeitimą.');
 const unitHint=choice.unit==='KGM'?'':choice.unit;
 return {codeBefore,codeAfter:choice.code,unitBefore,unitHint,unitAfter:updateUnit?unitHint:unitBefore,
  quantityBefore,quantityAfter:clearQuantity?'':quantityBefore,
  descriptionBefore:value(path+'/descriptionOfGoods[1]'),descriptionChanged:false};
}

export function applyExCommodityCode(spec,tree,path,choice,options={}){
 const preview=exCommoditySelectionPreview(spec,tree,path,choice,options);
 let next=setPaperValue(spec,tree,path+'/CommodityCode[1]/harmonisedSystemSubheadingCode[1]',choice.code.slice(0,6));
 next=setPaperValue(spec,next,path+'/CommodityCode[1]/combinedNomenclatureCode[1]',choice.code.slice(6));
 if(options.updateUnit){
  const node=paperField(spec,next,path).node,data=node.paper_data||{version:1,profile:spec.id};
  next=replacePaperNode(spec,next,path,{...node,paper_data:{...data,values:{...(data.values||{}),supplementary_unit:preview.unitAfter}}});
 }
 if(options.clearQuantity)next=setPaperValue(spec,next,path+'/supplementaryUnits[1]','');
 return next;
}
