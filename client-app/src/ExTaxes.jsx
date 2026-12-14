import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import FieldCodeChoices from './FieldCodeChoices';
import {paperField} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {taxDraft,newTax,newTaxBase,applyTaxes,calculateTaxBase,sumTaxBases,taxTotal,taxValueChanged} from './exTaxes';
import './ExTaxes.css';
import {useDiscardConfirmation} from './DiscardChangesDialog';

export default function ExTaxes({ctx,path,onClose,selection={ti:0,bi:0},initialTaxes,initialTree}){
 const [initial]=useState(initialTree||ctx.tree),[taxes,setTaxes]=useState(()=>initialTaxes||taxDraft(ctx.spec,ctx.tree,path));
 const [selected,setSelected]=useState(selection.ti),[baseIndex,setBaseIndex]=useState(selection.bi),[error,setError]=useState('');
 const tax=taxes[selected],base=tax?.bases[baseIndex];
 const change=(key,v)=>setTaxes(rows=>rows.map((r,i)=>i===selected?{...r,[key]:v}:r));
 const changeBase=(key,v)=>change('bases',tax.bases.map((r,i)=>i===baseIndex?{...r,[key]:v}:r));
 const run=fn=>{try{setError('');fn()}catch(e){setError(e.message)}};
 const apply=()=>run(()=>{ctx.onChange(commitSupplementDraft(initial,ctx.tree,applyTaxes(ctx.spec,initial,path,taxes)));onClose()});
 const [openedTaxes]=useState(()=>JSON.stringify(taxDraft(ctx.spec,initial,path)));
 const {requestClose,confirmation}=useDiscardConfirmation({dirty:!ctx.readOnly&&openedTaxes!==JSON.stringify(taxes),onClose,onSave:ctx.readOnly?undefined:apply,message:'Mokesčių duomenys pakeisti. Išsaugoti pakeitimus blanke, atmesti juos ar tęsti redagavimą?'});
 const code=(key,label,isBase=false)=>{const item=isBase?base:tax,edit=isBase?changeBase:change,field=paperField(ctx.spec,initial,path+'/DutiesAndTaxes[1]/'+(isBase?'TaxBase[1]/':'')+key+'[1]');return <label>{label}<span className="ex-tax-code"><input aria-label={'47 · '+label} value={item[key]} maxLength={isBase?4:key==='taxType'?3:1} readOnly={ctx.readOnly} onChange={e=>edit(key,e.target.value.toUpperCase())}/>{!ctx.readOnly&&<FieldCodeChoices schema={field.schema} spec={ctx.spec} root={initial} goods={paperField(ctx.spec,initial,path).node} value={item[key]} onChange={v=>edit(key,v)}/>}</span></label>};
 const input=(key,label,isBase=false)=>{const obj=isBase?base:tax;return <label>{label}<input aria-label={'47 · '+label} inputMode="decimal" maxLength={24} value={obj[key]} readOnly={ctx.readOnly} onChange={e=>(isBase?changeBase:change)(key,e.target.value)}/></label>};
 let total='—';try{total=taxTotal(taxes)||'0.00'}catch{}
 let computed='—';try{if(tax)computed=sumTaxBases(tax)}catch{}
 const currentValue=paperField(ctx.spec,initial,path+'/statisticalValue[1]').value;
 const previousValue=paperField(ctx.spec,initial,path).node?.paper_data?.tax_review?.statistical_value;
 return <><FieldDialog portal className="ex-taxes" title="47 · Mokesčių apskaičiavimas" onClose={requestClose} footer={<><output>Iš viso mokėtina: {total} EUR</output>{!ctx.readOnly&&<button type="button" onClick={apply}>Pritaikyti blanke</button>}<button type="button" onClick={requestClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  <div className="ex-taxes-content">
   <div className="ex-taxes-tools"><button type="button" disabled={ctx.readOnly||taxes.length>=99} onClick={()=>{setTaxes([...taxes,newTax()]);setSelected(taxes.length);setBaseIndex(0)}}>Pridėti mokestį</button><span>Prekės statistinė vertė: {currentValue||'—'} EUR</span></div>
   {previousValue!==undefined&&taxValueChanged(previousValue,currentValue)&&<p role="alert">46 laukelio vertė pasikeitė. Peržiūrėkite mokesčių pagrindus ir sumas prieš pritaikydami.</p>}
   <div className="ex-taxes-scroll"><table aria-label="47 · Mokesčių sąrašas"><thead><tr><th>Rūšis</th><th>Pagrindas</th><th>Norma</th><th>Mokėtina suma</th><th>M. b.</th></tr></thead><tbody>{taxes.map((t,i)=><tr key={i} tabIndex={0} aria-selected={selected===i} onClick={()=>{setSelected(i);setBaseIndex(0)}} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();setSelected(i);setBaseIndex(0)}}}><td>{t.taxType||'…'}</td><td>{t.bases.length===1?t.bases[0].amount||t.bases[0].quantity:t.bases.length+' pagrindai'}</td><td>{t.bases.length===1?t.bases[0].taxRate:'…'}</td><td>{t.payableTaxAmount||'…'}</td><td>{t.methodOfPayment}</td></tr>)}</tbody></table>{!taxes.length&&<p>Mokesčių neįrašyta.</p>}</div>
   {tax&&<><div className="ex-tax-header">{code('taxType','Rūšis')}{input('payableTaxAmount','Mokėtina suma')}{code('methodOfPayment','Mokėjimo būdas')}<button type="button" disabled={ctx.readOnly} onClick={()=>{setTaxes(taxes.filter((_,i)=>i!==selected));setSelected(Math.max(0,selected-1));setBaseIndex(0)}}>Pašalinti mokestį</button></div>
   <fieldset><legend>Mokesčio pagrindai</legend><div className="ex-tax-bases">{tax.bases.map((b,i)=><button type="button" key={i} aria-pressed={baseIndex===i} onClick={()=>setBaseIndex(i)}>Pagrindas {i+1}</button>)}<button type="button" disabled={ctx.readOnly||tax.bases.length>=99} onClick={()=>{change('bases',[...tax.bases,newTaxBase()]);setBaseIndex(tax.bases.length)}}>+ Pridėti pagrindą</button></div>
   {base&&<><div className="ex-tax-base-fields">{input('amount','Pagrindo suma, EUR',true)}{input('quantity','Pagrindo kiekis',true)}{code('measurementUnitAndQualifier','Mato vnt.',true)}{input('taxRate','Norma',true)}{input('taxAmount','Apskaičiuota suma',true)}</div><div className="ex-tax-actions"><span>{base.amount?'Suma = pagrindo suma × norma (%) / 100':'Suma = kiekis × norma (EUR už nurodytą vienetą)'}</span><button type="button" disabled={ctx.readOnly} onClick={()=>run(()=>changeBase('taxAmount',calculateTaxBase(base).taxAmount))}>Skaičiuoti P × N</button><button type="button" disabled={ctx.readOnly||tax.bases.length===1} onClick={()=>{change('bases',tax.bases.filter((_,i)=>i!==baseIndex));setBaseIndex(Math.max(0,baseIndex-1))}}>Pašalinti pagrindą</button></div></>}
   </fieldset><div className="ex-tax-actions"><output>Pagrindų mokesčių suma: {computed} EUR</output><button type="button" disabled={ctx.readOnly} onClick={()=>run(()=>change('payableTaxAmount',sumTaxBases(tax)))}>Perkelti į mokėtiną sumą</button></div></>}
   <p className="ex-tax-note">Normą ir mokėtiną sumą įrašykite pagal taikomą tarifą. „Skaičiuoti P × N“ apskaičiuoja pasirinktą pagrindą; tarifo pagal prekės kodą neparenka.</p>
   {error&&<p role="alert">{error}</p>}
  </div>
 </FieldDialog>{confirmation}</>;
}
