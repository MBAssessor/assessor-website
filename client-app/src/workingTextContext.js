// Exact UI context/target binding; server ownership/CAS remain authoritative.
const positive=n=>Number.isSafeInteger(n)&&n>0;
const uuid=s=>typeof s==='string'&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(s);
export function workingTextIdentity(value){
 const identity=Object.freeze({workingId:value.workingId,orderId:value.orderId,parentId:value.parentId,
  actorId:value.actorId??null,actorClientId:value.actorClientId??null,actorRole:value.actorRole||'',
  actorReady:value.actorReady===true,recordId:value.recordId??null});
 return Object.freeze({identity,key:JSON.stringify(identity)});
}
export function createWorkingTextContextGuard(initial){
 let context=initial,epoch=1,mounted=true;
 return {
  setContext(next){if(next.key!==context.key){context=next;epoch++}},
  mount(){mounted=true;epoch++},unmount(){mounted=false;epoch++},
  capture(){return Object.freeze({key:context.key,epoch,identity:context.identity})},
  isCurrent(token){return mounted&&token?.key===context.key&&token.epoch===epoch},
 };
}
export function workingTextPending(token,action,request){
 const c=token.identity;
 if(!c.actorReady||![c.workingId,c.orderId,c.parentId,c.actorId,c.actorClientId,c.recordId].every(positive)||!['admin','manager'].includes(c.actorRole)||!['working_text_refresh','working_text_review'].includes(action)||!uuid(request?.request_id))throw Error('Darbo teksto veiksmo kontekstas neatitinka.');
 if(action==='working_text_refresh'&&request.record_id!==c.recordId)throw Error('Deklaracijos ryšys neatitinka.');
 return Object.freeze({binding:token,requestId:request.request_id,action,
  url:'/api/admin/order_drafts/'+c.workingId+'/working_text/'+(action==='working_text_refresh'?'refresh':'review'),
  body:JSON.stringify(request)});
}
export function canSendWorkingText(guard,pending){return Boolean(pending&&guard.isCurrent(pending.binding));}
export function recoverWorkingTextPending(token,item){
 if(item?.retry_permitted!==true||item.actor_user_id!==token.identity.actorId)return null;
 return workingTextPending(token,'working_text_refresh',item.request);
}
