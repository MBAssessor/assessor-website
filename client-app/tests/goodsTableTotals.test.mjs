import test from 'node:test';
import assert from 'node:assert/strict';
import { goodsTableTotals } from '../src/goodsTableTotals.js';
const row = (overrides = {}) => ({quantity:'1',unit:'kg',line_amount:'0.1',currency:'EUR',net_weight:'1',gross_weight:'2',mass_unit:'kg',...overrides});
test('exact decimal totals, not quantity times unit price',()=>{
  assert.deepEqual(goodsTableTotals([row({unit_price:'999'}),row({line_amount:'0.2',quantity:'2'})]),{count:2,quantity:'3 kg',amount:'0.3 EUR',net:'2 kg',gross:'4 kg'});
});
test('different currencies and units stay separate; input remains unchanged',()=>{
  const lines=[row(),row({currency:'USD',unit:'vnt.'})],before=JSON.stringify(lines);
  const total=goodsTableTotals(lines);assert.equal(total.amount,'0.1 EUR; 0.1 USD');assert.equal(total.quantity,'1 kg; 1 vnt.');assert.equal(JSON.stringify(lines),before);
});
test('missing values, unknown units and invalid input never become zero',()=>{
  const total=goodsTableTotals([row(),row({quantity:null,line_amount:'1,2',net_weight:null,mass_unit:null})]);
  assert.equal(total.quantity,'TODO · žinoma: 1 kg');assert.equal(total.amount,'TODO · žinoma: 0.1 EUR');assert.equal(total.net,'TODO · žinoma: 1 kg');assert.equal(total.gross,'TODO · žinoma: 2 kg');
  assert.equal(goodsTableTotals([row({currency:'',unit:'',mass_unit:'g'})]).amount,'TODO');
});
test('empty table has no fictitious zero; explicit zero is retained',()=>{
  assert.deepEqual(goodsTableTotals([]),{count:0,quantity:'—',amount:'—',net:'—',gross:'—'});
  assert.equal(goodsTableTotals([row({line_amount:'0'})]).amount,'0 EUR');
});
test('large values preserve exact digits and six decimal places',()=>{
  assert.equal(goodsTableTotals([row({line_amount:'9999999999999999.999999'}),row({line_amount:'0.000001'})]).amount,'10000000000000000 EUR');
});
