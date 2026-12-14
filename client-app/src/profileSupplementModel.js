import {paperField} from './paperBlankModel.js';
export function profileSupplementRows(spec,tree,p,kind='general'){
 const row=(label,path,width='short',groupPath=null)=>({label,path,width,groupPath});
 if(kind==='item')return [row('15a. Šalies siuntėjos kodas',p.goods+'/countryOfDispatch[1]','code'),row('17a. Šalies gavėjos kodas',p.goods+'/countryOfDestination[1]','code'),row('Šalies gavėjos patikslinimas',p.goods+'/ccQualifierOfDestination[1]','code')];
 const C=p.consignment,R=p.root,T=R+'/TransitOperation[1]';
 if(spec.record_type==='LSD')return [
  row('Iškrovimo vieta · UN/LOCODE',C+'/PlaceOfUnloading[1]/unLocode[1]','medium',C+'/PlaceOfUnloading'),
  row('Prižiūrinti muitinės įstaiga',R+'/SupervisingCustomsOffice[1]/referenceNumber[1]'),
  row('Komercinis prekių siuntos registracijos numeris (UCR)',C+'/referenceNumberUCR[1]','long')];
 if(['TR','TIR'].includes(spec.record_type))return [
  row('Saugos ir saugumo požymis',T+'/security[1]','code'),
  row('Transporto išlaidų apmokėjimo būdas',C+'/TransportCharges[1]/methodOfPayment[1]','code'),
  row('Ypatingų aplinkybių rodiklis',T+'/specificCircumstanceIndicator[1]','code'),
  {label:'Šalių, per kurias vežamos prekės, kodai',path:C+'/CountryOfRoutingOfConsignment',group:true},
  row('Verslo registravimo Nr.',T+'/businessRegistrationNumber[1]'),
  row('Gabenimo registracijos Nr.',C+'/ActiveBorderTransportMeans[1]/conveyanceReferenceNumber[1]','medium',C+'/ActiveBorderTransportMeans'),
  row('Pakrovimo vieta',C+'/PlaceOfLoading[1]/location[1]','medium',C+'/PlaceOfLoading'),
  row('Iškrovimo vieta',C+'/PlaceOfUnloading[1]/location[1]','medium',C+'/PlaceOfUnloading'),
  row('Vežėjas · EORI kodas',C+'/Carrier[1]/identificationNumber[1]','medium',C+'/Carrier'),
  row('Kontaktinis asmuo',C+'/Carrier[1]/ContactPerson[1]/name[1]','long'),
  row('Telefonas',C+'/Carrier[1]/ContactPerson[1]/phoneNumber[1]','medium'),
  row('El. paštas',C+'/Carrier[1]/ContactPerson[1]/eMailAddress[1]','long'),
  row('Komercinis prekių siuntos registracijos numeris (UCR)',C+'/referenceNumberUCR[1]','long')];
 const candidates=[row('Saugos ir saugumo požymis',R+'/security[1]','code'),row('Ypatingų aplinkybių rodiklis',R+'/specificCircumstanceIndicator[1]','code'),row('Priėmimo data',p.shipment+'/dateOfAcceptance[1]'),row('Prižiūrinti muitinės įstaiga',R+'/SupervisingCustomsOffice[1]/referenceNumber[1]'),row('Vežėjas · EORI kodas',C+'/Carrier[1]/identificationNumber[1]','medium',C+'/Carrier'),row('Komercinis prekių siuntos registracijos numeris (UCR)',C+'/referenceNumberUCR[1]','long')];
 return candidates.filter(r=>paperField(spec,tree,r.path).available);
}
