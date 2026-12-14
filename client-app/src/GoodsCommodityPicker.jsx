import React, {useState} from 'react';
import ExCommodityCodes from './ExCommodityCodes.jsx';

export default function GoodsCommodityPicker({value,disabled,label,onChange}) {
  const [open,setOpen]=useState(false);
  return <><button type="button" disabled={disabled} aria-label={label+' — pasirinkti iš klasifikatoriaus'} onClick={()=>setOpen(true)} style={{whiteSpace:'nowrap',minWidth:110}}>{value||'Pasirinkti kodą'} ▾</button>
    {open&&<ExCommodityCodes initialCode={value||''} readOnly={disabled} onClose={()=>setOpen(false)} onSelect={row=>{if(!disabled)onChange(row.code);}}/>}
  </>;
}
