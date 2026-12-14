import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const css=readFileSync(new URL('../src/WorkspaceTheme.css',import.meta.url),'utf8');
function luminance(hex){const rgb=hex.replace('#','').match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4);return rgb[0]*0.2126+rgb[1]*0.7152+rgb[2]*0.0722;}
function contrast(a,b){const values=[luminance(a),luminance(b)].sort((x,y)=>y-x);return (values[0]+0.05)/(values[1]+0.05);}
test('shared palette keeps normal, muted and disabled text readable',()=>{
 for(const [ink,bg,label] of [['#202a30','#e9ecee','page'],['#52616b','#e9ecee','muted'],['#17232d','#ffffff','input'],['#192b36','#f4f4f4','button'],['#192b36','#c5e0ee','selected'],['#475569','#e2e8f0','disabled'],['#52616b','#ffffff','placeholder'],['#991b1b','#fee2e2','error'],['#166534','#dcfce7','success']])assert.ok(contrast(ink,bg)>=4.5,label+' contrast '+contrast(ink,bg));
 assert.match(css,/--wa-page:#e9ecee/);assert.match(css,/--wa-ink:#202a30/);
});
test('theme defines focus, disabled text and placeholder independently of OS dark mode',()=>{
 assert.match(css,/color-scheme:light/);assert.match(css,/:focus-visible/);assert.match(css,/::placeholder/);assert.match(css,/:disabled/);
 assert.doesNotMatch(css,/prefers-color-scheme:\s*dark/);
});
