// An explicit unsaved operator proposal; existing goods Save remains the writer.
const clone = value => structuredClone(value);
const canonical = value => JSON.stringify(value && typeof value === 'object' && !Array.isArray(value)
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, JSON.parse(canonical(value[key]))])) : value);
const decimal = value => typeof value === 'string' && /^[0-9]{1,16}(\.[0-9]{1,6})?$/.test(value);
const exactSum = values => {
  if (!values.length || values.some(value => !decimal(value))) throw Error('Neaiškūs svorių komponentai.');
  const scale = Math.max(...values.map(value => (value.split('.')[1] || '').length));
  const sum = values.reduce((total, value) => {const [whole, fraction=''] = value.split('.');return total + BigInt(whole + fraction.padEnd(scale,'0'));},0n);
  const digits = sum.toString().padStart(scale+1,'0');
  return scale ? (digits.slice(0,-scale)+'.'+digits.slice(-scale)).replace(/\.?0+$/,'') : digits;
};
export const packingBinding = value => JSON.stringify([value?.source_fingerprint,value?.registry_revision,value?.goods_revision,value?.link_revision]);
export const packingUnitBinding = p => JSON.stringify([packingBinding(p),p?.analysis?.review_fingerprint,p?.analysis?.source_sha256,p?.targetLineId,p?.typeCode,p?.link_receipt_sha256,p?.unitReason]);
export const packingConversionBinding = p => JSON.stringify([packingUnitBinding(p),p?.packingNumber,p?.previousPackages]);
export function packingAssignment({state, lines, proposal}) {
  const {analysis, targetLineId, reason, typeCode, reviewed, reviewedBinding} = proposal || {};
  if (!state?.can_edit || proposal.source_fingerprint !== state.source_fingerprint
      || proposal.registry_revision !== state.registry_revision || proposal.goods_revision !== state.revision
      || reviewed !== true || reviewedBinding !== packingBinding(proposal)+':'+analysis?.review_fingerprint) throw Error('Pasikeitė šaltiniai arba nepatvirtinta originalų peržiūra.');
  if (typeof reason !== 'string' || reason.trim() !== reason || reason.length < 3 || reason.length > 700
      || /[\p{Cc}\p{Cf}\p{Cs}]/u.test(reason)
      || typeof typeCode !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._/-]{0,34}$/.test(typeCode)) throw Error('Nurodykite patikrintą pakuotės tipo kodą ir sprendimo paaiškinimą.');
  if (analysis?.scope !== 'packing_review' || analysis.contract_version !== 1 || analysis.can_apply !== false || analysis.can_send !== false
      || !/^[a-f0-9]{64}$/.test(analysis.source_sha256 || '') || !/^[a-f0-9]{64}$/.test(analysis.review_fingerprint || '')
      || !Array.isArray(analysis.rows) || !analysis.rows.length || analysis.rows.length > 200 || !Array.isArray(analysis.issues)
      || analysis.issues.some(issue => !['packing_summary_low_confidence','packing_mass_unit_requires_review',...(proposal.unitReviewed===true?['packing_summary_missing_or_ambiguous']:[])].includes(issue.code))) throw Error('Pakavimo duomenys nepilni arba prieštaringi. Jų priskirti negalima.');
  const explicitUnit = proposal.unitReviewed === true && proposal.unitReviewBinding === packingUnitBinding(proposal)
    && typeof proposal.unitReason==='string' && proposal.unitReason.trim()===proposal.unitReason
    && proposal.unitReason.length>=3 && proposal.unitReason.length<=700 && !/[\p{Cc}\p{Cf}\p{Cs}]/u.test(proposal.unitReason)
    && Number.isSafeInteger(proposal.link_revision) && proposal.link_revision>0 && /^[a-f0-9]{64}$/.test(proposal.link_receipt_sha256||'');
  if(proposal.unitReviewed===true&&!explicitUnit)throw Error('Masės vieneto patvirtinimas nebeaktualus. Patikrinkite originalą iš naujo.');
  const original = state.lines?.find(line => line.line_id === targetLineId), target = lines.find(line => line.line_id === targetLineId);
  if (!target || !original || canonical(target) !== canonical(original)) throw Error('Pasirinktos prekės įvestis dar neišsaugota. Ji palikta nepakeista.');
  if (!state.confirmed_invoices?.some(invoice => invoice.logical_id === target.logical_document_id)) throw Error('Prekė nepriskirta patvirtintai INV.');
  const ids = new Set();
  const packages = analysis.rows.map(row => {
    if (typeof row.package_id !== 'string' || !/^[0-9]{1,16}$/.test(row.package_id) || ids.has(row.package_id)
        || !Array.isArray(row.issues) || row.issues.length || !decimal(row.net_weight) || !decimal(row.gross_weight)) throw Error('Neaiški arba pasikartojanti paletė.');
    ids.add(row.package_id);
    for (const field of ['net','gross']) {
      const components = row[field+'_components'];
      if (!Array.isArray(components) || exactSum(components.map(component => component.value)) !== row[field+'_weight']) throw Error('Paletės komponentų suma nesutampa.');
    }
    return {package_id:`pallet:${analysis.source_sha256.slice(0,16)}:${row.package_id}`, type_code:typeCode, count:1, marks:row.package_id, parent_package_id:null};
  });
  if ((analysis.totals?.package_count || (explicitUnit?analysis.printed_total_observation?.package_count:null))?.value !== packages.length) throw Error('Palečių skaičius nesutampa su spausdinta suvestine.');
  const next = clone(target), beforeReason = next.manual_reason;
  for (const field of ['net_weight','gross_weight']) {
    const total = analysis.totals[field], printed=total?.printed || (explicitUnit?analysis.printed_total_observation?.fields?.[field]:null), unit = total?.printed?.unit_evidence?.raw_value;
    const secondaryUnit = printed?.unit_corroboration;
    const checkedUnit = secondaryUnit?.kind==='unit' && Array.isArray(secondaryUnit.reads) && secondaryUnit.reads.length===2
      && secondaryUnit.reads.every((read,index)=>read.psm===[7,8][index] && ['kg','кг'].includes(String(read.text).toLowerCase())
        && Number.isFinite(read.minimum_confidence) && read.minimum_confidence>=70 && read.minimum_confidence<=100
        && Number.isFinite(read.mean_confidence) && read.mean_confidence>=70 && read.mean_confidence<=100);
    const sum = exactSum(analysis.rows.map(row => row[field]));
    if (total?.calculated !== sum || printed?.value !== sum
        || (!explicitUnit && (total?.matches !== true || !(['kg','кг'].includes(String(unit || '').toLowerCase().trim())||checkedUnit)))) throw Error('Nėra aiškių sutampančių svorių ir kg šaltinio.');
    if (next[field] != null && next[field] !== '' && next[field] !== sum) throw Error('Esamas prekės svoris skiriasi. Automatiškai jo neperrašome.');
    if (next[field] == null || next[field] === '') {
      next[field] = sum;next.field_provenance ||= {};
      const evidence = printed.evidence;
      next.field_provenance[field] = Object.fromEntries(['document_id','page','start','end','raw_value'].map(key => [key,evidence[key]]));
    }
  }
  if (next.mass_unit != null && next.mass_unit !== 'kg') throw Error('Esamas masės vienetas nesutampa.');
  next.mass_unit='kg';
  if(explicitUnit){
    const printed=analysis.printed_total_observation;
    if(!printed||!Number.isSafeInteger(printed.page))throw Error('Nėra aiškaus spausdintos suvestinės puslapio.');
    next.packing_allocation={version:1,packing_logical_id:analysis.logical_document_id,
      source_sha256:analysis.source_sha256,source_fingerprint:proposal.source_fingerprint,
      packing_review_fingerprint:analysis.review_fingerprint,registry_revision:proposal.registry_revision,
      goods_revision:proposal.goods_revision,link_revision:proposal.link_revision,link_receipt_sha256:proposal.link_receipt_sha256,
      unit:'kg',original_page:printed.page,unit_reviewed:true,reason:proposal.unitReason};
  } else delete next.packing_allocation;
  if (next.packages != null && canonical(next.packages) !== canonical(packages)) {
    const previous=next.packages, aggregate=previous.length===1?previous[0]:null;
    const numbers=[...ids].map(Number).sort((a,b)=>a-b);
    const contiguous=numbers.every((n,i)=>Number.isSafeInteger(n)&&String(n)===[...ids].find(id=>Number(id)===n)&&n===numbers[0]+i);
    const marks=`EURO pallets; pakavimo lapas${proposal.packingNumber}, paletės${numbers[0]}–${numbers.at(-1)}`;
    const shared=lines.some(line=>line.line_id!==targetLineId&&line.packages?.some(item=>item.package_id===aggregate?.package_id));
    if(!explicitUnit||!next.packing_allocation||proposal.conversionReviewed!==true
        ||proposal.conversionReviewBinding!==packingConversionBinding(proposal)
        ||canonical(proposal.previousPackages)!==canonical(previous)||!aggregate||!contiguous||shared
        ||aggregate.count!==packages.length||aggregate.type_code!==typeCode||aggregate.parent_package_id!==null
        ||aggregate.marks!==marks||!proposal.packingNumber
        ||!['net_weight','gross_weight'].every(key=>original[key]===next[key])) {
      throw Error('Esamos pakuotės skiriasi. Jų detalizavimui reikia atskiros suderinamo agregato peržiūros. Duomenys nepakeisti.');
    }
    next.packing_allocation.aggregate_conversion={version:1,reviewed:true,
      previous_goods_revision:state.revision,previous_packages:clone(previous)};
  }
  const selectedIds = new Set(packages.map(item => item.package_id));
  if (lines.some(line => line.line_id !== targetLineId && line.packages?.some(item => selectedIds.has(item.package_id)))) throw Error('Šios paletės jau priskirtos kitai prekei. Dalijimą reikia aptarti atskirai.');
  next.packages=packages;
  next.manual_reason=[beforeReason,`Pakavimo lapo ${analysis.page_start}–${analysis.page_end} psl. palečių priskyrimas: ${reason}`].filter(Boolean).join('; ');
  if (next.manual_reason.length > 1000) throw Error('Bendras paaiškinimas viršytų ribą. Ankstesnis tekstas nepakeistas.');
  return lines.map(line => line.line_id === targetLineId ? next : clone(line));
}
