// iMDAS 3.10 vol IV pp.378–379, R1078LT–R1081LT. Lookup only.
const bindings={'PreviousDocument.type':'591COM','AdditionalInformation.code':'14CMP','SupportingDocument.type':'12CMP','AdditionalReference.type':'13CMP'};
export function documentCodelist(profileId,path){
 if(profileId!=='im-ie415-3.10')return null;
 for(const parent of ['IE415.Declaration.GoodsShipment.','IE415.Declaration.GoodsShipment.GoodsItem.']){
  if(path?.startsWith(parent)&&bindings[path.slice(parent.length)])return bindings[path.slice(parent.length)];
 }
 return null;
}
