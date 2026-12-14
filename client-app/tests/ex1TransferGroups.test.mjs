import test from 'node:test';
import assert from 'node:assert/strict';
import {validateCollectionReport} from '../src/ex1Collection.js';
const base=()=>({contract_version:1,profile_id:'ex-ie515-3.10',catalog_sha256:'a'.repeat(64),
 ready_for_submission:false,automatic_save:false,all_official_rules_implemented:false,source_verified:true,
 rows:[],tasks:[],row_count:0,task_count:0,truncated:false});
test('independent groups show proposed and blocked decisions without an automatic save',()=>{
 const report={...base(),transfer_groups:[{group:'invoice',fields:['currency','total_amount'],status:'proposed'},
  {group:'delivery_terms',fields:['incoterm','incoterm_place'],status:'blocked',reason:'existing_value_conflict'}]};
 assert.equal(validateCollectionReport(report),report);assert.equal(report.automatic_save,false);
});
test('old reports remain supported',()=>assert.equal(validateCollectionReport(base()).source_verified,true));
test('foreign fields, duplicate groups and approval claims cannot be rendered as validated transfers',()=>{
 for(const groups of [[{group:'invoice',fields:['security'],status:'proposed'}],
  [{group:'invoice',fields:['currency'],status:'approved'}],
  [{group:'invoice',fields:['currency'],status:'proposed'},{group:'invoice',fields:['total_amount'],status:'proposed'}],
  [{group:'delivery_terms',fields:['incoterm','incoterm'],status:'proposed'}],
  [{group:'gross_mass',fields:['gross_weight'],status:'blocked'}]]){
  assert.throws(()=>validateCollectionReport({...base(),transfer_groups:groups}));
 }
});
