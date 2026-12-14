import {test} from 'node:test';
import assert from 'node:assert/strict';
import {copyGoodsItem} from '../src/copyGoodsItem.js';
const leaf=(tag,text)=>({tag,text,children:[]});
const schema={children:[{tag:'goodsItemNumber'},{tag:'descriptionOfGoods'},{tag:'SupportingDocument'}]};
test('all entered values are copied independently with a fresh item number',()=>{
 const source={tag:'GoodsItem',text:'',children:[leaf('goodsItemNumber','3'),leaf('descriptionOfGoods','Prekė'),leaf('netMass','0'),{tag:'SupportingDocument',text:'',children:[leaf('referenceNumber','DOC-1')]}]};
 const before=JSON.stringify(source);const copy=copyGoodsItem(source,[source,{children:[leaf('goodsItemNumber','7')]}],schema);
 assert.equal(copy.children[0].text,'8');assert.deepEqual(copy.children.slice(1),source.children.slice(1));
 copy.children[3].children[0].text='DOC-2';assert.equal(JSON.stringify(source),before);
});
test('missing number is inserted in schema order and repeated copies have distinct numbers',()=>{
 const source={tag:'GoodsItem',text:'',children:[leaf('descriptionOfGoods','A')]};
 const first=copyGoodsItem(source,[source],schema);const second=copyGoodsItem(first,[source,first],schema);
 assert.equal(first.children[0].text,'2');assert.equal(second.children[0].text,'3');assert.equal(source.children.length,1);
});
