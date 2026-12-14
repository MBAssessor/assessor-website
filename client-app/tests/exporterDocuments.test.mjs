import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {ex44DocumentDate} from '../src/ex44Documents.js';
import {exporterContractDocument,projectExporterDocuments,exporterDocumentProblemLabel} from '../src/exporterDocuments.js';

const catalog=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
const leaf=(tag,text)=>({tag,text,children:[]}),group=(tag,children=[])=>({tag,text:'',children});
const contract={code:'9L32',number:'MT-SYNTHETIC-1',date:'2026-01-02',note:'išsaugoti'};
const snapshot={id:'synthetic-party',version:1,details:{documents:[contract]}};
const tree=(docs=[],count=2)=>group('Declaration',[{...group('Exporter'),registry_snapshot:structuredClone(snapshot)},group('GoodsShipment',Array.from({length:count},()=>group('GoodsItem',[group('Commodity'),...structuredClone(docs),group('AdditionalReference')])))]);
const document=(number='MT-SYNTHETIC-1',date='2026-01-02',type='9L32',sequence='1')=>group('SupportingDocument',[leaf('sequenceNumber',sequence),leaf('referenceNumber',number),leaf('type',type),...(type==='9L32'?[]:[leaf('dateOfValidity',date)])]);
const itemDocs=t=>t.children[1].children.map(item=>item.children.filter(row=>row.tag==='SupportingDocument'));
const apply=t=>projectExporterDocuments(t,null,catalog,{force:true});

