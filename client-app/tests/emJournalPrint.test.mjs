import test from 'node:test';import assert from 'node:assert/strict';
import {defaultPrintSettings,validatePrintSettings,buildJournalPrint} from '../src/emJournalPrint.mjs';
import {readFilterProfiles,defaultFilters,defaultSettings} from '../src/emJournalFilterProfiles.mjs';
const table={headers:['LRN','Vežėjas'],rows:[['TEST-1','<script>alert(1)</script>']]};
test('print layout applies bounded paper, orientation, margins, fonts, lines, alignment and safe title',()=>{
 const p={...defaultPrintSettings(),paper:'A3',orientation:'portrait',header_bold:true,body_italic:true,body_underline:true,body_align:'right',header_size:12,body_size:10,margin_top:15,show_title:true,title:'<img src=x onerror=alert(1)>'};
 const html=buildJournalPrint(table,p,new Date('2026-10-24T09:00:00Z'));
 assert.match(html,/print_styles\?layout=/);
 const layout=JSON.parse(decodeURIComponent(html.match(/print_styles\?layout=([^"&]+)/)[1]));
 assert.equal(layout.paper,'A3');assert.equal(layout.header_size,12);assert.equal(layout.title,'');assert.ok(html.includes('&lt;script&gt;'));assert.ok(html.includes('&lt;img'));
 assert.ok(!html.includes('<script'));assert.ok(!html.includes('<img'));assert.match(html,/default-src 'none'/);
 const clean=buildJournalPrint(table,{...p,lines:false,show_title:false,show_datetime:false});assert.ok(!clean.includes('<h1>'));assert.ok(!clean.includes('<aside>'));assert.ok(!clean.includes('<style>'));
});
test('invalid values and unknown print functions are rejected, and empty loaded page cannot print',()=>{
 for(const patch of [{paper:'A0'},{margin_left:-1},{margin_top:51},{body_size:25},{header_size:'8'},{lines:1},{title:'a\nb'},{body_align:'expression(x)'},{page_numbers:1},{repeat_headers:'true'},{page_numbers:true,margin_bottom:9}])assert.throws(()=>validatePrintSettings({...defaultPrintSettings(),...patch}));
 assert.throws(()=>buildJournalPrint({headers:['X'],rows:[]},defaultPrintSettings()));
});
test('legacy twenty-key layout reads without adding keys and running heading moves into repeated thead',()=>{
 const old=defaultPrintSettings();delete old.page_numbers;delete old.repeat_headers;
 assert.deepEqual(validatePrintSettings(old),old);assert.equal(Object.keys(validatePrintSettings(old)).length,20);
 const html=buildJournalPrint(table,{...old,page_numbers:true,repeat_headers:true,show_title:true,title:'Pakartotina <antraštė>'});
 assert.match(html,/<thead><tr class="em-print-running-header"><th colspan="2"><h1>Pakartotina &lt;antraštė&gt;/);
 assert.equal((html.match(/<h1>/g)||[]).length,1);
 const layout=JSON.parse(decodeURIComponent(html.match(/print_styles\?layout=([^"&]+)/)[1]));assert.equal(layout.page_numbers,true);assert.equal(layout.repeat_headers,true);assert.equal(layout.title,'');
 const once=buildJournalPrint(table,{...old,show_title:true,title:'Vieną kartą'});assert.match(once,/<body><h1>Vieną kartą/);assert.ok(!once.includes('em-print-running-header'));
});
test('legacy profile remains unchanged, optional print settings survive reload and are actor scoped',()=>{
 const session={id:1,client_id:1},id='11111111-1111-4111-8111-111111111111';
 const raw={format:'em_journal_filters_v1',revision:1,client_id:1,actor_user_id:1,active_profile_id:id,profiles:[{id,name:'Mano',filters:defaultFilters(),settings:{...defaultSettings(),max_records:2,record_window:'last'},columns:null}]};
 const before=structuredClone(raw);assert.deepEqual(readFilterProfiles(raw,session).profiles[0].settings,before.profiles[0].settings);assert.deepEqual(raw,before);
 raw.profiles[0].settings.print_settings={...defaultPrintSettings(),paper:'A3',title:'Mano'};
 const copy=readFilterProfiles(JSON.parse(JSON.stringify(raw)),session);assert.deepEqual(copy.profiles[0].settings,raw.profiles[0].settings);assert.throws(()=>readFilterProfiles(raw,{id:2,client_id:1}));
});
