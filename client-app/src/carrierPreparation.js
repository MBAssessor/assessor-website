export function carrierQuestionRequest(report){
  if(!report||report.version!=='carrier_preparation_v1'||!report.question_draft||!['not_found','needs_details','ambiguous','eori_missing_or_invalid'].includes(report.state))return null;
  if(!/^[a-f0-9]{64}$/.test(report.report_fingerprint)||!Number.isSafeInteger(report.binding?.shipment_revision)||report.binding.shipment_revision<1)throw new Error('Vežėjo patikros duomenys pasenę. Atnaujinkite peržiūrą.');
  return {expected_report_fingerprint:report.report_fingerprint,expected_shipment_revision:report.binding.shipment_revision};
}
export function carrierQuestionReceipt(value,report){
  return value?.sent===false&&value.report?.report_fingerprint===report.report_fingerprint&&Array.isArray(value.question?.items)&&value.question.items.some(i=>i.question===report.question_draft.text&&i.source_current===true&&i.fields?.includes('carrier_eori'));
}
