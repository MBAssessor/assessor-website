import {test} from 'node:test';
import assert from 'node:assert/strict';
import {documentCodelist} from '../src/documentCodelists.js';
test('verified document bindings cover only IM shipment and goods fields',()=>{
 for(const p of ['IE415.Declaration.GoodsShipment.','IE415.Declaration.GoodsShipment.GoodsItem.']){
  for(const [field,list] of Object.entries({'PreviousDocument.type':'591COM','AdditionalInformation.code':'14CMP','SupportingDocument.type':'12CMP','AdditionalReference.type':'13CMP'}))assert.equal(documentCodelist('im-ie415-3.10',p+field),list);
 }
 assert.equal(documentCodelist('ex-ie515-3.10','IE415.Declaration.GoodsShipment.SupportingDocument.type'),null);
 assert.equal(documentCodelist('im-ie415-3.10','IE415.Declaration.GoodsShipment.Consignment.SupportingDocument.type'),null);
});
