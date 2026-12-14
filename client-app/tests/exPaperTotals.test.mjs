import test from 'node:test';
import assert from 'node:assert/strict';
import {declaredPackageTotal} from '../src/exPaperTotals.js';
const pack=n=>({tag:'Packaging',children:[{tag:'numberOfPackages',text:n,children:[]}]});
const goods=(...counts)=>({tag:'GoodsItem',children:counts.map(pack)});
test('all 23 distinct pallet rows are counted, not only the first row',()=>assert.equal(declaredPackageTotal([goods(...Array(23).fill('1'))]).value,'23'));
test('shared zero and several items preserve declared counts',()=>assert.equal(declaredPackageTotal([goods('10','5'),goods('0','2')]).value,'17'));
test('missing and invalid counts never become a partial sum or guessed zero',()=>{
 for(const rows of [[],[goods()],[goods('1','')],[goods('1.5')],[goods('-1')]])assert.equal(declaredPackageTotal(rows).value,null);
});
test('explicit zero and exact large integers are preserved',()=>{
 assert.equal(declaredPackageTotal([goods('0')]).value,'0');
 assert.equal(declaredPackageTotal([goods('999999999999','1')]).value,'1000000000000');
});
test('reading a total leaves the source rows unchanged',()=>{
 const rows=[goods('10','5')],before=structuredClone(rows);declaredPackageTotal(rows);assert.deepEqual(rows,before);
});
