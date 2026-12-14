import React, { useEffect, useRef, useState } from 'react';
export default function SignerConnection({ requestId, onStatus, onCompleted }) {
  const [status,setStatus]=useState(null),[code,setCode]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const callbacks=useRef({onStatus,onCompleted});callbacks.current={onStatus,onCompleted};
  const previous=useRef(null);
  const generation=useRef(0);
  const base=`/api/admin/bap-cert-requests/${requestId}/helper`;
  async function update(expectedGeneration=generation.current){
    try{
      const r=await fetch(`${base}/status`,{credentials:'include'});if(!r.ok)throw new Error('Pagalbininko būsenos gauti nepavyko.');
      const s=await r.json();if(generation.current!==expectedGeneration)return;
      setError('');setStatus(s);callbacks.current.onStatus(s);
      if(previous.current && previous.current!==s.job_status && ['done','failed','expired'].includes(s.job_status))callbacks.current.onCompleted?.();
      previous.current=s.job_status;
    }catch(e){if(generation.current!==expectedGeneration)return;setError(e.message);setStatus(null);callbacks.current.onStatus(null);}
  }
  useEffect(()=>{
    const expectedGeneration=++generation.current;
    previous.current=null;setStatus(null);setCode('');setError('');setBusy(false);
    update(expectedGeneration);const timer=setInterval(()=>update(expectedGeneration),5000);
    return()=>{generation.current++;clearInterval(timer);};
  },[base]);
  async function action(name){
    const expectedGeneration=generation.current;
    setBusy(true);setError('');
    try{
      const r=await fetch(`${base}/${name}`,{method:'POST',credentials:'include',headers:{'X-Bap-Action':'test-login'}});
      const result=await r.json();if(generation.current!==expectedGeneration)return;
      if(!r.ok)throw new Error(typeof result.detail==='string'?result.detail:'Veiksmas nepavyko.');
      setCode(result.code||'');await update(expectedGeneration);
    }catch(e){if(generation.current===expectedGeneration)setError(e.message);}finally{if(generation.current===expectedGeneration)setBusy(false);}
  }
  const labels={queued:'Užduotis laukia Windows pagalbininko.',signing:'Windows pagalbininkas pasirašo užklausą.',confirming:'Parašas gautas. Linux serveris laukia muitinės patikros atsakymo.',done:'Užduotis baigta. Rezultatas pateiktas suvestinėje.',failed:'Užduotis nepavyko. Patikrinkite sertifikatą ir bandykite iš naujo.',expired:'Užduoties laikas baigėsi. Patikrinkite pagalbininką ir pradėkite iš naujo.'};
  const historicalJob=['done','failed','expired'].includes(status?.job_status);
  const controlStyle={background:busy?'#e2e8f0':'#175e42',color:busy?'#334155':'#ffffff',border:'1px solid '+(busy?'#94a3b8':'#175e42'),opacity:1,cursor:busy?'not-allowed':'pointer'};
  return <div style={{padding:14,border:'1px solid #94a3b8',borderRadius:8,marginBottom:16}}>
    <h4>Windows pasirašymo pagalbininkas</h4>
    <p role="status"><strong>{!status?'Tikrinama…':status.connected?'Prisijungęs':status.paired?'Susietas, bet nepasiekiamas':'Nesusietas'}</strong>{status?.paired && status.device_name?` · ${status.device_name}`:''}</p>
    {status && !status.paired && <p>Automatiniam pasirašymui reikia galiojančio susiejimo. Jei pagalbininkas jau įdiegtas, gaukite naują kodą ir naudokite esamą darbalaukio nuorodą.</p>}
    {status && !status.paired && status.device_name && <p>Anksčiau susietas įrenginys: {status.device_name}.</p>}
    <p>Po vienkartinio įdiegimo ir susiejimo užduotys pasirašomos automatiškai — ZIP ir XML kiekvieną kartą siųsti nereikia. Privatus raktas lieka Windows.</p>
    {status?.job_status && <p role="status"><strong>{historicalJob?'Ankstesnė pasirašymo užduotis: ':'Dabartinė pasirašymo užduotis: '}</strong>{labels[status.job_status]}{historicalJob && ' Tai ne dabartinio pagalbininko pasiekiamumo patvirtinimas.'}</p>}
    {status?.last_error && <p role="alert">{historicalJob?'Ankstesnės užduoties klaida: ':''}{status.last_error}</p>}
    {error && <p role="alert">{error}</p>}
    <details><summary>Įdiegti arba susieti pagalbininką</summary>
      <ol>
        <li><a href={`${base}/download`}>Atsisiųsti Windows pagalbininką (vieną kartą)</a> ir išskleisti ZIP.</li>
        <li><button type="button" style={controlStyle} disabled={busy} onClick={()=>action('pair-code')}>Gauti susiejimo kodą</button>{code && <p>Kodas galioja 5 minutes: <code style={{overflowWrap:'anywhere',userSelect:'all'}}>{code}</code></p>}</li>
        <li>Paleisti <strong>1_IDIEGTI.cmd</strong> ir įklijuoti kodą. Pakartotiniam susiejimui naudoti darbalaukio nuorodą <strong>Susieti Web Assessor {requestId}</strong>.</li>
      </ol>
      <p>Programa paleidžiama prisijungus prie jūsų Windows vartotojo. Susiejimas galioja 7 dienas; jam pasibaigus pakanka naujo kodo, pakartotinai diegti nereikia.</p>
    </details>
    {status?.paired && <button type="button" style={controlStyle} disabled={busy} onClick={()=>action('disconnect')}>Atsieti pagalbininką</button>}
  </div>;
}
