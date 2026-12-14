// Swap adjacent rows in one SupportingDocument collection, keeping every child
// and non-document slot intact. rowIndex is the original collection ordinal.
export function moveSupportingDocument(parent,rowIndex,direction,{readOnly=false}={}){
 if(readOnly||!Array.isArray(parent?.children)||!Number.isInteger(rowIndex)||![-1,1].includes(direction))return parent;
 const positions=parent.children.flatMap((child,index)=>child.tag==='SupportingDocument'?[index]:[]);
 const destination=rowIndex+direction;
 if(rowIndex<0||rowIndex>=positions.length||destination<0||destination>=positions.length)return parent;
 const children=[...parent.children],from=positions[rowIndex],to=positions[destination];
 [children[from],children[to]]=[children[to],children[from]];
 return {...parent,children};
}
