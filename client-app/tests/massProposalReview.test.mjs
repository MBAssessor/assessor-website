import test from 'node:test';
import assert from 'node:assert/strict';
import {massProposalPayload, validMassProposal} from '../src/massProposalReview.js';
const sha = 'a'.repeat(64);
const preflight = {record_id:1,dataset_id:2,dataset_sha256:sha,fingerprint:sha};
const journal = {revision:1,line_evidence_fingerprint:sha};
const placement = {receipt_sha256:sha,observation_id:sha,target_goods_item_number:1,
  reviewed_mass_unit:true,reviewed_correspondence:true,reason:' Sutikrinta su originalu '};
const choice = () => ({receipt_sha256:sha,observation_id:sha,candidate_id:sha,field:'net_weight',
  cell_kind:'literal',raw_value:'1,25',decimal_value:'1.25',notation:'decimal_comma',context:{mass_unit:'kg'},
  source:{document_id:7,original_sha256:sha,artifact_sha256:sha,location:{kind:'xlsx',sheet:'Invoice',row:2}},coordinate:'D2'});
function response(selected=false) {
  const c=choice(), {receipt_sha256,...source}=c;
  return {contract_version:1,scope:'saved_draft_goods_mass_proposal',record_id:1,dataset_id:2,
    dataset_sha256:sha,preflight_fingerprint:sha,catalog_sha256:sha,line_evidence_fingerprint:sha,line_choices_revision:1,
    proposal_fingerprint:sha,state:selected?'proposed':'awaiting_selection',changed:false,eligible_for_mapping:false,
    business_rules_checked:false,ready_for_submission:false,handoff_available:false,
    target_options:[{goods_item_number:1,path:'/Declaration/GoodsShipment[1]/GoodsItem[1]',description:'Synthetic item'}],
    current_choices:[c],placements:selected?[{...placement,reason:placement.reason.trim(),current_value:'',source:structuredClone(source),
      assessment:{status:'proposed',diagnostics:[],proposed_value:'1.25',unit:'kg',target_path:'IE515.Declaration.GoodsShipment.GoodsItem.netMass',eligible_for_mapping:false,
        ready_for_submission:false,handoff_available:false}}]:[]};
}
test('explicit source and target payload carries no invented mass',()=>{
  const p=massProposalPayload(preflight,journal,placement);
  assert.equal(p.placements[0].reason,'Sutikrinta su originalu');assert.equal('decimal_value' in p.placements[0],false);
  assert.deepEqual(massProposalPayload(preflight,journal).placements,[]);
  assert.equal(placement.reason.startsWith(' '),true);
});
test('both true reviews, valid reason and exact source/target are required',()=>{
  for(const changes of [{reviewed_mass_unit:1},{reviewed_mass_unit:false},{reviewed_correspondence:'true'},
    {target_goods_item_number:'1'},{target_goods_item_number:0},{receipt_sha256:'old'},
    {reason:'x'},{reason:'A\nB'},{reason:'\ud800bad'}]) {
    assert.throws(()=>massProposalPayload(preflight,journal,{...placement,...changes}));
  }
  assert.throws(()=>massProposalPayload(preflight,{...journal,revision:1.5},placement));
});
test('valid discovery and selected response allow key order differences',()=>{
  assert.equal(validMassProposal(response(),preflight,journal),true);
  assert.equal(validMassProposal(response(true),preflight,journal,placement),true);
});
test('wrong dataset, source freshness or readiness flags fail closed',()=>{
  for(const change of [v=>v.dataset_id++,v=>v.line_choices_revision++,v=>v.line_evidence_fingerprint='b'.repeat(64),
    v=>v.ready_for_submission=true,v=>v.changed=1,v=>v.scope=[],v=>v.target_options[0].description={},
    v=>v.current_choices[0].raw_value={},v=>v.current_choices[0].source.location.row='2']) {
    const v=response();change(v);assert.equal(validMassProposal(v,preflight,journal),false);
  }
});
test('server cannot substitute selected value, source, target or review',()=>{
  for(const change of [v=>v.placements[0].source.decimal_value='9',v=>v.placements[0].target_goods_item_number=2,
    v=>v.placements[0].source.source.document_id=99,v=>v.placements[0].reviewed_correspondence=false,
    v=>v.placements[0].assessment.proposed_value='99',v=>v.placements[0].assessment.ready_for_submission=true,
    v=>v.placements[0].assessment.unit='lb',v=>v.placements[0].assessment.target_path='IE515.Declaration.GoodsShipment.Consignment.grossMass']) {
    const v=response(true);change(v);assert.equal(validMassProposal(v,preflight,journal,placement),false);
  }
});
test('blocked and already present responses retain their limited meaning',()=>{
  const v=response(true);v.state='blocked';v.placements[0].assessment.status='blocked';
  v.placements[0].assessment.proposed_value=null;v.placements[0].assessment.diagnostics=['mass_existing_value_conflict'];
  assert.equal(validMassProposal(v,preflight,journal,placement),true);
  v.state='proposed';v.placements[0].assessment.status='already_present';v.placements[0].assessment.proposed_value='1.25';
  v.placements[0].current_value='+01.2500';
  assert.equal(validMassProposal(v,preflight,journal,placement),true);
});
test('duplicated options and unrelated placement cannot appear in discovery',()=>{
  const v=response();v.target_options.push({...v.target_options[0]});
  assert.equal(validMassProposal(v,preflight,journal),false);
  const w=response();w.current_choices.push({...w.current_choices[0]});
  assert.equal(validMassProposal(w,preflight,journal),false);
  assert.equal(validMassProposal(response(true),preflight,journal),false);
});
