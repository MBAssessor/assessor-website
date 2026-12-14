import assert from 'node:assert/strict';
import test from 'node:test';
import {fieldHelpHotkeyAllowed} from './fieldHelpHotkey.js';
const ex={id:'ex-ie515-3.10',mode:'new_declaration'};
const name={path:'IE515.Declaration.GoodsShipment.Consignment.Consignee.name'};
test('F2 scope is the identified common consignee name, not any name or item party',()=>{
 assert.equal(fieldHelpHotkeyAllowed(ex,name),true);
 for(const path of ['IE515.Declaration.Declarant.name','IE515.Declaration.GoodsShipment.GoodsItem.Consignee.name','IE515.Declaration.GoodsShipment.Consignment.Consignee.identificationNumber'])assert.equal(fieldHelpHotkeyAllowed(ex,{path}),false);
});
test('other profiles and modes cannot inherit the EX hotkey',()=>{
 assert.equal(fieldHelpHotkeyAllowed({...ex,id:'im-ie415-3.10'},name),false);
 assert.equal(fieldHelpHotkeyAllowed({...ex,mode:'existing_declaration'},name),false);
 assert.equal(fieldHelpHotkeyAllowed(null,name),false);
 assert.equal(fieldHelpHotkeyAllowed(ex,null),false);
});
