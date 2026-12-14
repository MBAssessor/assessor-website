import test from 'node:test';import assert from 'node:assert/strict';
import {shipmentContinuation} from '../src/shipmentContinuation.js';
test('existing and inaccessible links never enable a new declaration copy',()=>{
 for(const available of [true,false])assert.equal(shipmentContinuation({items:[{record_id:1,available}]}).kind,'existing');
});
test('only a successfully read empty list permits the existing explicit new form flow',()=>assert.equal(shipmentContinuation({items:[]}).kind,'new'));
test('missing, duplicate or invalid links fail closed',()=>{
 for(const input of [null,{}, {items:[{record_id:1}]},{items:[{record_id:'1',available:true}]},{items:[{record_id:1,available:true},{record_id:1,available:true}]}])assert.throws(()=>shipmentContinuation(input));
});
