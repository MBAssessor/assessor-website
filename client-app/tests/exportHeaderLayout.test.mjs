import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {exportHeaderLayout,replaceExportParent,isExportGeneralTarget} from '../src/exportHeaderLayout.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
const make=s=>({tag:s.tag,text:'',children:s.children.flatMap(c=>c.system?[]:Array.from({length:c.children.length?c.min:1},()=>make(c)))});
test('EX blocks reference exact parents, preserve source and have unique paths',()=>{
 const tree=make(spec.tree),before=JSON.stringify(tree),blocks=exportHeaderLayout(spec,tree);
 assert.equal(blocks.length,19);
 const paths=blocks.flatMap(b=>b.tags.map(t=>b.path+'/'+t));assert.equal(paths.length,new Set(paths).size);
 assert(paths.includes('Declaration/GoodsShipment[1]/Consignment[1]/Carrier'));
 assert.equal(JSON.stringify(tree),before);
});
test('editing nested carrier preserves other participants and goods through serialization',()=>{
 const tree=make(spec.tree),before=JSON.stringify(tree),block=exportHeaderLayout(spec,tree).find(b=>b.area==='carrier');
 const carrier={tag:'Carrier',text:'',children:[{tag:'identificationNumber',text:'TEST-CARRIER',children:[]}]};
 const changed={...block.node,children:[...block.node.children,carrier]};
 const next=JSON.parse(JSON.stringify(replaceExportParent(tree,block,changed)));
 assert.equal(JSON.stringify(tree),before);
 const resumed=exportHeaderLayout(spec,next).find(b=>b.area==='carrier');
 assert.deepEqual(resumed.node.children.filter(n=>n.tag!=='Carrier'),block.node.children);
 assert.deepEqual(next.children[block.indices[0]].children.filter(n=>n.tag!=='Consignment'),tree.children[block.indices[0]].children.filter(n=>n.tag!=='Consignment'));
 assert.equal(resumed.node.children.find(n=>n.tag==='Carrier').children[0].text,'TEST-CARRIER');
});
test('missing or repeated parent stays in standard editor; other profiles untouched',()=>{
 const tree=make(spec.tree);assert.deepEqual(exportHeaderLayout({...spec,id:'im-ie415-3.10'},tree),[]);
 assert.deepEqual(exportHeaderLayout({...spec,mode:'message'},tree),[]);
 const shipment=tree.children.find(n=>n.tag==='GoodsShipment');shipment.children=[];
 assert(!exportHeaderLayout(spec,tree).some(b=>b.area==='carrier'));
});

test('transport edits retain original paths, repeated vehicles and unrelated goods',()=>{
 let tree=make(spec.tree);
 const before=JSON.stringify(tree);
 for(const [area,tag] of [['departure','DepartureTransportMeans'],['border','ActiveBorderTransportMeans'],['equipment','TransportEquipment']]){
  const block=exportHeaderLayout(spec,tree).find(b=>b.area===area);
  const values=[1,2].map(i=>({tag,text:'',children:[{tag:'identificationNumber',text:area+'-'+i,children:[]}]}));
  tree=replaceExportParent(tree,block,{...block.node,children:[...block.node.children.filter(n=>n.tag!==tag),...values]});
 }
 const restored=JSON.parse(JSON.stringify(tree));
 for(const [area,tag] of [['departure','DepartureTransportMeans'],['border','ActiveBorderTransportMeans'],['equipment','TransportEquipment']]){
  const b=exportHeaderLayout(spec,restored).find(b=>b.area===area);
  assert.equal(b.path,'Declaration/GoodsShipment[1]/Consignment[1]');
  assert.deepEqual(b.node.children.filter(n=>n.tag===tag).map(n=>n.children[0].text),[area+'-1',area+'-2']);
 }
 const shipment=t=>t.children.find(n=>n.tag==='GoodsShipment');
 assert.deepEqual(shipment(restored).children.filter(n=>n.tag!=='Consignment'),shipment(JSON.parse(before)).children.filter(n=>n.tag!=='Consignment'));
});

