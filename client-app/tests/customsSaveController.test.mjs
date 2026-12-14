import {test} from 'node:test';
import assert from 'node:assert/strict';
import {customsSaveRequest,createCustomsSaveController} from '../src/customsSaveController.js';

test('same-record save retains invoice, goods identity, costs and selected sender',()=>{
 const tree={tag:'Declaration',children:[]};
 const metadata={goods_identity_v1:[{goods_id:'retained',path:'Declaration/GoodsShipment[1]/GoodsItem[1]'}],mif_item_invoice_v1:[{goods_id:'retained',invoice_amount_text:'6831.00'}],mif_non_insurance_costs_v1:{mode:'manual',lines:[]}};
 const result=customsSaveRequest({profileId:'ex-ie515-3.10',recordId:1,baseDatasetId:17,tree,reason:'Test save',xmlSenderRole:'representative',editorMetadata:metadata});
 assert.equal(result.path,'/api/record-templates/1/form');
 assert.equal(result.body.declaration,tree);
 for(const [key,value] of Object.entries(metadata))assert.deepEqual(result.body[key],value);
 assert.equal(result.body.xml_sender_role,'representative');
 assert.equal(result.body.base_dataset_id,17);
 assert.equal(result.body.request_id,undefined);
});

test('in-flight save cannot target a different editor after a context switch',async()=>{
 let release,submitted=0,succeeded=0;
 let snapshot={context:{},ready:true,spec:{},tree:{},readOnly:false,authReady:true,profileId:'ex-ie515-3.10',recordId:1,baseDatasetId:17,reason:'Test save'};
 const controller=createCustomsSaveController({current:()=>snapshot,blocker:()=>null,blur:()=>{},settle:()=>new Promise(r=>release=r),submit:async()=>{submitted++;return {};},changed:()=>{},failed:()=>{},succeeded:()=>{succeeded++;}});
 controller.setMounted(true);
 const pending=controller.request();
 snapshot={...snapshot,context:{},recordId:2};
 release();await pending;
 assert.equal(submitted,0);
 assert.equal(succeeded,0);
 controller.setMounted(false);
});
