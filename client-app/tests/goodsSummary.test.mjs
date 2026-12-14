import {test} from 'node:test';
import assert from 'node:assert/strict';
import {goodsSummary} from '../src/goodsSummary.js';
const leaf=(tag,text)=>({tag,text,children:[]});
const group=(tag,...children)=>({tag,children});
test('IM/EX/LS summary preserves leading zeros, missing values and source data',()=>{
 const n=group('GoodsItem',leaf('goodsItemNumber','2'),leaf('descriptionOfGoods','Prekė'),leaf('grossMass','0'),group('CommodityCode',leaf('harmonisedSystemSubheadingCode','010121'),leaf('combinedNomenclatureCode','00'),leaf('taricCode','00')),group('Packaging',leaf('netMass','wrong')));
 const before=JSON.stringify(n);
 assert.deepEqual(goodsSummary(n),{number:'2',description:'Prekė',hs:'010121',cn:'00',taric:'00',gross:'0',net:''});
 assert.equal(JSON.stringify(n),before);
});
test('TR reads commodity and goods measure without mixing levels',()=>{
 const n=group('ConsignmentItem',leaf('goodsItemNumber','1'),leaf('declarationGoodsItemNumber','7'),leaf('grossMass','wrong'),group('Commodity',leaf('descriptionOfGoods','Tranzitas'),group('CommodityCode',leaf('harmonisedSystemSubheadingCode','010121')),group('GoodsMeasure',leaf('grossMass','12.500'),leaf('netMass','10.1'))));
 assert.deepEqual(goodsSummary(n),{number:'7',description:'Tranzitas',hs:'010121',cn:'',taric:'',gross:'12.500',net:'10.1'});
 assert.equal(goodsSummary({children:[]}).description,'');
});
