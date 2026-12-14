import test from 'node:test';import assert from 'node:assert/strict';
import {calculateTemplateTotals as calc} from '../src/templateTotals.js';
const leaf=(tag,text)=>({tag,text,children:[]}),group=(tag,children)=>({tag,text:'',children});
const item=(gross,invoice='1')=>group('GoodsItem',[leaf('grossMass',gross),leaf('netMass','0.1'),leaf('statisticalValue','88'),leaf('itemAmountInvoiced',invoice)]);
const tree=()=>group('Declaration',[leaf('invoiceCurrency','EUR'),leaf('totalAmountInvoiced','2'),group('GoodsShipment',[group('Consignment',[leaf('grossMass','0.3')]),item('0.1'),item('0.2')])]);
test('exact decimals and independent statistical/invoice values',()=>{
 const t=calc(tree());assert.equal(t.shipments[0].gross.value,'0.3');assert.equal(t.shipments[0].gross.state,'match');
 assert.equal(t.invoice.value,'2');assert.equal(t.shipments[0].statistical.value,'176');
});
test('planned field edits and copies affect sum without mutating source',()=>{
 const source=tree(),before=JSON.stringify(source);const t=calc(source,{'2.1.0':'1.1'},[{action:'copy',path:[2,1]}]);
 assert.equal(t.count,3);assert.equal(t.shipments[0].gross.value,'2.4');assert.equal(t.shipments[0].gross.state,'different');
 assert.deepEqual(t.shipments[0].gross.targetPath,[2,0,0]);assert.equal(JSON.stringify(source),before);
});
test('planned deletion excludes row from sums',()=>{const t=calc(tree(),{},[{action:'remove',path:[2,2]}]);assert.equal(t.count,1);assert.equal(t.shipments[0].gross.value,'0.1');});
test('invalid negative nan exponent and comma are not treated as zero',()=>{
 for(const value of ['','-2','NaN','Infinity','1e2','1,2','1 000','0.1234567890123']){
  const t=calc(tree(),{'2.1.0':value});assert.equal(t.shipments[0].gross.value,null,value);assert.equal(t.shipments[0].gross.state,'incomplete');
 }
});
test('missing and ambiguous item fields do not produce a misleading total',()=>{
 const a=tree();a.children[2].children[1].children=a.children[2].children[1].children.filter(x=>x.tag!=='grossMass');
 assert.equal(calc(a).shipments[0].gross.value,null);
 const b=tree();b.children[2].children[1].children.push(group('GoodsMeasure',[leaf('grossMass','5')]));
 assert.equal(calc(b).shipments[0].gross.value,null);
});
test('does not substitute statistical value for missing invoice',()=>{
 const a=tree();for(const i of a.children[2].children.filter(x=>x.tag==='GoodsItem'))i.children=i.children.filter(x=>x.tag!=='itemAmountInvoiced');
 assert.equal(calc(a).invoice.value,null);assert.equal(calc(a).shipments[0].statistical.value,'176');
});
test('currency overrides or missing currency block invoice aggregation',()=>{
 const a=tree();a.children[2].children[1].children.push(leaf('invoiceCurrency','USD'));assert.equal(calc(a).invoice.value,null);
 const b=tree();b.children[0].text='';assert.equal(calc(b).invoice.value,null);
});
test('multiple shipments remain separate; invoice combines known single currency',()=>{
 const a=tree();a.children.push(group('GoodsShipment',[group('Consignment',[leaf('grossMass','5')]),item('5')]));
 const t=calc(a);assert.equal(t.shipments[0].gross.value,'0.3');assert.equal(t.shipments[1].gross.value,'5');assert.equal(t.invoice.value,'3');
});
test('large decimals remain exact',()=>{
 const t=calc(tree(),{'2.1.0':'9007199254740993.123456789012','2.2.0':'0.000000000001'});
 assert.equal(t.shipments[0].gross.value,'9007199254740993.123456789013');
});
test('ambiguous aggregate targets are never proposed for replacement',()=>{
 const a=tree();a.children[2].children.push(leaf('grossMass','1'));const t=calc(a);
 assert.equal(t.shipments[0].gross.state,'ambiguous');assert.equal(t.shipments[0].gross.targetPath,null);
});
test('empty declaration is incomplete rather than zero',()=>{const t=calc(group('Declaration',[]));assert.equal(t.count,0);assert.equal(t.invoice.complete,false);assert.equal(t.invoice.value,null);});
