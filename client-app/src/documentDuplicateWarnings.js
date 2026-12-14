// Render only rows named by the existing R1233 diagnostic. The response has
// no structured counterpart path; neither message text nor row values are keys.
export function documentDuplicateWarnings({profileId,path,tag,rowCount,issues=[]}){
 const marked=new Map();
 const anchor=tag==='AdditionalInformation'?'code':'referenceNumber';
 if(profileId!=='ex-ie515-3.10'||!['PreviousDocument','SupportingDocument','AdditionalReference','TransportDocument','AdditionalInformation'].includes(tag))return marked;
 if(typeof path!=='string'||!path.endsWith('/'+tag)||!Number.isSafeInteger(rowCount)||rowCount<1)return marked;
 for(const issue of issues){
  if(!issue||issue.kind!=='conditional'||issue.rules?.length!==1||issue.rules[0]!=='R1233LT'||typeof issue.message!=='string'||!issue.message||typeof issue.path!=='string'||!issue.path.startsWith(path+'['))continue;
  const suffix=issue.path.slice(path.length);
  const match=/^\[([1-9][0-9]*)\]\/(referenceNumber|code)\[1\]$/.exec(suffix);
  if(!match||match[2]!==anchor)continue;
  const index=Number(match[1])-1;
  if(!Number.isSafeInteger(index)||index<0||index>=rowCount)continue;
  if(!marked.has(index))marked.set(index,[]);
  if(!marked.get(index).includes(issue.message))marked.get(index).push(issue.message);
 }
 return marked;
}

// A late response must not attach old row ordinals to an edited/reordered tree.
export function currentValidationReport(checked,tree,{profileId,recordId,baseDatasetId}){
 return checked&&!checked.invalidated&&checked.tree===tree&&checked.profileId===profileId
  &&checked.recordId===recordId&&checked.baseDatasetId===baseDatasetId?checked.result:null;
}
