import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import './DiscardChangesDialog.css';

// Keep the discard decision inside the application: native browser confirms
// can block every tab sharing a renderer in an embedded browser.
export function useDiscardConfirmation({dirty,busy=false,onClose,onSave,message='Yra neišsaugotų pakeitimų. Atmesti juos ir uždaryti langą?'}){
 const [open,setOpen]=useState(false);
 const requestClose=()=>{if(busy)return;if(dirty)setOpen(true);else onClose()};
 const discard=()=>{if(!busy){setOpen(false);onClose()}};
 const confirmation=open?<FieldDialog portal title="Neišsaugoti pakeitimai" className="discard-changes-dialog" onClose={()=>setOpen(false)} footer={<>{onSave&&<button type="button" disabled={busy} onClick={()=>{if(!busy){setOpen(false);onSave()}}}>Išsaugoti blanke</button>}<button type="button" onClick={()=>setOpen(false)}>Tęsti redagavimą</button><button type="button" disabled={busy} onClick={discard}>Atmesti pakeitimus</button></>}><p>{message}</p></FieldDialog>:null;
 return {requestClose,confirmation};
}
