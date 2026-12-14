import test from 'node:test';import assert from 'node:assert/strict';
import {columnCatalog,defaultColumns,copyColumns,moveColumn,validateColumns,visibleColumns,cellStyle} from '../src/emJournalColumns.mjs';
test('only existing fields and independent default/copy arrays',()=>{
  const a=defaultColumns(),b=defaultColumns(),c=copyColumns(a);
  assert.equal(a.length,14);assert.equal(columnCatalog.length,14);
  b[0].width=640;c[1].visible=false;
  assert.equal(a[0].width,150);assert.equal(a[1].visible,true);
  assert.equal(visibleColumns(c).length,13);
});
test('configuration rejects unknown/duplicate/missing fields and invalid widths/flags',()=>{
  for(const change of [x=>x.pop(),x=>x[0].id='invented',x=>x[0].id=x[1].id,
    x=>x[0].group='invented',x=>x.forEach(c=>c.visible=false),x=>x[0].wrap='false',
    x=>x[0].visible=0,...[null,29,641,30.5,NaN,Infinity,'120'].map(v=>x=>x[0].width=v)]){
    const value=defaultColumns();change(value);assert.throws(()=>validateColumns(value));
  }
  for(const width of [30,640]){const x=defaultColumns();x[0].width=width;assert.equal(validateColumns(x),x);}
});
test('moving a stable field preserves values, hidden state and original array',()=>{
  const original=defaultColumns();original[1].visible=false;original[1].wrap=true;original[1].width=345;
  const moved=moveColumn(original,'lrn',-1);
  assert.equal(original[0].id,'open');assert.equal(moved[0].id,'lrn');
  assert.deepEqual(moved[0],original[1]);assert.notEqual(moved[0],original[1]);
  assert.deepEqual(moveColumn(moved,'lrn',1),original);
  assert.deepEqual(moveColumn(original,'open',-1),original);
  assert.throws(()=>moveColumn(original,'not-a-column',1));assert.throws(()=>moveColumn(original,'lrn',2));
});
test('wrap and no-wrap have distinct concrete CSS behavior',()=>{
  assert.equal(cellStyle({wrap:true}).whiteSpace,'normal');
  assert.equal(cellStyle({wrap:true}).overflowWrap,'anywhere');
  assert.equal(cellStyle({wrap:false}).whiteSpace,'nowrap');
});
test('legacy thirteen-column layout stays intact and adds carrier hidden without mutating input',()=>{
  const old=defaultColumns().filter(c=>c.id!=='carrier');old.reverse();old[0].width=333;old[1].visible=false;
  const before=structuredClone(old),upgraded=copyColumns(old);
  assert.deepEqual(upgraded.slice(0,13),before);assert.deepEqual(old,before);
  assert.deepEqual(upgraded[13],{id:'carrier',visible:false,width:140,wrap:false});
  assert.deepEqual(copyColumns(upgraded),upgraded);
  assert.throws(()=>copyColumns(defaultColumns().filter(c=>c.id!=='mrn')));
});
