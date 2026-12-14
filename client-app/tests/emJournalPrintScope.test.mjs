import test from 'node:test';import assert from 'node:assert/strict';
import {printScopeSummary,guardDailyPrintTotal} from '../src/emJournalPrintScope.mjs';
import {defaultFilters,validateFilters} from '../src/emJournalFilterProfiles.mjs';
test('applied period and personal filters describe the exact daily scope without altering the profile',()=>{
 const f={...defaultFilters(),date_from:'2026-10-20',date_to:'2026-10-22',q:'DAILY',status:'draft',reading:'unread'},before=JSON.stringify(f),s=printScopeSummary({filters:f,total:300});assert.match(s.period,/2026-10-20.*2026-10-22/);assert.equal(s.search,'DAILY');assert.equal(s.reading,'Neskaityti');assert.equal(s.status,'Juodraštis');assert.equal(s.warning,false);assert.equal(JSON.stringify(f),before);
});
test('500 is ordinary, 501 requires review and unknown totals are not invented',()=>{
 const filters={...defaultFilters(),date_from:'2026-10-20'};assert.equal(printScopeSummary({filters,total:500}).warning,false);assert.equal(printScopeSummary({filters,total:501}).warning,true);assert.equal(printScopeSummary({filters,total:null}).total,null);
});
test('an unbounded period is always highlighted even when the result is small',()=>assert.equal(printScopeSummary({filters:defaultFilters(),total:4}).warning,true));
test('a fresh source count cannot silently bypass review or return partial content',()=>{
 assert.throws(()=>guardDailyPrintTotal(501,false),e=>e.printTotal===501);assert.doesNotThrow(()=>guardDailyPrintTotal(501,true));assert.doesNotThrow(()=>guardDailyPrintTotal(500,false));
});
test('reversed or invalid dates cannot be applied for daily print',()=>{
 assert.throws(()=>validateFilters({...defaultFilters(),date_from:'2026-10-22',date_to:'2026-10-20'}));assert.throws(()=>printScopeSummary({filters:{...defaultFilters(),date_from:'2026-02-30'},total:4}));
});
