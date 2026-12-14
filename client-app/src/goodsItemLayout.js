// One goods template for EX and IM; absent schema elements retain disabled visual slots.
const blocks=[
 {area:'description',title:'31. Prekės aprašymas ir pakuotės',tags:['descriptionOfGoods','Packaging']},
 {area:'code',title:'32–33. Prekės numeris ir kodas',tags:['goodsItemNumber','CommodityCode','cusCode']},
 {area:'origin',title:'34 / 36 / 37 / 39. Kilmė, procedūra ir preferencija',tags:['countryOfOrigin','countryOfPreferentialOrigin','regionOfDispatch','preference','Procedure','AdditionalProcedure','quotaOrderNumber']},
 {area:'mass',title:'35 / 38 / 41. Masė ir kiekis',tags:['grossMass','netMass','supplementaryUnits']},
 {area:'value',title:'42 / 43 / 45 / 46. Vertė ir įvertinimas',tags:['itemAmountInvoiced','valuationMethod','statisticalValue','valuationIndicators','AdditionsAndDeductions']},
 {area:'documents',title:'40 / 44. Dokumentai ir papildoma informacija',tags:['PreviousDocument','SupportingDocument','AdditionalInformation','AdditionalReference','TransportDocument']},
 {area:'taxes',title:'47. Muitai ir mokesčiai',tags:['DutiesAndTaxes','totalDutiesAndTaxesAmount']},
];
const labels={countryOfPreferentialOrigin:'Preferencinės kilmės šalis',regionOfDispatch:'Išsiuntimo regionas',preference:'36. Preferencija',quotaOrderNumber:'39. Kvotos eilės numeris',itemAmountInvoiced:'42. Prekės sąskaitos suma',valuationMethod:'43. Muitinio įvertinimo metodas',valuationIndicators:'Muitinio įvertinimo požymiai',AdditionsAndDeductions:'45. Pridedamos ir atimamos sumos'};
export function goodsItemLayout(spec,schema){
 if(!['im-ie415-3.10','ex-ie515-3.10'].includes(spec.id)||spec.mode!=='new_declaration'||schema.tag!=='GoodsItem')return [];
 return blocks.map(b=>({...b,slots:b.tags,tags:b.tags.filter(t=>schema.children.some(c=>c.tag===t)),inactiveLabels:labels}));
}