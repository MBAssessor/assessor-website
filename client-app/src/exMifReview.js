// Unknown is distinct from a reviewed zero. This is user source attribution, not customs approval.
export function mifRowReviewed(row){
 const numeric=typeof row?.amount==='string'&&/^\d{1,16}(?:[.,]\d{1,2})?$/.test(row.amount);
 return numeric&&typeof row.review_basis==='string'&&row.review_basis.trim().length>=3&&row.review_basis.length<=500
  &&!/[\u0000-\u001f\u007f]/.test(row.review_basis)
  &&row.review_state===(/^0+(?:[.,]0{1,2})?$/.test(row.amount)?'confirmed_zero':'known');
}
export function assertMifRowsReviewed(rows){
 if(!Array.isArray(rows)||rows.length!==2||rows.some(row=>!mifRowReviewed(row)))throw Error('Patvirtinkite 01EK ir 02EK sumas bei jų pagrindą. Nežinomos išlaidos nėra 0.');
 return rows;
}
export function editMifRow(row,patch){const {review_state,...next}=row;return {...next,...patch};}
export function reviewMifRow(row,checked){
 const next=editMifRow(row,{});if(!checked)return next;
 const candidate={...next,review_state:/^0+(?:[.,]0{1,2})?$/.test(row.amount)?'confirmed_zero':'known'};
 assertMifRowsReviewed([candidate,candidate]);return candidate;
}
