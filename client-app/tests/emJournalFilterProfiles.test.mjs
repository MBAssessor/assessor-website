import test from 'node:test';import assert from 'node:assert/strict';
import {defaultFilters,readFilterProfiles,validateFilters,activeFilters,sameFilters} from '../src/emJournalFilterProfiles.mjs';
import {defaultColumns} from '../src/emJournalColumns.mjs';
const session={id:1,client_id:1},id='11111111-1111-4111-8111-111111111111';
const doc=()=>({format:'em_journal_filters_v1',revision:1,client_id:1,actor_user_id:1,active_profile_id:id,profiles:[{id,name:'Skaityti',filters:{...defaultFilters(),reading:'read'}}]});
test('legacy named profile gains only a hidden carrier in memory and leaves server document intact',()=>{
 const raw=doc();raw.profiles[0].columns=defaultColumns().filter(c=>c.id!=='carrier');
 raw.profiles[0].settings={show_count:true,unique_records:false,max_records:2,record_window:'last',private:true};
 raw.profiles[0].columns.reverse();raw.profiles[0].columns[0].width=333;
 const before=structuredClone(raw),parsed=readFilterProfiles(raw,session);
 assert.deepEqual(raw,before);assert.equal(parsed.revision,1);assert.equal(parsed.active_profile_id,id);
 assert.deepEqual(parsed.profiles[0].columns.slice(0,13),before.profiles[0].columns);
 assert.deepEqual(parsed.profiles[0].columns[13],{id:'carrier',visible:false,width:140,wrap:false});
 assert.deepEqual(parsed.profiles[0].filters,before.profiles[0].filters);
 assert.deepEqual(parsed.profiles[0].settings,before.profiles[0].settings);
});
test('saved selection restores exact filters; default remains separate',()=>{
 const d=readFilterProfiles(doc(),session);assert.equal(activeFilters(d).reading,'read');assert.ok(sameFilters(activeFilters(d),{...defaultFilters(),reading:'read'}));
 assert.equal(activeFilters({...d,active_profile_id:null}).reading,'all');d.profiles[0].filters.q='changed';assert.equal(doc().profiles[0].filters.q,'');
});
test('foreign actor, malformed dates, unknown filters and invalid collection rejected',()=>{
 for(const patch of [{client_id:2},{actor_user_id:2},{revision:true},{active_profile_id:'unknown'},{profiles:[]},{format:'archive'},{revision:0}])assert.throws(()=>readFilterProfiles({...doc(),...patch},session));
 for(const patch of [{date_from:'2026-02-30'},{date_from:'2026-10-24',date_to:'2026-10-23'},{reading:'bad'},{q:'a\nb'},{actor_user_id:2}])assert.throws(()=>validateFilters({...defaultFilters(),...patch}));
 const d=doc();d.profiles.push({...d.profiles[0]});assert.throws(()=>readFilterProfiles(d,session));
});
