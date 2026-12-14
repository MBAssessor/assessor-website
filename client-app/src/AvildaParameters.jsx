import React,{useEffect,useRef} from 'react';
import {useWorkWindowActive} from './WorkWindowContext';
import './AvildaParameters.css';
export default function AvildaParameters({onClose,onDiagnose}){
 const box=useRef(null),focused=useRef(null);
 const active=useWorkWindowActive();
 useEffect(()=>{const node=box.current;if(!active){if(node.open)node.close();return;}node.showModal();if(focused.current?.isConnected)focused.current.focus();return()=>{if(node.contains(document.activeElement))focused.current=document.activeElement;if(node.open)node.close();};},[active]);
 const system=name=><fieldset><legend>{name}</legend>
  <label><input type="checkbox" disabled/> Aktyvus <small>Šios formos susiejimas nepatvirtintas</small></label>
  <label>Serveris<input value="" readOnly placeholder="Neparodyta vietinėje peržiūroje"/></label>
  <label>EORI<input value="" readOnly placeholder="Neparodyta vietinėje peržiūroje"/></label>
  <label>Naudojamas sertifikatas<select disabled><option>Neparodyta vietinėje peržiūroje</option></select></label>
  <button type="button" onClick={onDiagnose}>Veiksmai</button>
 </fieldset>;
 return <dialog ref={box} className="avilda-parameters" aria-labelledby="em-parameter-title" onCancel={e=>{e.preventDefault();onClose();}}>
  <header><span id="em-parameter-title">EM Vartai parametrai</span><button type="button" aria-label="Uždaryti parametrus" onClick={onClose}>×</button></header>
  <div className="avilda-parameters-body">
   <p className="avilda-parameter-note">Šios formos laukų prijungimas prie Web Assessor dar nepatvirtintas. Sertifikatų, serverio ir ryšio nustatymų čia nekeičiame.</p>
   {system('MDAS')}{system('EM-Vartai')}
   <fieldset><legend>Pranešimai…</legend>
    {['Pasikeitus būklei, visada rodyti pasikeitusius įrašus (filtrai ignoruojami)','Įrašus archyvuose gali šalinti tik administratorius','Iškelti nebaigtas ES deklaracijas su besibaigiančiu terminu į sąrašo viršų.'].map(label=><label key={label}><input type="checkbox" disabled/>{label}</label>)}
    <label>Pranešimų tikrinimo dažnis, s.:<input type="number" value="" disabled placeholder="Nepatvirtinta"/></label>
    <label><input type="checkbox" disabled/>Atnaujinti žurnalą automatiškai</label>
    <label><input type="checkbox" disabled/>Rodyti dokumentus EM-Vartai programoje</label>
   </fieldset>
   <fieldset><legend>Proxy serveris</legend><label><input type="checkbox" disabled/>Naudoti proxy serverį</label>
    <label>Adresas<input value="" disabled placeholder="Neparodyta"/></label><label>Vartotojas<input value="" disabled placeholder="Neparodyta"/></label>
    <p>Likusių laukų šio Avildos leidinio įraše nesimato.</p>
   </fieldset>
  </div>
  <footer><button type="button" disabled title="Parametrų vykdymo susiejimas nepatvirtintas">Išsaugoti</button><button type="button" onClick={onClose}>Nutraukti</button></footer>
 </dialog>;
}
