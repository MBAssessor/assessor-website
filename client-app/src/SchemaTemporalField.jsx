import React,{useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {temporalParts,composeTemporal} from './schemaTemporal';
import './SchemaTemporalField.css';

export default function SchemaTemporalField({kind='dateTime',value='',onChange,inputProps={},contextKey=''}) {
 const [picker,setPicker]=useState(null),[error,setError]=useState('');
 const input=useRef(null),identity=JSON.stringify([contextKey,value,Boolean(inputProps.readOnly),Boolean(inputProps.disabled),kind]);
 const blocked=Boolean(inputProps.disabled||inputProps.readOnly);
 const label=inputProps['aria-label']||'Data ir laikas';
 function open(){if(blocked)return;setError('');setPicker({...temporalParts(value,kind),identity});}
 function apply(){try{if(blocked||picker.identity!==identity)throw new Error('Lauko aplinka pasikeitė. Atverkite kalendorių iš naujo.');const next=composeTemporal(picker,kind);onChange(next);setPicker(null);}catch(e){setError(e.message);}}
 return <div className="schema-temporal-field">
  <input {...inputProps} ref={input} value={value} onChange={e=>onChange(e.target.value)} onKeyDown={e=>{inputProps.onKeyDown?.(e);if(e.key==='F3'){e.preventDefault();e.stopPropagation();open();}}}/>
  <button type="button" disabled={blocked} aria-label={label+' · atverti kalendorių'} title="Kalendorius (F3)" onClick={open}>▦</button>
  {picker&&<FieldDialog portal title={label+' · data'+(kind==='dateTime'?' ir laikas':'')} className="schema-temporal-dialog" onClose={()=>setPicker(null)} footer={<><button type="button" disabled={blocked||picker.identity!==identity} onClick={apply}>Pritaikyti</button><button type="button" onClick={()=>setPicker(null)}>Nutraukti</button></>}>
   <label>Data<input type="date" aria-label="Pasirinkti datą" value={picker.date} onChange={e=>setPicker({...picker,date:e.target.value})}/></label>
   {kind==='dateTime'&&<label>Laikas<input type="time" step="any" aria-label="Pasirinkti laiką" value={picker.time} onChange={e=>setPicker({...picker,time:e.target.value})}/></label>}
   <p>{picker.zone?'Išsaugomas esamas laiko juostos žymėjimas: '+picker.zone:'Laiko juosta nenurodyta. Ji automatiškai nepriskiriama.'}</p>
   {error&&<p role="alert">{error}</p>}
  </FieldDialog>}
 </div>;
}
