import {test} from 'node:test';
import assert from 'node:assert/strict';
import {xmlParties} from '../src/xmlParties.js';
const leaf=(tag,text)=>({tag,text,children:[]});
test('XML party projection separates carrier from transport and retains source tree',()=>{
 const tree={tag:'Declaration',children:[{tag:'GoodsShipment',children:[{tag:'Consignment',children:[
 {tag:'Carrier',children:[leaf('identificationNumber','LTTEST9639')]},
 {tag:'Consignee',children:[leaf('name','Example recipient'),{tag:'Address',children:[leaf('country','TJ'),leaf('city','Vakhsh')]}]},
 {tag:'DepartureTransportMeans',children:[leaf('identificationNumber','VEHICLE')]}
 ]}]}]};
 const original=JSON.stringify(tree),rows=xmlParties(tree);
 assert.equal(rows.length,2);assert.equal(rows[0].label,'Vežėjas');assert.equal(rows[0].party.name,'');assert.equal(rows[0].party.eori,'LTTEST9639');
 assert.equal(rows[1].party.city,'Vakhsh');assert(!JSON.stringify(rows).includes('VEHICLE'));assert.equal(JSON.stringify(tree),original);
});
test('repeated parties retain distinct source paths',()=>{
 const rows=xmlParties({tag:'Declaration',children:[{tag:'Carrier',children:[leaf('name','One')]},{tag:'Carrier',children:[leaf('name','Two')]}]});
 assert.deepEqual(rows.map(x=>x.path),['Declaration/Carrier[1]','Declaration/Carrier[2]']);
});
