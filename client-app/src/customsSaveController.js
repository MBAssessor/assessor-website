// One save pipeline for the blank, shell and keyboard. The adapter supplies
// the current React snapshot; no declaration data lives in this controller.
export function customsSaveRequest(s){
 if(s.preparationSource&&(s.startMode||s.messageMode||(s.recordId&&!s.preparationUpdate)||s.importSource||s.profileId!=='ex-ie515-3.10'))throw new Error('Parengimo kilmė galima naujam EX IE515 juodraščiui arba patikrintai tos pačios deklaracijos versijai.');
 const xmlFields=s.profileId==='ex-ie515-3.10'&&!s.messageMode?{xml_sender_role:s.xmlSenderRole||null}:{};
 const editorFields=s.editorMetadata||{};
 const common={profile_id:s.profileId,declaration:s.tree,...xmlFields,...editorFields};
 if(s.startMode)return {path:`/api/record-templates/${s.recordId}/form/start`,body:{...common,request_id:s.requestId}};
 if(s.messageMode)return {path:`/api/record-templates/${s.recordId}/messages`,body:{...common,request_id:s.requestId,base_dataset_id:s.baseDatasetId,reason:s.reason}};
 if(s.preparationUpdate&&(!s.recordId||!s.preparationSource))throw new Error('Atnaujinimui būtina ta pati deklaracija ir aktuali parengimo kilmė.');
 if(s.preparationUpdate){
  const u=s.preparationUpdate,keys=['expected_preparation_revision','expected_working_data_sha256','expected_order_target_sha256'];
  if(Object.keys(u).length!==keys.length||keys.some(k=>!Object.hasOwn(u,k))||!Number.isSafeInteger(u.expected_preparation_revision)||u.expected_preparation_revision<0||keys.slice(1).some(k=>typeof u[k]!=='string'||!/^[0-9a-f]{64}$/.test(u[k])))throw new Error('Deklaracijos atnaujinimo susiejimas neatitinka.');
 }
 if(s.recordId)return {path:`/api/record-templates/${s.recordId}/form`,body:{base_dataset_id:s.baseDatasetId,declaration:s.tree,reason:s.reason,...xmlFields,...editorFields,...(s.preparationUpdate?{request_id:s.requestId,preparation_source:s.preparationSource,...s.preparationUpdate}:{})}};
 if(s.importSource&&s.profileId!=='ex-ie515-3.10')throw new Error('XML importo kilmė galima tik naujam IE515 juodraščiui.');
 return {path:'/api/record-templates/forms/new',body:{...common,request_id:s.requestId,...(s.importSource?{import_source:s.importSource}:{}),...(s.preparationSource?{preparation_source:s.preparationSource}:{})}};
}

export function customsSaveAvailability(s){
 if(!s?.ready||!s.spec||!s.tree)return 'loading';
 if(s.readOnly||!s.authReady)return 'readonly';
 if(s.busy)return 'busy';
 if(s.recordId&&!s.startMode&&String(s.reason||'').trim().length<3)return 'blocked';
 return 'ready';
}

export function createCustomsSaveController({current,blocker,blur,settle,submit,changed,failed,succeeded}){
 let mounted=false,generation=0,active=null,completed=null;
 const same=op=>mounted&&generation===op.generation&&current()?.context===op.context;
 function state(){
  const s=current();
  if(!mounted)return 'loading';
  if(active)return 'busy';
  if(completed?.context===s?.context)return 'saved';
  return customsSaveAvailability(s);
 }
 function rejectGuard(s){
  const issue=blocker(s);
  if(!issue)return false;
  issue.element?.focus();issue.element?.reportValidity?.();
  failed(new Error(issue.reason));
  return true;
 }
 async function request(){
  if(state()!=='ready')return {status:'ignored'};
  const before=current(),op={context:before.context,generation,phase:'preparing'};
  // Take the lock synchronously, before blur can re-enter through another UI.
  active=op;
  try{
   // A portal dialog can have its own draft and save command. Never submit the
   // parent blank underneath it or move the dialog's active input focus.
   if(before.form?.ownerDocument?.querySelector('dialog[open]')){
    failed(new Error('Pirmiausia užbaikite arba atšaukite atvertą langą.'));
    return {status:'blocked'};
   }
   blur(before);
   changed();
   await settle();
   if(!same(op))return {status:'stale'};
   const snapshot=current();
   if(customsSaveAvailability(snapshot)!=='ready')return {status:'blocked'};
   if(rejectGuard(snapshot))return {status:'blocked'};
   op.tree=snapshot.tree;
   op.phase='saving';changed();
   const {path,body}=customsSaveRequest(snapshot);
   const result=await submit(path,body);
   if(!same(op))return {status:'stale'};
   // A successful HTTP write is never retried just because a parent callback
   // failed. A new editor/version context is required for another save.
   completed={context:op.context};
   if(current().tree!==op.tree){
    failed(new Error('Išsaugota ankstesnė blanko būsena. Naujesni pakeitimai liko šiame lange; prieš tęsdami suderinkite juos su išsaugota archyvo versija.'));
    return {status:'saved-with-newer-edits'};
   }
   await succeeded(result,snapshot);
   return {status:'saved',result};
  }catch(error){
   if(same(op))failed(error,Boolean(completed?.context===op.context));
   return {status:completed?.context===op.context?'saved-callback-error':'failed'};
  }finally{
   if(active===op)active=null;
   if(mounted)changed();
  }
 }
 return {
  request,state,
  phase:()=>active?.phase||'idle',
  pending:()=>Boolean(active),
  setMounted(value){mounted=value;if(!value)generation+=1;},
 };
}
