import test from 'node:test';
import assert from 'node:assert/strict';
import { initializeRegisterDocuments, newRegisterDocument, updateRegisterDocument, splitRegisterDocument, mergeRegisterDocuments, registerReviewErrors, registerSaveRequest } from '../src/documentRegisterEditor.js';
import { documentDateRoleLabel, documentRegisterIssueLabel, documentRegisterPreview } from '../src/documentRegisterPreview.js';
let n=0;const uuid=()=>`00000000-0000-4000-8000-${String(++n).padStart(12,'0')}`;
const citation={page:2,start:20,end:30,raw_value:'09.10.2026'};
function source(fields){return {files:[{state:'available',document_id:7,analysis:{documents:[{page_start:1,page_end:2,document_kind:'origin_certificate',purpose:'unknown',field_candidates:fields}]}}]};}
const proposal=(normalized_value=null)=>({field_name:'document_date',date_role:'loading',normalized_value,raw_value:'09.10.2026',...citation});
const row=()=>({...newRegisterDocument(7,uuid,1,2),document_kind:'origin_certificate'});

test('legacy rows and save requests do not acquire additive date keys merely by rendering or saving',()=>{
 const old=row(),before=structuredClone(old),saved=registerSaveRequest({rows:[old],revision:0,fingerprint:'a'.repeat(64),reviewed:true,reason:'Original reviewed',requestId:uuid()});
 assert.deepEqual(saved.documents[0],before);assert(!Object.hasOwn(old,'document_date'));assert(!Object.hasOwn(old,'document_date_role'));assert(!Object.hasOwn(old.field_provenance,'document_date'));
 assert.deepEqual(registerReviewErrors([old]),[]);
});
test('ambiguous loading proposal remains TODO and never populates issuance or fabricates provenance',()=>{
 const result=initializeRegisterDocuments(source([proposal()]),uuid)[0];
 assert.equal(result.document_date,undefined);assert.equal(result.document_date_role,'loading');assert.equal(result.issue_date,null);assert.equal(result.field_provenance.document_date,undefined);assert.equal(result.confirmed,false);
 assert.deepEqual(registerReviewErrors([result]),[]);
 assert.match(registerReviewErrors([{...result,confirmed:true}]).join(' '),/data dar TODO/);
});
test('known normalized loading date and letterhead issuer retain exact citations, require explicit reason and are not confirmed',()=>{
 const result=initializeRegisterDocuments(source([proposal('2026-10-09'),{field_name:'issuer',normalized_value:'JOINT STOCK COMPANY EXAMPLE',raw_value:'JOINT STOCK COMPANY EXAMPLE',page:1,start:0,end:26}]),uuid)[0];
 assert.equal(result.document_date,'2026-10-09');assert.equal(result.issue_date,null);assert.equal(result.document_date_role,'loading');assert.deepEqual(result.field_provenance.document_date,citation);assert.equal(result.issuer,'JOINT STOCK COMPANY EXAMPLE');assert.equal(result.confirmed,false);
 assert.match(registerReviewErrors([result]).join(' '),/kodėl pagal originalą naudojama pakrovimo data/);
 assert.deepEqual(registerReviewErrors([updateRegisterDocument(result,'manual_reason','Originale nurodyta pakrovimo data')]),[]);
});
test('manual date changes revoke confirmation/citation, roles are explicit and issue-date contradictions fail closed',()=>{
 let original={...row(),document_date:'2026-10-09',document_date_role:'loading',confirmed:true,field_provenance:{...row().field_provenance,document_date:citation},manual_reason:'Originalo pakrovimo data'};
 const changed=updateRegisterDocument(original,'document_date','2026-10-10');assert.equal(changed.confirmed,false);assert.equal(changed.field_provenance.document_date,null);assert.equal(original.field_provenance.document_date.raw_value,'09.10.2026');assert.equal(changed.issue_date,null);
 const role=updateRegisterDocument(original,'document_date_role','issue');assert.equal(role.field_provenance.document_date,null);assert.equal(role.confirmed,false);assert.equal(role.issue_date,null);
 assert.match(registerReviewErrors([{...role,issue_date:'2026-10-27'}]).join(' '),/prieštarauja/);
 assert.deepEqual(registerReviewErrors([{...original,issue_date:'2026-10-27'}]),[]);
 for(const value of ['unknown',null,'expiry'])assert(registerReviewErrors([{...original,document_date_role:value}]).length);
 assert.match(registerReviewErrors([{...original,document_date:'2026-02-30'}]).join(' '),/netinkama dokumento data/);
});
test('kind or boundary edits keep manual date for comparison but revoke the role and source claim',()=>{
 const original={...row(),document_date:'2026-10-09',document_date_role:'loading',confirmed:true,field_provenance:{...row().field_provenance,document_date:citation},manual_reason:'Originalo pakrovimo data'};
 for(const [field,value] of [['document_kind','statement'],['page_start',2],['page_end',1]]){
  const changed=updateRegisterDocument(original,field,value);assert.equal(changed.document_date,original.document_date);assert.equal(changed.document_date_role,'unknown');assert.equal(changed.confirmed,false);assert.equal(changed.field_provenance.document_date,null);assert(registerReviewErrors([changed]).length);
 }
});
test('split moves a cited date with its role; a manual uncited date requires role re-review',()=>{
 const original={...row(),document_date:'2026-10-09',document_date_role:'loading',confirmed:true,field_provenance:{...row().field_provenance,document_date:citation},manual_reason:'Originalo pakrovimo data'};
 const [left,right]=splitRegisterDocument(original,1,uuid);assert.equal(left.document_date,null);assert.equal(left.document_date_role,undefined);assert.equal(right.document_date,original.document_date);assert.equal(right.document_date_role,'loading');assert.deepEqual(right.field_provenance.document_date,citation);assert.equal(right.confirmed,false);assert.equal(right.issue_date,null);
 const [manual]=splitRegisterDocument({...original,field_provenance:row().field_provenance},1,uuid);assert.equal(manual.document_date,original.document_date);assert.equal(manual.document_date_role,'unknown');
});
test('merge keeps unique bound date and clears conflicting date-role meanings rather than choosing one',()=>{
 const first={...row(),page_end:1,document_date:'2026-10-09',document_date_role:'loading',manual_reason:'Originalo pakrovimo data'},second={...row(),page_start:2,page_end:2};
 const preserved=mergeRegisterDocuments(first,second);assert.equal(preserved.document_date,first.document_date);assert.equal(preserved.document_date_role,'loading');assert.equal(preserved.confirmed,false);
 for(const changed of [{...second,document_date:first.document_date,document_date_role:'issue'},{...second,document_date:'2026-10-10',document_date_role:'loading'},{...second,document_kind:'statement'}]){
  const merged=mergeRegisterDocuments(first,changed);assert.equal(merged.document_date,null);assert.equal(merged.document_date_role,'unknown');assert.equal(merged.confirmed,false);
 }
});
test('saving a source-bound loading date keeps role separate from an actual issuance date and B/N',()=>{
 let input=updateRegisterDocument(row(),'number_absence_confirmed',true);input=updateRegisterDocument(input,'document_date','2026-10-09');input=updateRegisterDocument(input,'document_date_role','loading');
 const saved=registerSaveRequest({rows:[input],revision:0,fingerprint:'a'.repeat(64),reviewed:true,reason:'Original reviewed',requestId:uuid()}).documents[0];
 assert.equal(saved.document_number,'B/N');assert.equal(saved.number_absence_confirmed,true);assert.equal(saved.document_date,'2026-10-09');assert.equal(saved.document_date_role,'loading');assert.equal(saved.issue_date,null);
 assert.equal(documentDateRoleLabel('loading'),'Pakrovimo');assert.match(documentRegisterIssueLabel('letterhead_issuer_requires_review'),/firminės antraštės/);
});
test('preview rejects unrecognized date roles and malformed role evidence without changing other valid proposals',()=>{
 const base={contract_version:1,scope:'document_register_preview',draft_id:19,requires_review:true,can_apply:false,source_fingerprint:'a'.repeat(64),files:[{...source([]).files[0],filename:'synthetic.pdf',issues:[],sha256:'b'.repeat(64),analysis:{unassigned_pages:[],documents:[{candidate_id:'c',status:'proposed',uncertainties:[],kind_evidence:[],...source([]).files[0].analysis.documents[0],field_candidates:[{...proposal(),method:'test',uncertainties:[]}]}]}}]};
 assert(documentRegisterPreview(base,19));
 for(const extra of [{date_role:'expiry'},{date_role_evidence:{page:3,start:0,end:10,raw_value:'Label'}},{date_role_evidence:{page:1,start:10,end:0,raw_value:'Label'}}]){const value=structuredClone(base);Object.assign(value.files[0].analysis.documents[0].field_candidates[0],extra);assert.equal(documentRegisterPreview(value,19),null);}
});
