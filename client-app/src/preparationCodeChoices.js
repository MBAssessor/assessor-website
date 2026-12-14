// Bind to the exact declaration element; never substitute a similar-looking list.
const root='IE515.Declaration';
const place=root+'.GoodsShipment.Consignment.LocationOfGoods';
const item=root+'.GoodsShipment.GoodsItem';
export const preparationCodeBindings=Object.freeze({
 presentation_office:{path:root+'.CustomsOfficeOfPresentation.referenceNumber',list:'COL'},
 export_office:{path:root+'.CustomsOfficeOfExport.referenceNumber',list:'COL'},
 exit_office:{path:root+'.CustomsOfficeOfExit.referenceNumber',list:'518COM'},
 type_of_location:{path:place+'.typeOfLocation',list:'469COM'},
 qualifier_of_identification:{path:place+'.qualifierOfIdentification',list:'447COM'},
 additional_identifier:{path:place+'.additionalIdentifier',list:'2LT'},
 un_locode:{path:place+'.unLocode',list:'484COM'},
 customs_office:{path:place+'.CustomsOffice.referenceNumber',list:'COL'},
 country:{path:place+'.Address.country',list:'514COM'},
 origin:{path:item+'.countryOfOrigin',list:'419COM'},
 destination_country:{path:item+'.countryOfDestination',list:'419COM'},
 procedure:{path:item+'.Procedure.requestedProcedure',list:'446COM'},
 previous_procedure:{path:item+'.Procedure.previousProcedure',list:'445COM'},
 additional_declaration_type:{path:root+'.additionalDeclarationType',list:'17CMP'},
 currency:{path:root+'.invoiceCurrency',list:'18LT'},
 incoterm:{path:root+'.GoodsShipment.DeliveryTerms.incotermCode',list:'436COM'},
});
export function preparationCodeContext(context={}){
 return Object.fromEntries(['declaration_type','additional_declaration_type','requested_procedure','previous_procedure'].map(key=>[key,String(context[key]||'')]));
}
export function preparationCodePrerequisite(key,context={}){
 if(key==='procedure'&&(!context.declaration_type||!context.additional_declaration_type))return 'Pirmiausia pasirinkite deklaracijos ir papildomą deklaracijos tipą.';
 if(key==='previous_procedure'&&!context.requested_procedure)return 'Pirmiausia pasirinkite prašomą procedūrą.';
 return '';
}
export function preparationCodeResponse(data,key,day){
 const binding=preparationCodeBindings[key];
 if(!binding||!data||data.list_id!==binding.list||data.on!==day||typeof data.available!=='boolean'
    ||!Array.isArray(data.items)||data.items.length>50||typeof data.has_more!=='boolean'
    ||!Array.isArray(data.filters)||data.field?.path!==binding.path)throw new Error('Lauko kodatoriaus atsakymas neatitinka. Esama reikšmė išsaugota.');
 if(data.items.some(row=>typeof row.code!=='string'||!row.code||row.code.length>35||typeof row.label!=='string'))throw new Error('Netaisyklingas kodatoriaus įrašas.');
 if(!data.available&&data.items.length)throw new Error('Neprieinamas kodatorius grąžino pasirinkimus.');
 return data;
}
