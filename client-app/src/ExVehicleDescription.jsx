import React,{useEffect,useLayoutEffect,useState} from 'react';
import {apiPost} from './api';
import {paperField} from './paperBlankModel';
import {fieldContext} from './FieldCodeChoices';
import {referenceLabel} from './referenceLabel';
import {DEFAULT_VEHICLE_TEMPLATE,generateVehicleDescription,appendVehicleDescriptionRow} from './exVehicleDescription';

const explain=result=>[
 ...(result.unresolved||[]).map(item=>`${item.field==='brand'?'Markė':'Kuras'} ${item.code}: laukiamas ${item.listId} žinyno pavadinimas.`),
 ...(result.problems||[]).map(item=>`${item.token}: patikslinkite skaitinę lauko reikšmę.`)
];

// Formula, auto mode and output are dialog-local. They are never XML fields or
// unscoped browser preferences. Only the parent can commit the reviewed output.
export function useVehicleDescription({enabled,ctx,path,fields,description,locked,ownerKey}){
 const [template,setTemplate]=useState(DEFAULT_VEHICLE_TEMPLATE),[automatic,setAutomatic]=useState(true),[output,setOutput]=useState(description),[replaceDescription,setReplaceDescription]=useState(false),[labels,setLabels]=useState({}),[lookupErrors,setLookupErrors]=useState({}),[retry,setRetry]=useState(0),[actionError,setActionError]=useState('');
 const node=paperField(ctx.spec,ctx.tree,path).node,context=JSON.stringify(fieldContext(ctx.tree,node));
 const brandPath=paperField(ctx.spec,ctx.tree,path+'/Vehicle[1]/brand[1]').schema?.path,fuelPath=paperField(ctx.spec,ctx.tree,path+'/Vehicle[1]/typeOfFuel[1]').schema?.path;
 const brand=fields.brand||'',fuel=fields.typeOfFuel||'';
 useEffect(()=>{
  if(!enabled)return;let active=true;
  setLabels({});setLookupErrors({});
  for(const [tag,code,schemaPath] of [['brand',brand,brandPath],['typeOfFuel',fuel,fuelPath]]){
   if(!code||!schemaPath)continue;
   apiPost('/api/reference-data/field-choices',{profile_id:ctx.spec.id,path:schemaPath,...JSON.parse(context),q:code,offset:0}).then(data=>{
    if(!active)return;
    const found=(data.items||[]).filter(row=>String(row.code)===code),unique=[...new Set(found.map(row=>referenceLabel(row.label)).filter(Boolean))];
    if(data.available===false||unique.length!==1)throw new Error(data.notice||'Nerastas vienareikšmis kodo pavadinimas.');
    setLabels(previous=>({...previous,[tag]:{code,label:unique[0]}}));
   }).catch(error=>{if(active)setLookupErrors(previous=>({...previous,[tag]:error.message}))});
  }
  return()=>{active=false};
 },[enabled,ctx.spec,ctx.tree,ownerKey,path,context,brand,fuel,brandPath,fuelPath,retry]);
 const input={fields,labels,template,output};
 const generated=generateVehicleDescription(input);
 // Each async label response must still match its draft code. It may update
 // preview only, including when replacement was selected; never ctx.onChange.
 useLayoutEffect(()=>{
  if(!enabled||!automatic||locked)return;
  const result=generateVehicleDescription({fields,labels,template,output:''});
  if(!result.blocked&&!result.empty)setOutput(result.text);
 },[enabled,automatic,locked,fields,labels,template]);
 useLayoutEffect(()=>{setReplaceDescription(false)},[output]);
 const copy=token=>{
  if(locked||automatic)return;
  const result=token?appendVehicleDescriptionRow({...input,token,automatic:false}):generateVehicleDescription(input);
  setActionError(explain(result).join(' '));if(!result.blocked)setOutput(result.text);
 };
 const length=Array.from(output).length,problems=automatic?explain(generated):actionError?[actionError]:[];
 const invalid=length>512||(automatic&&generated.blocked);
 return {template,automatic,output,replaceDescription,labels,lookupErrors,length,invalid,problems,
  setTemplate:value=>{if(Array.from(value).length<=4096)setTemplate(value);setActionError('')},setAutomatic:value=>{setAutomatic(value);setActionError('')},setOutput:value=>{setOutput(value);setActionError('')},setReplaceDescription,
  copy,clear:()=>{if(!locked&&!automatic){setOutput('');setActionError('')}},restore:()=>{if(!locked)setTemplate(DEFAULT_VEHICLE_TEMPLATE)},retry:()=>setRetry(value=>value+1)};
}

export default function ExVehicleDescription({model,original,locked,descriptionLocked,descriptionReason}){
 const m=model;
 return <section className="ex-vehicle-description" aria-label="Automobilio prekės aprašymo formavimas">
  <div className="ex-vehicle-caption-row"><label><span>Prekės aprašymas</span><textarea aria-label="Automobilio aprašymo peržiūra" value={m.output} readOnly={locked||m.automatic} onChange={event=>m.setOutput(event.target.value)}/></label><button type="button" title="Išvalyti aprašymo peržiūrą" aria-label="Išvalyti aprašymo peržiūrą" disabled={locked||m.automatic} onClick={m.clear}>×</button></div>
  <div className="ex-vehicle-auto"><label><input type="checkbox" checked={m.automatic} disabled={locked} onChange={event=>m.setAutomatic(event.target.checked)}/> Automatiškai formuoti aprašymą</label><output aria-label="Aprašymo ilgis">{m.length} / 512</output></div>
  <div className="ex-vehicle-template-row"><label><span>Šablonas</span><textarea aria-label="Automobilio aprašymo šablonas" value={m.template} maxLength={4096} readOnly={locked} onChange={event=>m.setTemplate(event.target.value)}/></label><div><button type="button" title="Sudaryti aprašymą iš visų laukų" aria-label="Sudaryti aprašymą" disabled={locked||m.automatic} onClick={()=>m.copy()}>↓</button><button type="button" title="Atkurti pradinį šabloną" aria-label="Atkurti pradinį šabloną" disabled={locked} onClick={m.restore}>↶</button></div></div>
  <label className="ex-vehicle-replace"><input type="checkbox" checked={m.replaceDescription} disabled={locked||descriptionLocked} onChange={event=>m.setReplaceDescription(event.target.checked)}/> Pritaikant kortelę pakeisti 31 laukelio aprašymą</label>
  {m.replaceDescription&&<details className="ex-vehicle-before"><summary>Esamas 31 laukelio tekstas</summary><pre>{original||'(tuščias)'}</pre></details>}
  {descriptionReason&&<p>{descriptionReason}</p>}
  {m.length>512&&<p role="alert">Aprašyme yra {m.length} ženklų. Leidžiama 512; tekstas nenukirptas. Išjunkite automatinį formavimą ir patikslinkite tekstą.</p>}
  {m.problems.length>0&&<p role="status">{m.problems.join(' ')}</p>}
  {Object.keys(m.lookupErrors).length>0&&<p role="status">Nepavyko gauti markės arba kuro pavadinimo. <button type="button" onClick={m.retry}>Bandyti dar kartą</button></p>}
 </section>;
}
