import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {documentColumns,documentCellEditable,documentSummary,documentWindowTags} from '../src/documentSummary.js';
const leaf=(tag,text='')=>({tag,text,children:[]});
const field=(tag,extra={})=>({tag,label:tag,max:1,children:[],...extra});
const schema={tag:'SupportingDocument',children:[field('type'),field('referenceNumber'),field('dateOfValidity')]};
const row=(ref)=>({tag:schema.tag,children:[leaf('type','N380'),leaf('referenceNumber',ref)]});
test('real EX and IM profile document columns retain one safe leaf control',()=>{
 for(const profile of ['ex-ie515-3.10','im-ie415-3.10']){
  const tree=JSON.parse(readFileSync(new URL(`../../backend/app/customs/forms/${profile}.json`,import.meta.url),'utf8')).tree;
  let found=0;
  function visit(s){if(documentWindowTags.includes(s.tag)){for(const c of documentColumns(s)){assert.equal(documentCellEditable(s,{tag:s.tag,children:[]},c.tag),true,profile+' '+s.path+' '+c.tag);found++;}}for(const child of s.children||[])visit(child);}
  visit(tree);assert(found>0);
 }
});
test('absent optional date can use the same editor but read-only cannot',()=>{
 assert(documentCellEditable(schema,row('A'),'dateOfValidity'));
 assert.equal(documentCellEditable(schema,row('A'),'referenceNumber',{readOnly:true}),false);
});
test('system, repeated and complex schema fields stay in the existing editor',()=>{
 for(const change of [{system:true},{max:2},{children:[field('child')]}])assert.equal(documentCellEditable({...schema,children:[field('referenceNumber',change)]},row('A'),'referenceNumber'),false);
 assert.equal(documentCellEditable({...schema,children:[field('referenceNumber'),field('referenceNumber')]},row('A'),'referenceNumber'),false);
});
test('duplicate or malformed actual leaf never silently edits its first copy',()=>{
 for(const children of [[leaf('referenceNumber','A'),leaf('referenceNumber','B')],[{tag:'referenceNumber',text:4,children:[]}],[{tag:'referenceNumber',text:'A',children:[leaf('child')]}]])assert.equal(documentCellEditable(schema,{tag:schema.tag,children},'referenceNumber'),false);
 assert.equal(documentCellEditable(schema,{tag:'Other',children:[]},'referenceNumber'),false);
});
test('active filtered row stays visible using its original ordinal until blur',()=>{
 const rows=[{n:row('FIRST')},{n:row('SECOND')}],cols=documentColumns(schema);
 assert.deepEqual(documentSummary(rows,cols,'SECOND').map(x=>x.index),[1]);
 rows[1]={n:row('CHANGED')};
 assert.deepEqual(documentSummary(rows,cols,'SECOND',1).map(x=>x.index),[1]);
 assert.deepEqual(documentSummary(rows,cols,'SECOND').map(x=>x.index),[]);
});
test('summary and edit eligibility do not mutate source fields or row order',()=>{
 const rows=[{n:row('A')},{n:row('B')}],before=JSON.stringify(rows),cols=documentColumns(schema);
 documentSummary(rows,cols,'missing',1);documentCellEditable(schema,rows[1].n,'referenceNumber');
 assert.equal(JSON.stringify(rows),before);assert.deepEqual(documentSummary(rows,cols).map(x=>x.index),[0,1]);
});