test('MDAS fields keep all three parent levels and unrelated data through save/reopen serialization',()=>{
 let tree=make(spec.tree);
 tree.children.unshift({tag:'lrn',text:'LOCAL-EX-EXISTING',children:[]});
 const shipment=tree.children.find(n=>n.tag==='GoodsShipment');
 const goods=shipment.children.find(n=>n.tag==='GoodsItem');
 goods.children.find(n=>n.tag==='referenceNumberUCR').text='ITEM-UCR';
 goods.children.push({tag:'SupportingDocument',text:'',children:[{tag:'referenceNumber',text:'GOODS-DOC',children:[]}]});
 const before=JSON.stringify(tree);
 for(const [area,tag,text] of [
  ['mdas-general','security','2'],
  ['mdas-general','specificCircumstanceIndicator','A20'],
  ['mdas-general','dateAndTimeOfPresentationOfGoods','2026-09-25T13:00:00'],
  ['mdas-shipment','dateOfAcceptance','2026-09-24'],
  ['carrier','referenceNumberUCR','SHIPMENT-UCR'],
 ]){
  const block=exportHeaderLayout(spec,tree).find(b=>b.area===area);
  const changed={...block.node,children:block.node.children.map(n=>n.tag===tag?{...n,text}:n)};
  tree=replaceExportParent(tree,block,changed);
 }
 const officeBlock=exportHeaderLayout(spec,tree).find(b=>b.area==='mdas-general');
 tree=replaceExportParent(tree,officeBlock,{...officeBlock.node,children:[...officeBlock.node.children,
  {tag:'SupervisingCustomsOffice',text:'',children:[{tag:'referenceNumber',text:'TEST-OFFICE',children:[]}]}]});
 const restored=JSON.parse(JSON.stringify(tree));
 const restoredBlocks=exportHeaderLayout(spec,restored);
 const root=restoredBlocks.find(b=>b.area==='mdas-general').node;
 const value=(node,tag)=>node.children.find(n=>n.tag===tag);
 assert.equal(value(root,'security').text,'2');
 assert.equal(value(root,'specificCircumstanceIndicator').text,'A20');
 assert.equal(value(root,'dateAndTimeOfPresentationOfGoods').text,'2026-09-25T13:00:00');
 assert.equal(value(value(root,'SupervisingCustomsOffice'),'referenceNumber').text,'TEST-OFFICE');
 assert.equal(value(restoredBlocks.find(b=>b.area==='mdas-shipment').node,'dateOfAcceptance').text,'2026-09-24');
 assert.equal(value(restoredBlocks.find(b=>b.area==='carrier').node,'referenceNumberUCR').text,'SHIPMENT-UCR');
 assert.deepEqual(value(value(restored,'GoodsShipment'),'GoodsItem'),goods);
 assert.equal(value(restored,'lrn').text,'LOCAL-EX-EXISTING');
 assert.deepEqual(restored.children.filter(n=>!['security','specificCircumstanceIndicator','dateAndTimeOfPresentationOfGoods','SupervisingCustomsOffice','GoodsShipment'].includes(n.tag)),
  JSON.parse(before).children.filter(n=>!['security','specificCircumstanceIndicator','dateAndTimeOfPresentationOfGoods','SupervisingCustomsOffice','GoodsShipment'].includes(n.tag)));
});

test('MDAS navigation matches only projected fields and exact structural levels',()=>{
 const blocks=exportHeaderLayout(spec,make(spec.tree));
 for(const path of [
  'Declaration/security[1]',
  'Declaration/SupervisingCustomsOffice',
  'Declaration/SupervisingCustomsOffice[1]/referenceNumber[1]',
  'Declaration/GoodsShipment[1]/dateOfAcceptance[1]',
  'Declaration/GoodsShipment[1]/Consignment[1]/Carrier[1]/identificationNumber[1]',
  'Declaration/GoodsShipment[1]/Consignment[1]/referenceNumberUCR[1]',
 ])assert(isExportGeneralTarget(blocks,path),path);
 for(const path of [
  undefined,
  'Declaration/securityOther[1]',
  'Declaration/GoodsShipment[1]/GoodsItem[1]/referenceNumberUCR[1]',
  'Declaration/GoodsShipment[2]/dateOfAcceptance[1]',
  'Declaration/CustomsOfficeOfExport[1]/referenceNumber[1]',
 ])assert(!isExportGeneralTarget(blocks,path),path);
 const tree=make(spec.tree);
 const shipment=tree.children.find(n=>n.tag==='GoodsShipment');
 shipment.children.push(structuredClone(shipment.children.find(n=>n.tag==='Consignment')));
 const fallback=exportHeaderLayout(spec,tree);
 assert(!fallback.some(b=>b.area==='carrier'));
 assert(!isExportGeneralTarget(fallback,'Declaration/GoodsShipment[1]/Consignment[1]/Carrier'));
 assert(fallback.some(b=>b.area==='mdas-general'));
});
