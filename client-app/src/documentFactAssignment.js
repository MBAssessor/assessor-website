// Operator-selected fact -> saved INV item. No count/description-based matching.
const clone=v=>JSON.parse(JSON.stringify(v));
const canonical=v=>JSON.stringify(v,(_,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.entries(x).sort(([a],[b])=>a.localeCompare(b))):x);
export function assignDocumentFact({state,lines,candidateId,targetLineId,reviewed,reason}){
  const proposals=state?.document_fact_proposals;
  if(!state?.can_edit||!state.source_current||proposals?.version!=='document_fact_allocation_v1'
    ||proposals.source_fingerprint!==state.source_fingerprint||proposals.registry_revision!==state.registry_revision
    ||proposals.goods_revision!==state.revision)throw Error('Pasikeitė dokumentų arba prekių registras. Atnaujinkite pasiūlymus.');
  const candidate=proposals.candidates.find(item=>item.candidate_id===candidateId);
  if(!candidate||!['origin','hs_code'].includes(candidate.field)||candidate.classification_verified!==false)throw Error('Dokumento faktas nebeaktualus.');
  if(reviewed!==true||typeof reason!=='string'||reason.trim()!==reason||reason.length<3||reason.length>700||/[\p{Cc}\p{Cf}\p{Cs}]/u.test(reason))
    throw Error('Patvirtinkite dokumento fakto ryšį su pasirinkta INV preke ir paaiškinkite.');
  const old=state.lines.find(row=>row.line_id===targetLineId),current=lines.find(row=>row.line_id===targetLineId);
  if(!old||!current||old.logical_document_id!==current.logical_document_id
    ||!state.confirmed_invoices.some(doc=>doc.logical_id===current.logical_document_id))throw Error('Pasirinkite konkrečią išsaugotą INV prekę.');
  const context=row=>{
    const copy=clone(row);for(const name of ['origin','hs_code','manual_reason','document_fact_allocations'])delete copy[name];
    if(copy.field_provenance){delete copy.field_provenance.origin;delete copy.field_provenance.hs_code}return canonical(copy);
  };
  if(context(old)!==context(current))throw Error('Prekės įvestis pakeista. Ji išsaugota; prieš priskirdami faktą išsaugokite darbo registrą.');
  if(current[candidate.field]!=null&&current[candidate.field]!=='')throw Error('Esama prekės reikšmė neperrašyta.');
  const evidence=candidate.evidence;
  if(!evidence||!/^[a-f0-9]{64}$/.test(evidence.source_sha256||''))throw Error('Trūksta patikimo dokumento šaltinio.');
  const next=clone(current);next[candidate.field]=candidate.value;
  next.field_provenance={...next.field_provenance,[candidate.field]:Object.fromEntries(['document_id','page','start','end','raw_value'].map(key=>[key,evidence[key]]))};
  next.document_fact_allocations=[...(next.document_fact_allocations||[]),{
    version:1,field:candidate.field,value:candidate.value,candidate_id:candidate.candidate_id,
    source_fingerprint:proposals.source_fingerprint,registry_revision:proposals.registry_revision,goods_revision:proposals.goods_revision,
    source_logical_id:candidate.source_logical_id,source_sha256:evidence.source_sha256,
    ...Object.fromEntries(['document_id','page','start','end','raw_value'].map(key=>[key,evidence[key]])),role:candidate.role,
    target_line_id:next.line_id,invoice_logical_id:next.logical_document_id,relationship_reviewed:true,
    reason,classification_verified:false}];
  return lines.map(row=>row.line_id===targetLineId?next:clone(row));
}
