import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import {treeAt,transferTargets,transferDocument,changeDocumentCategory} from './transferDocument';
export default function DocumentTransferDialog({tree,schema,selection,reason,context,readOnly=false,busy=false,onApply,onClose}){
 const {sourcePath,tag,sourceIndex}=selection;
 const category=selection.kind==='category',destinationTag=category?'AdditionalReference':tag;
 const [destinationPath,setDestination]=useState(''),[position,setPosition]=useState(''),[moveReason,setReason]=useState(reason);
 const information=tag==='AdditionalInformation';
 const stale=information&&(selection.beforeTree!==tree||selection.formContext!==context);
 const referenceTag=information?'code':'referenceNumber';
 const source=treeAt(tree,sourcePath)?.children.filter(c=>c.tag===tag)[sourceIndex];
 const reference=source?.children.find(c=>c.tag===referenceTag)?.text||(information?'be kodo':'be nuorodos');
 const targets=category?[]:transferTargets(tree,sourcePath,tag),docs=treeAt(tree,category?sourcePath:destinationPath)?.children.filter(c=>c.tag===destinationTag)||[];
 const checked=!stale&&(category||destinationPath)&&position!==''?(category?changeDocumentCategory(tree,schema,{...selection,destinationIndex:Number(position)},{readOnly}):transferDocument(tree,schema,{...selection,destinationPath,destinationIndex:Number(position)},{readOnly})):null;
 const otherGoods=tag==='SupportingDocument'&&targets.some(t=>/\/GoodsItem\[/.test(t.path));
 return <FieldDialog title={information?'Perkelti papildomą informaciją':category?'Keisti dokumento kategoriją':otherGoods?'Perkelti pateikiamą dokumentą':'Perkelti dokumentą į kitą lygį'} className="customs-transfer-dialog" onClose={onClose}>
 <p>{information?'Pasirinkta informacija:':'Pasirinktas dokumentas:'} <strong>{sourceIndex+1} · {reference}</strong>. Visos reikšmės ir eilės numeris išlieka. Pakeitimas bus neišsaugotame blanke; prieš išsaugodami galėsite jį atšaukti.</p>
 {category?<p>Paskirtis: <strong>papildoma nuoroda toje pačioje prekėje</strong>. Pradinis dokumentas bus pašalintas. Kodas ir eilės numeris nebus keičiami. Nepalaikomi laukai, net tušti, nebus išmetami – jie neleis pakeisti kategorijos.</p>:<label>{otherGoods?'Paskirtis':'Paskirties lygis'}<select value={destinationPath} disabled={readOnly||busy} onChange={e=>{setDestination(e.target.value);setPosition('')}}><option value="">Pasirinkite paskirtį</option>{targets.map(t=><option key={t.path} value={t.path}>{t.label}</option>)}</select></label>}
 <label>Vieta paskirties sąraše<select value={position} disabled={readOnly||busy||(!category&&!destinationPath)} onChange={e=>setPosition(e.target.value)}><option value="">Pasirinkite vietą</option>{Array.from({length:docs.length+1},(_,i)=><option key={i} value={i}>{i===docs.length?'Sąrašo pabaigoje':`Prieš įrašą ${i+1} · ${docs[i].children.find(c=>c.tag===referenceTag)?.text||(information?'be kodo':'be nuorodos')}`}</option>)}</select></label>
 <label>Perkėlimo priežastis<input value={moveReason} onChange={e=>setReason(e.target.value)}/></label>
 {checked&&!checked.ok&&<p role="alert">{checked.error}</p>}
 {stale&&<p role="alert">Blankas arba jo versija pasikeitė. Pasirinkite informaciją iš naujo.</p>}
 <p>Perkėlimas nepatvirtina dokumento tinkamumo pagal visas verslo taisykles. Patikrinkite užpildymą prieš eksportą.</p>
 <button type="button" disabled={readOnly||busy||!checked?.ok||moveReason.trim().length<3} onClick={()=>onApply(checked,moveReason)}>{information?'Perkelti pasirinktą informaciją':category?'Keisti į papildomą nuorodą':'Perkelti pasirinktą dokumentą'}</button> <button type="button" onClick={onClose}>{category?'Atšaukti kategorijos keitimą':'Atšaukti perkėlimą'}</button>
 </FieldDialog>;
}
