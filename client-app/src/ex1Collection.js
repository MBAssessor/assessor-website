const states=new Set(['system_managed','not_applicable','conflict','missing','invalid','review_required','present','empty']);
const requirements=new Set(['system_managed','not_applicable','conflict','prohibited','optional_local','required','pending','optional']);
const actions=new Set(['derive_selected_record_sequence','await_authoritative_customs_event','preserve_and_resolve_conflict','resolve_official_condition','operator_review_unmapped_source','collect_calculation_inputs','review_operator_or_registry_source','search_sources_then_prepare_question','preserve_existing','none']);
export function validateCollectionReport(value){
 if(!value||value.contract_version!==1||value.profile_id!=='ex-ie515-3.10'||!/^[a-f0-9]{64}$/.test(value.catalog_sha256||'')
  ||value.ready_for_submission!==false||value.automatic_save!==false||value.all_official_rules_implemented!==false||typeof value.source_verified!=='boolean'
  ||!Array.isArray(value.rows)||value.rows.length>2000||!Array.isArray(value.tasks)||value.tasks.length>500
  ||!Number.isSafeInteger(value.row_count)||value.row_count<value.rows.length||!Number.isSafeInteger(value.task_count)||value.task_count<value.tasks.length
  ||typeof value.truncated!=='boolean')throw Error('Neatitinkantis EX1 surinkimo taisyklių atsakymas.');
 for(const r of value.rows)if(!r||typeof r.path!=='string'||!r.path.startsWith('Declaration')||typeof r.label!=='string'
  ||!['field','group'].includes(r.kind)||!states.has(r.state)||!requirements.has(r.requirement)||!actions.has(r.action)
  ||!Array.isArray(r.rule_ids)||!Array.isArray(r.source_kinds)||!Array.isArray(r.official_conditions)||!Array.isArray(r.issues))throw Error('Neatitinkanti EX1 lauko surinkimo taisyklė.');
 if(value.tasks.some(t=>t.sent!==false||t.source_search_complete!==false||!actions.has(t.action)))throw Error('Surinkimo užduotis negali reikšti išsiųstos ar jau įvykdytos užklausos.');
 if(value.transfer_groups!==undefined){
  const fields={invoice:new Set(['currency','total_amount']),delivery_terms:new Set(['incoterm','incoterm_place']),gross_mass:new Set(['gross_weight'])};
  if(!Array.isArray(value.transfer_groups)||value.transfer_groups.length>3||new Set(value.transfer_groups.map(r=>r?.group)).size!==value.transfer_groups.length
   ||value.transfer_groups.some(r=>!r||!Object.hasOwn(fields,r.group)||!['proposed','blocked'].includes(r.status)
    ||!Array.isArray(r.fields)||!r.fields.length||new Set(r.fields).size!==r.fields.length||r.fields.some(f=>!fields[r.group].has(f))
    ||(r.status==='blocked'&&typeof r.reason!=='string')))throw Error('Neatitinkantis EX1 duomenų perkėlimo grupių atsakymas.');
 }
 return value;
}
