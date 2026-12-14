import React,{createContext,useContext,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {mifValue,validateInvoiceText} from './exEditorMetadata';

export const ExMifContext=createContext(null);

export default function ExMifEditor({path}){
 const editor=useContext(ExMifContext),[pending,setPending]=useState(null),[amount,setAmount]=useState(''),[error,setError]=useState('');
 const live=useRef(null);live.current=editor;
 if(!editor)return null;
 const source=mifValue(editor.metadata,path);
 const same=p=>{const v=live.current;return v&&!v.readOnly&&!v.busy&&v.tree===p.tree&&v.metadata===p.metadata&&v.context===p.context&&mifValue(v.metadata,path).goodsId===p.goodsId};
 const stale=pending&&!same(pending);
 function open(){if(editor.readOnly||editor.busy)return;setPending({...editor,goodsId:source.goodsId});setAmount(source.text??'');setError('')}
 function apply(){
  if(!pending||!same(pending)){setError('Blankas arba prekė pasikeitė. Atverkite MIF iš naujo.');return}
  try{const text=amount===''?null:validateInvoiceText(amount);editor.onApply(path,text,pending);setPending(null);setError('')}catch(e){setError(e.message)}
 }
 return <section className="ex-mif-invoice" aria-label="Prekės MIF sąskaitos šaltinis">
  <strong>42 · Sąskaitos vertė</strong>{' '}<output data-mif-state={source.status} aria-label="42 sąskaitos vertė">{source.display}</output>{' '}<span>{editor.currency||'Valiuta nenurodyta'}</span>
  {source.status==='known-empty'&&<small> · Žinomai tuščias MIF šaltinis; rodomas 0, jis neįrašomas į šaltinį.</small>}
  {!editor.readOnly&&<button type="button" disabled={editor.busy||!source.goodsId} onClick={open}>45 MIF · Sąskaitos suma</button>}
  {pending&&<FieldDialog title="45 MIF · Prekės sąskaitos suma" closeLabel="Nutraukti" onClose={()=>{setPending(null);setError('')}}>
   <p>Šios prekės sąskaitos suma. Valiuta ir kursas bendri deklaracijai; statistinė vertė ir išlaidos čia neperskaičiuojamos.</p>
   {source.status==='unavailable'&&<p>MIF šaltinis nepasiekiamas. Jis neatkuriamas iš statistinės vertės. Patvirtinę tuščią įvestį pažymėsite šaltinį kaip žinomai tuščią.</p>}
   <label>Sąskaitos suma<input inputMode="decimal" maxLength={200} value={amount} onChange={e=>setAmount(e.target.value)}/></label>
   <p>Neigiamos reikšmės neleidžiamos. Naudokite tašką; įvestas tekstas išsaugomas be apvalinimo. Juodraštį išsaugosite atskirai.</p>
   {stale&&<p role="alert">Blankas arba jo versija pasikeitė. Nutraukite ir atverkite MIF iš naujo.</p>}
   {error&&<p role="alert">{error}</p>}
   <button type="button" disabled={stale} onClick={apply}>Taikyti šiai prekei</button>
  </FieldDialog>}
 </section>;
}