test('canonical contract accepts same-number/date duplicates without deleting notes',()=>{
 const copy=structuredClone(snapshot);copy.details.documents.push({...contract,note:'kita pastaba'});
 assert.deepEqual(exporterContractDocument(copy),{document:{code:'9L32',number:contract.number,date:contract.date},problem:null});assert.equal(copy.details.documents.length,2);
});
test('unknown dates stay unknown; number digits never create a date',()=>{
 const copy=structuredClone(snapshot);delete copy.details.documents[0].date;copy.details.documents[0].number='17/07/26-1';
 assert.equal(exporterContractDocument(copy).problem,'invalid_mt_document');assert.equal(apply({...tree(),children:[{...tree().children[0],registry_snapshot:copy},tree().children[1]]}).changed,false);
});
test('conflicting registry contracts are not chosen arbitrarily',()=>{
 const copy=structuredClone(snapshot);copy.details.documents.push({...contract,number:'other'});assert.equal(exporterContractDocument(copy).problem,'ambiguous_mt_document');
});
test('adds exactly one 9L32 to each GoodsItem preserving source tree and schema order',()=>{
 const input=tree(),before=structuredClone(input),result=apply(input);assert.equal(result.added,2);assert.equal(result.changed,true);assert.deepEqual(input,before);
 for(const rows of itemDocs(result.next)){assert.equal(rows.length,1);assert.deepEqual(rows[0].children.map(c=>c.tag),['sequenceNumber','referenceNumber','type']);}
 assert.deepEqual(result.next.children[1].children[0].children.map(c=>c.tag),['Commodity','SupportingDocument','AdditionalReference']);
});
test('repeated application never duplicates exact existing contracts',()=>{
 const first=apply(tree()).next,next=apply(first);assert.equal(next.changed,false);assert.equal(next.next,first);assert.equal(itemDocs(first)[0].length,1);
});
test('other organization docs are not copied; unrelated declaration docs retain every field',()=>{
 const unrelated={...document('INV-1','2026-01-01','N380','7'),private_meta:{keep:true}};unrelated.children.push(leaf('quantity','13'));
 const input=tree([unrelated]);input.children[0].registry_snapshot.details.documents.push({code:'N380',number:'NOT-COPIED',date:'2026-01-01'});
 const result=apply(input);for(const rows of itemDocs(result.next)){assert.deepEqual(rows[0],unrelated);assert.equal(rows.length,2);assert.equal(rows[1].children[0].text,'8');}
});
test('existing differing contract is retained and blocks all partial projection',()=>{
 const input=tree();input.children[1].children[1].children.push(document('OLD-MT'));const result=apply(input);assert.equal(result.next,input);assert.equal(result.changed,false);assert.deepEqual(result.conflicts,['goods_item_2_mt_document_conflict']);
});
test('opening existing record alone never changes its documents',()=>{
 const input=tree(),result=projectExporterDocuments(input,structuredClone(input),catalog);assert.equal(result.next,input);assert.equal(result.changed,false);
});
test('new exporter choice and new goods item trigger projection',()=>{
 const previous=tree(),next=structuredClone(previous);next.children[0].registry_snapshot.version++;
 assert.equal(projectExporterDocuments(next,previous,catalog).added,2);
 const more=tree([],3);assert.equal(projectExporterDocuments(more,previous,catalog).added,3);
});
test('wrong profile and readonly mode never project',()=>{
 const input=tree();for(const spec of [{...catalog,id:'other'},{...catalog,mode:'view'}])assert.equal(projectExporterDocuments(input,null,spec,{force:true}).changed,false);
});
test('invalid date and oversized contract number never become XML candidates',()=>{
 for(const change of [{date:'2026-02-30'},{number:'A'.repeat(71)}])assert.equal(exporterContractDocument({...snapshot,details:{documents:[{...contract,...change}]}}).problem,'invalid_mt_document');
});
test('sequence overflow blocks before any additions',()=>{
 const input=tree([document('INV','2026-01-01','N380','99999')]);const result=apply(input);assert.equal(result.next,input);assert.equal(result.conflicts.length,2);
});
test('schema document limit is checked for every goods item',()=>{
 const input=tree(Array.from({length:99},(_,i)=>document('INV'+i,'2026-01-01','N380',String(i+1))));const result=apply(input);assert.equal(result.next,input);assert.equal(result.conflicts.length,2);
});
test('exact shared shipment contract stays shared without duplicated item documents',()=>{
 const input=tree();input.children[1].children.push(document());const result=apply(input);assert.equal(result.next,input);assert.equal(result.changed,false);assert.equal(result.conflicts.length,0);assert.equal(itemDocs(input)[0].length,0);
});
test('different shared contract and mixed levels are preserved with explicit conflicts',()=>{
 const input=tree();input.children[1].children.push(document('OLD'));
 assert.deepEqual(apply(input).conflicts,['shipment_mt_document_conflict']);assert.equal(apply(input).next,input);
 input.children[1].children[0].children.push(document());assert.deepEqual(apply(input).conflicts,['mt_document_mixed_levels']);
});
test('operator conflict labels are readable and identify the goods row',()=>{
 assert.match(exporterDocumentProblemLabel('goods_item_2_mt_document_conflict'),/^Prekė 2:/);assert.match(exporterDocumentProblemLabel('mt_document_mixed_levels'),/siuntos/);
});
test('existing declaration duplicate contracts stay intact and require operator resolution',()=>{
 const peritem=tree([document(),document()]);assert.match(apply(peritem).conflicts[0],/mt_document_duplicate$/);assert.equal(apply(peritem).next,peritem);
 const header=tree();header.children[1].children.push(document(),document());assert.deepEqual(apply(header).conflicts,['shipment_mt_document_duplicate']);assert.equal(apply(header).next,header);
});

 test('contract issue date stays local and never becomes XML validity',()=>{
 const result=apply(tree());
 const row=itemDocs(result.next)[0][0];
 assert.equal(row.children.some(n=>n.tag==='dateOfValidity'),false);
 assert.equal(row.paper_data.archive_contract_date.value,contract.date);
 const legacy=tree();legacy.children[1].children[0].children.push({...document(),children:[...document().children,leaf('dateOfValidity',contract.date)]});
 const before=structuredClone(legacy),check=apply(legacy);
 assert.equal(check.changed,false);assert.ok(check.conflicts.length);assert.deepEqual(legacy,before);
 });

test('44 list shows the separately bound MT issue date',()=>{
 const row=itemDocs(apply(tree()).next)[0][0];
 assert.equal(ex44DocumentDate(row).label,'Sutarties');
 assert.equal(ex44DocumentDate(row).value,contract.date);
 row.children.find(n=>n.tag==='referenceNumber').text='OTHER';
 assert.equal(ex44DocumentDate(row),null);
});
