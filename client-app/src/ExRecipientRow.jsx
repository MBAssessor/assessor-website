import React,{useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import FieldCodeChoices from './FieldCodeChoices';
import PartyPicker from './PartyPicker';
import {partyEditValues} from './partyApplication';
import {recipientSchema,editRecipientRow,validateRecipientRow} from './exRecipients';

export default function ExRecipientRow({ctx,row,index,numbers,scale,anchor,onSave,onClose}){
 const [draft,setDraft]=useState(()=>structuredClone(row)),[error,setError]=useState('');
 const schema=recipientSchema(ctx.spec),party=partyEditValues(schema,draft.node),country=schema.children.find(c=>c.tag==='Address')?.children.find(c=>c.tag==='country');
 const change=(key,value)=>setDraft(old=>editRecipientRow(ctx.spec,old,key,value));
 const box=(left,top,width,height=24)=>({left,top,width,height});
 const input=(key,label,rect,maxLength,detail=false,placeholder)=> <input style={rect} aria-label={label} title={label} maxLength={maxLength} placeholder={placeholder} value={key==='goods'?draft.goods:(detail?party.details?.[key]:party[key])||''} readOnly={ctx.readOnly} onChange={e=>change(key,e.target.value)}/>;
 const save=()=>{try{validateRecipientRow(ctx.spec,draft,numbers);onSave(draft)}catch(e){setError(e.message)}};
 return <ExNativeDialog title={'8 · Gavėjo '+(index+1)+' eilutė'} width={603} height={461} anchor={anchor} scale={scale} untitled className="ex-recipient-row" onClose={onClose}>
  <label style={box(23,23,100)}>Eil.Nr.</label><output style={box(134,23,80)}>{index+1}</output>
  <label style={box(23,51,108)}>EORI kodas:</label>{input('eori','Gavėjo EORI',box(133,49,123),17)}
  <div className="ex-recipient-picker" style={box(326,49,65,27)}><PartyPicker schema={schema} node={draft.node} readOnly={ctx.readOnly} kinds={['lt','foreign']} showIdentity={false} onChange={node=>setDraft({...draft,node})}/></div>
  <label style={box(23,85,108)}>Įm./Asm. kodas:</label>{input('company_code','Gavėjo įmonės / asmens kodas',box(133,83,185),32,true)}<span className="ex-native-note" style={box(328,85,160)}>- nespausd.</span>
  <strong className="ex-native-rule" style={box(22,118,561)}>Pavadinimas</strong>
  {input('name','Gavėjo pavadinimas, pirma eilutė',box(22,149,498),200)}
  {input('name2','Gavėjo pavadinimas, antra eilutė',box(22,182,498),200,true)}
  <strong className="ex-native-rule" style={box(22,216,561)}>Adresas</strong>
  {input('street','Gavėjo gatvė ir numeris',box(22,248,498),200,false,'Gatvė, nr...')}
  {input('country','Gavėjo šalis',box(22,284,28),2,false,'Šalis')}
  {country&&!ctx.readOnly&&<div className="ex-recipient-country" style={box(50,284,20)}><FieldCodeChoices portal schema={country} spec={ctx.spec} root={ctx.tree} goods={ctx.goods} value={party.country} onChange={v=>change('country',v)}/></div>}
  {input('postcode','Gavėjo pašto kodas',box(77,284,88),17,false,'Indeksas...')}
  {input('city','Gavėjo miestas',box(178,284,282),100,false,'Miestas...')}
  <strong className="ex-native-rule" style={box(22,324,561)}>Prekių numeriai</strong>
  {input('goods','Gavėjo prekių numeriai',box(22,355,498),20000)}
  {error&&<p role="alert" className="ex-recipient-row-error">{error}</p>}
  {!ctx.readOnly&&<button type="button" style={box(197,403,100,29)} onClick={save}>Išsaugoti</button>}
  <button type="button" style={box(305,403,100,29)} onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button>
 </ExNativeDialog>;
}
