import {test} from 'node:test';
import assert from 'node:assert/strict';
import {documentColumns,documentSummary} from '../src/documentSummary.js';
test('columns use only existing leaf fields of the selected group',()=>{
 const columns=documentColumns({children:[{tag:'code',label:'Kodas',children:[]},{tag:'text',label:'Tekstas',children:[]},{tag:'amount',children:[{}]}]});
 assert.deepEqual(columns.map(c=>c.tag),['code','text']);assert.equal(columns[0].label,'Kodas');
});
test('search retains original row positions and zero values without changing documents',()=>{
 const rows=[{n:{children:[{tag:'referenceNumber',text:'ABC'}]}},{n:{children:[{tag:'referenceNumber',text:'Žalias'},{tag:'amount',text:0}]}}];
 const before=JSON.stringify(rows),columns=[{tag:'referenceNumber'},{tag:'amount'}];
 assert.deepEqual(documentSummary(rows,columns,' žAL '),[{index:1,values:['Žalias','0']}]);
 assert.equal(documentSummary(rows,columns)[0].values[1],'');assert.equal(JSON.stringify(rows),before);
 assert.deepEqual(documentSummary(rows,columns,'missing'),[]);
});
