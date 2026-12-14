import FullIe515Export from './FullIe515Export.jsx';
import {useEffect,useRef,useState} from 'react';
import {apiGet,apiPost} from './api';

export default function Ie515Export({recordId,datasetId,versionNo,declaration}){
 const [artifact,setArtifact]=useState(null),[dataset,setDataset]=useState(null),[role,setRole]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [legacyApi,setLegacyApi]=useState(false);
 const generation=useRef(0);
 const base=`/api/records/${recordId}/dataset/${datasetId}`;
 useEffect(()=>{const own=++generation.current;setArtifact(null);setDataset(null);setRole('');setError('');setBusy(false);setLegacyApi(false);
  (async()=>{
   let a;try{a=await apiGet(base+'/xml-artifact')}catch(e){if(generation.current!==own)return;if(e.status===404){setLegacyApi(true);return}throw e}
   const d=await apiGet(base);if(generation.current===own){setArtifact(a);setDataset(d);setRole(a.sender_role||d.dataset_json?.metadata?.xml_sender_role||'')}
  })().catch(e=>{if(generation.current===own)setError(e.message)});
  return()=>{generation.current++};
 },[recordId,datasetId]);
 const stored=artifact?.xml_sha256&&/^STORED_/.test(artifact.status||'');
 async function prepare(){if(busy||!role||!dataset)return;const own=generation.current;setBusy(true);setError('');try{
  const a=await apiPost(base+'/xml-artifact',{sender_role:role,expected_dataset_sha256:dataset.dataset_sha256});if(generation.current===own)setArtifact(a);
 }catch(e){if(generation.current===own)setError(e.message)}finally{if(generation.current===own)setBusy(false)}}
 async function download(){if(!stored||busy)return;const own=generation.current;setBusy(true);setError('');try{
  const r=await fetch(base+'/xml-artifact/content',{credentials:'include',redirect:'error'});
  if(!r.ok)throw Error('Išsaugoto XML atsisiųsti nepavyko.');
  const match=/^attachment; filename="([A-Za-z0-9][A-Za-z0-9_-]{0,34}\.xml)"$/.exec(r.headers.get('Content-Disposition')||'');
  if(!match||match[1]!==artifact.download_filename)throw Error('Serveris nepatvirtino deklaracijos XML failo vardo.');
  const blob=await r.blob();if(generation.current!==own)return;
  const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=match[1];document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }catch(e){if(generation.current===own)setError(e.message)}finally{if(generation.current===own)setBusy(false)}}
 if(legacyApi)return <FullIe515Export recordId={recordId} datasetId={datasetId} versionNo={versionNo} declaration={declaration}/>;
 return <section aria-label="Išsaugotas deklaracijos XML" style={{borderTop:'1px solid #475569',marginTop:20,paddingTop:16}}>
  <h3>Šios versijos XML</h3><p>Duomenų versija {versionNo}. Nauji XML kuriami išsaugant formą; atsisiuntimas jų iš naujo negeneruoja.</p>
  {stored?<><p>{artifact.download_filename} · {artifact.status}</p><button type="button" disabled={busy} onClick={download}>Atsisiųsti {artifact.download_filename}</button></>:<><p role="status">{artifact?.reason||'Tikrinama, ar šiai versijai yra išsaugotas XML.'}</p><p>Anksčiau išsaugotai versijai XML galima parengti atskirai, nekeičiant jos duomenų.</p><label>XML siuntėjas <select value={role} disabled={busy} onChange={e=>setRole(e.target.value)}><option value="">Pasirinkite</option><option value="declarant">Deklarantas</option><option value="representative">Atstovas</option></select></label><button type="button" disabled={busy||!role||!dataset} onClick={prepare}>Parengti šios versijos XML</button></>}
  {artifact?.reason&&stored&&<p role="status">{artifact.reason}</p>}
  <p>XML sukūrimas ir XSD patikra nepatvirtina visų verslo taisyklių ar muitinės priėmimo. Šie veiksmai muitinei nesiunčia.</p>
  {error&&<p role="alert">{error}</p>}
 </section>;
}
