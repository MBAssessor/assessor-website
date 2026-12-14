import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import FieldCodeChoices from './FieldCodeChoices';
import {paperField} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {taxDraft,taxRowDraft,mergeTaxRow,applyTaxRow,calculateTaxBase,taxTotal,taxValueChanged,sumTaxBases} from './exTaxes';
import './ExTaxes.css';
import {useDiscardConfirmation} from './DiscardChangesDialog';

// Client rectangle and control positions measured in the installed Avilda
// BdBisTaxes editor, then verified in the open desktop application (2026-09-27).
export default function ExTaxRow({ctx,path,selection,anchor,scale,onClose,onDetails}){
 const dialog=useRef(null),[initial]=useState(ctx.tree),[taxes]=useState(()=>taxDraft(ctx.spec,ctx.tree,path));
 const [row,setRow]=useState(()=>taxRowDraft(taxes,selection)),[error,setError]=useState('');
 const [manual,setManual]=useState(()=>{try{return taxValueChanged(row.base.taxAmount,calculateTaxBase(row.base).taxAmount)}catch{return !!row.base.taxAmount}});
 const [openedDraft]=useState(()=>JSON.stringify({row,manual}));
 const [position,setPosition]=useState({left:0,top:0});
 useLayoutEffect(()=>{const place=()=>setPosition({left:Math.max(4,Math.min(anchor.left,window.innerWidth-400*scale-4)),top:Math.max(4,Math.min(anchor.top,window.innerHeight-130*scale-4))});place();window.addEventListener('resize',place);return()=>window.removeEventListener('resize',place)},[anchor,scale]);
 useEffect(()=>{const d=dialog.current,opener=document.activeElement;d.showModal();return()=>{d.close();if(opener?.isConnected)opener.focus()}},[]);
 const run=fn=>{try{setError('');fn()}catch(e){setError(e.message)}};
 const calculate=b=>calculateTaxBase(b);
 const baseChange=(key,value)=>{let base={...row.base,[key]:value};if(!manual&&['amount','quantity','taxRate'].includes(key)){try{base=calculate(base)}catch{base.taxAmount=''}}setRow({...row,base})};
 const change=(key,value)=>setRow({...row,[key]:value});
 const rect=(x,y,width,height=21)=>({left:x,top:y,width,height});
 const input=(key,label,r,isBase=false,locked=false)=>{const value=(isBase?row.base:row)[key];return <input style={r} aria-label={'47 · '+label} title={label} inputMode={isBase?'decimal':undefined} value={value} readOnly={ctx.readOnly||locked} maxLength={24} onChange={e=>(isBase?baseChange:change)(key,e.target.value)}/>};
 const code=(key,label,r)=>{const schema=paperField(ctx.spec,initial,path+'/DutiesAndTaxes[1]/'+key+'[1]').schema;return <span className="ex-row-code" style={r}><input aria-label={'47 · '+label} title={label} maxLength={key==='taxType'?3:1} value={row[key]} readOnly={ctx.readOnly} onChange={e=>change(key,e.target.value.toUpperCase())}/>{!ctx.readOnly&&<FieldCodeChoices schema={schema} spec={ctx.spec} root={initial} goods={paperField(ctx.spec,initial,path).node} value={row[key]} onChange={v=>change(key,v)}/>}</span>};
 let total='0.00';try{total=taxTotal(taxes)||total}catch{total='—'}
 const amountKey=row.base.quantity!==''?'quantity':'amount';
 const formula=amountKey==='amount'?'Suma = pagrindas × norma (%) / 100':'Suma = kiekis × norma (EUR/vnt.)';
 const apply=()=>run(()=>{const saved=manual?row:{...row,base:calculate(row.base)};ctx.onChange(commitSupplementDraft(initial,ctx.tree,applyTaxRow(ctx.spec,initial,path,taxes,selection,saved)));onClose()});
 const {requestClose,confirmation}=useDiscardConfirmation({dirty:!ctx.readOnly&&openedDraft!==JSON.stringify({row,manual}),onClose,onSave:ctx.readOnly?undefined:apply,message:'Mokesčio eilutė pakeista. Išsaugoti pakeitimus blanke, atmesti juos ar tęsti redagavimą?'});
 let separatePayable=false;try{const old=taxes[selection.ti];separatePayable=!!old&&taxValueChanged(old.payableTaxAmount,sumTaxBases(old))}catch{}
 const details=()=>run(()=>onDetails(mergeTaxRow(taxes,selection,row),initial));
 return createPortal(<><dialog ref={dialog} className="ex-tax-row" aria-label="47 · Mokesčio eilutė" style={{...position,transform:`scale(${scale})`}} onCancel={e=>{e.preventDefault();e.stopPropagation();requestClose()}} onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation()}}>
  {code('taxType','Tipas',rect(2,3,46))}
  {input(amountKey,amountKey==='amount'?'Mokesčio pagrindas, EUR':'Mokesčio pagrindas, '+row.base.measurementUnitAndQualifier,rect(49,3,93),true)}
  {input('taxRate',amountKey==='amount'?'Norma, %':'Norma, EUR/vnt.',rect(143,3,98),true)}
  {input('taxAmount','Suma',rect(243,3,101),true,!manual)}
  {code('methodOfPayment','Mokėjimo būdas',rect(346,3,30))}
  <input style={rect(6,36,100,24)} aria-label="47 · Mokesčio algoritmas" value="NEPILD" disabled title="Automatinis tarifo parinkimas dar neįdiegtas"/>
  <label className="ex-row-manual" style={rect(264,26,108,21)} title="Sumą įrašyti ranka"><input type="checkbox" checked={manual} disabled={ctx.readOnly} onChange={e=>{const checked=e.target.checked;setManual(checked);if(!checked)run(()=>setRow({...row,base:calculate(row.base)}))}}/> S#P*N</label>
  <output style={rect(225,52,150,17)}>Iš viso: {total}</output>
  <button className="ex-row-details" style={rect(6,63,103,19)} type="button" onClick={details}>Detalūs duomenys…</button>
  <span className="ex-row-formula" style={rect(113,69,280,16)} title={separatePayable?'Atskirai nustatyta mokėtina suma nekeičiama. Ją galite keisti per Detalūs duomenys.':formula}>{separatePayable?'Mokėtina atskirai: '+row.payableTaxAmount+' EUR':formula}</span>
  {error&&<div className="ex-row-error" role="alert">{error}</div>}
  <button style={rect(74,89,80,23)} type="button" disabled={ctx.readOnly||manual} title="Aritmetinis skaičiavimas pagal įrašytą normą; tarifas automatiškai neparenkamas" onClick={()=>run(()=>setRow({...row,base:calculate(row.base)}))}>Skaičiuoti</button>
  <button style={rect(161,89,80,23)} type="button" disabled={ctx.readOnly} onClick={apply}>Išsaugoti</button>
  <button style={rect(248,89,80,23)} type="button" onClick={requestClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button>
 </dialog>{confirmation}</>,document.body);
}
