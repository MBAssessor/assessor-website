// These keys are exact code strings: leading zeroes and the message profile matter.
export const PROCEDURE_KEY_FIELDS = [
  'profile_id', 'declaration_type', 'additional_declaration_type',
  'requested_procedure', 'previous_procedure',
];

export function procedureKey(entryOrKey) {
  const key = entryOrKey?.key || entryOrKey;
  return JSON.stringify(PROCEDURE_KEY_FIELDS.map(field => key?.[field] ?? ''));
}

export function completeProcedureKey(entryOrKey) {
  const key = entryOrKey?.key || entryOrKey;
  return PROCEDURE_KEY_FIELDS.every(field => typeof key?.[field] === 'string' && key[field].length > 0);
}

function soleChild(node, tag) {
  const matches = (node?.children || []).filter(child => child.tag === tag);
  return matches.length === 1 ? matches[0] : null;
}

function replaceChild(node, tag, replacement) {
  return {...node, children: node.children.map(child => child.tag === tag ? replacement : child)};
}

// Only the first, sole EX goods item in a new blank document may receive these codes.
// Other fields, including independent Bis/Snd and BD flags, have no proven XML mapping.
export function applyProcedurePreference(tree, spec, entry, {isNewBlank=false, readOnly=false, busy=false}={}) {
  const fail = error => ({ok:false, changed:false, tree, changes:[], error});
  if (readOnly || busy || !isNewBlank) return fail('Nuostatos taikomos tik naujam tuščiam juodraščiui.');
  if (spec?.id !== 'ex-ie515-3.10' || spec?.mode !== 'new_declaration' || tree?.tag !== 'Declaration')
    return fail('Šiai formai EX procedūros nuostatos netaikomos.');
  if (!completeProcedureKey(entry) || entry.key.profile_id !== spec.id)
    return fail('Pasirinktas nepilnas arba kitos formos procedūros raktas.');
  const shipment=soleChild(tree,'GoodsShipment');
  const item=soleChild(shipment,'GoodsItem');
  const procedure=soleChild(item,'Procedure');
  if (!shipment || !item || !procedure) return fail('Dokumente turi būti lygiai viena tuščia siunta ir viena prekė su procedūros grupe.');
  const targets=[
    {parent:tree,tag:'declarationType',value:entry.key.declaration_type,path:'Declaration/declarationType[1]'},
    {parent:tree,tag:'additionalDeclarationType',value:entry.key.additional_declaration_type,path:'Declaration/additionalDeclarationType[1]'},
    {parent:procedure,tag:'requestedProcedure',value:entry.key.requested_procedure,path:'Declaration/GoodsShipment[1]/GoodsItem[1]/Procedure[1]/requestedProcedure[1]'},
    {parent:procedure,tag:'previousProcedure',value:entry.key.previous_procedure,path:'Declaration/GoodsShipment[1]/GoodsItem[1]/Procedure[1]/previousProcedure[1]'},
  ];
  for (const target of targets) {
    const node=soleChild(target.parent,target.tag);
    if (!node || (node.children||[]).length) return fail('Naujo blanko laukas nerastas: '+target.path);
    if (node.text && node.text !== target.value) return fail('Laukas jau užpildytas: '+target.path);
  }
  const selected=new Set(targets.map(target=>soleChild(target.parent,target.tag)));
  function otherFilled(node) {
    if (!node) return false;
    if (!node.children?.length) return !selected.has(node) && Boolean(node.text);
    return node.children.some(otherFilled);
  }
  if (otherFilled(tree)) return fail('Nuostatos taikomos tik dar nepildytam naujam dokumentui.');
  const changes=targets.filter(target => !soleChild(target.parent,target.tag).text).map(({path,value}) => ({path,from:'',to:value}));
  if (!changes.length) return {ok:true, changed:false, tree, changes:[], error:null};
  const replacedProcedure=['requestedProcedure','previousProcedure'].reduce((parent,tag) => {
    const field=tag==='requestedProcedure'?'requested_procedure':'previous_procedure';
    const node=soleChild(parent,tag);
    return replaceChild(parent,tag,{...node,text:entry.key[field]});
  },procedure);
  const replacedItem=replaceChild(item,'Procedure',replacedProcedure);
  const replacedShipment=replaceChild(shipment,'GoodsItem',replacedItem);
  let next=replaceChild(tree,'GoodsShipment',replacedShipment);
  for (const [tag,field] of [['declarationType','declaration_type'],['additionalDeclarationType','additional_declaration_type']]) {
    const node=soleChild(next,tag);
    next=replaceChild(next,tag,{...node,text:entry.key[field]});
  }
  return {ok:true, changed:true, tree:next, changes, error:null};
}
