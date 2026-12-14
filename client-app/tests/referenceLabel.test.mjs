import {test} from 'node:test';
import assert from 'node:assert/strict';
import {referenceLabel} from '../src/referenceLabel.js';
test('official label markup becomes readable text without changing the source',()=>{
 const value='Leidimas<br /> <div id="extension" style="display: none;">&nbsp;</div>';
 assert.equal(referenceLabel(value),'Leidimas');assert(value.includes('<br'));
 assert.equal(referenceLabel('A &amp; B &#x17D; &#382; &euro;'),'A & B Ž ž €');
});
test('plain customs notation and invalid entities are preserved',()=>{
 assert.equal(referenceLabel('Masė < 5 kg; A > B; kodas 9L05'),'Masė < 5 kg; A > B; kodas 9L05');
 assert.equal(referenceLabel('&#99999999;'),'&#99999999;');assert.equal(referenceLabel(null),'');
});
test('script and style bodies are not presented as descriptions',()=>{
 assert.equal(referenceLabel('<script>alert(1)</script><style>x{}</style><b>Aprašymas</b>'),'Aprašymas');
});
