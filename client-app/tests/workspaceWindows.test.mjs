import test from 'node:test';
import assert from 'node:assert/strict';
import { emptyWorkWindows, openWorkWindow, closeWorkWindow, workLocation, workIdentity, workOwner } from '../src/workspaceWindows.js';

test('eight distinct windows remain intact and ninth never evicts existing work', () => {
 let state = emptyWorkWindows();
 for (let id=1;id<=8;id++) state=openWorkWindow(state,workLocation('/drafts/'+id));
 const before=structuredClone(state), denied=openWorkWindow(state,workLocation('/orders/9'));
 assert.deepEqual(denied.windows,before.windows);assert.equal(denied.activeId,before.activeId);assert.match(denied.error,/8/);
});
test('same entity reactivates the existing stable key and does not consume capacity', () => {
 let state=openWorkWindow(emptyWorkWindows(),workLocation('/drafts/22?review=first'));
 const key=state.activeId;state=openWorkWindow(state,workLocation('/records-archive'));
 state=openWorkWindow(state,workLocation('/drafts/22?review=second'));
 assert.equal(state.windows.length,2);assert.equal(state.activeId,key);
});
test('filter changes keep their view instance and are isolated from another view', () => {
 let state=openWorkWindow(emptyWorkWindows(),workLocation('/admin/client-emails?client_id=1'));
 const key=state.activeId;state=openWorkWindow(state,workLocation('/admin/client-emails?client_id=2'),{sourceId:key});
 assert.equal(state.windows.length,1);assert.equal(state.activeId,key);assert.equal(state.windows[0].location.search,'?client_id=2');
 state=openWorkWindow(state,workLocation('/records-archive?type=EX'));const archive=state.activeId;
 state=openWorkWindow(state,workLocation('/records-archive?type=IM'),{sourceId:archive});assert.equal(state.windows.length,2);
 assert.equal(state.windows[0].location.search,'?client_id=2');
});
test('closing removes only selected view and restores most recently active neighbour', () => {
 let state=emptyWorkWindows();for(const path of ['/orders/1','/orders/2','/drafts/3'])state=openWorkWindow(state,workLocation(path));
 const first=state.windows[0].id;state=closeWorkWindow(state,state.activeId);
 assert.equal(state.windows.length,2);assert.equal(state.activeId,state.windows[1].id);
 state=closeWorkWindow(state,first);assert.equal(state.windows.length,1);
});
test('home hides windows without unmounting their state and owner includes client and role', () => {
 const state=openWorkWindow(emptyWorkWindows(),workLocation('/orders/1')),home=openWorkWindow(state,workLocation('/'));
 assert.deepEqual(home.windows,state.windows);assert.equal(home.activeId,null);
 assert.notEqual(workOwner({id:1,client_id:1,role_name:'admin'}),workOwner({id:1,client_id:2,role_name:'admin'}));
 assert.notEqual(workOwner({id:1,client_id:1,role_name:'admin'}),workOwner({id:1,client_id:1,role_name:'manager'}));
});
test('only application paths are accepted and basename removed exactly once', () => {
 for(const path of ['https://elsewhere.test','//elsewhere.test','/\\elsewhere','/drafts/1\n'])assert.throws(()=>workLocation(path));
 assert.equal(workLocation('/client/drafts/22?x=1','/client/').pathname,'/drafts/22');
 assert.equal(workIdentity(workLocation('/records-archive?b=2&a=1')),workIdentity(workLocation('/records-archive?a=1&b=2')));
});

test('known save replaces its own window without consuming a ninth slot',()=>{
 let state=openWorkWindow(emptyWorkWindows(),workLocation('/declarations/new'));const sourceId=state.activeId;
 for(let i=1;i<=7;i++)state=openWorkWindow(state,workLocation('/drafts/'+i));
 const active=state.activeId;
 state=openWorkWindow(state,workLocation('/records/25'),{sourceId,replace:true,activate:false});
 assert.equal(state.windows.length,8);assert.equal(state.activeId,active);assert.equal(state.windows[0].location.pathname,'/records/25');
});

test('background navigation does not activate a hidden window or clear active view',()=>{
 let state=openWorkWindow(emptyWorkWindows(),workLocation('/orders/1'));const sourceId=state.activeId;
 state=openWorkWindow(state,workLocation('/drafts/2'));const active=state.activeId;
 state=openWorkWindow(state,workLocation('/records/3'),{sourceId,activate:false});
 assert.equal(state.activeId,active);assert.equal(state.windows.length,3);
 state=openWorkWindow(state,workLocation('/'),{sourceId,activate:false});assert.equal(state.activeId,active);
});
