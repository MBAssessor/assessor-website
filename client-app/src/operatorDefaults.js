// Form-entry defaults only. Certificate possession and sending stay separate.
export function checkedOperatorContext(data) {
  if (!data || data.scope !== 'form_operator_context' || data.contract_version !== 1 || data.changed !== false
      || data.authenticated_to_customs !== false || data.can_sign !== false || data.can_send !== false
      || !Number.isSafeInteger(data.actor_id) || data.actor_id < 1 || !Number.isSafeInteger(data.client_id) || data.client_id < 1) throw new Error('Netinkamas operatoriaus kontekstas.');
  const p = data.profile;
  if (p == null) return null;
  if (p.environment !== 'test' || !Number.isSafeInteger(p.bap_request_id) || p.bap_request_id < 1
      || typeof p.name !== 'string' || !p.name.trim() || p.name.length > 70
      || typeof p.email !== 'string' || !/^[^\s@]+@[^\s@]+$/.test(p.email)
      || typeof p.company !== 'string' || !p.company.trim()
      || typeof p.eori !== 'string' || !/^[A-Z]{2}[!-~]{1,15}$/.test(p.eori)
      || !/^[0-9a-fA-F]{40}$/.test(p.certificate_thumbprint || '')) throw new Error('Nepatvirtinta TEST profilio forma.');
  return {...p, actor_id:data.actor_id, client_id:data.client_id};
}

function nonempty(node) {
  return !!node && (String(node.text || '').trim() !== '' || (node.children || []).some(nonempty));
}
export function operatorCanInitialize(tree) {
  return tree?.tag === 'Declaration' && !(tree.children || []).filter(n => ['Declarant','Representative'].includes(n.tag)).some(nonempty);
}
export function prepareOperatorSource(tree, spec, {recordId,readOnly=false}={}) {
  if (spec?.id !== 'ex-ie515-3.10' || recordId || readOnly || !operatorCanInitialize(tree)) return tree;
  const next=structuredClone(tree);
  next.paper_data={version:1,profile:spec.id,...next.paper_data,declarant_source:'field14'};
  return next;
}
export function applyOperatorDefault(tree, spec, operator) {
  if (spec?.id !== 'ex-ie515-3.10' || tree?.tag !== 'Declaration' || operator?.environment !== 'test') throw new Error('TEST profilis skirtas EX blankui.');
  if ((tree.children || []).filter(n=>n.tag === 'Representative').some(nonempty)) throw new Error('Atstovas jau įvestas. Jo vaidmens automatiškai nekeisime.');
  const schema = spec.tree.children.find(n=>n.tag === 'Declarant');
  if (!schema?.children.some(n=>n.tag === 'identificationNumber')) throw new Error('Kataloge nėra deklaranto identifikatoriaus.');
  const leaf = (tag,text) => ({tag,text,children:[]});
  const declaration = {tag:'Declarant',text:'',children:[leaf('identificationNumber',operator.eori)]};
  const contact = schema.children.find(n=>n.tag === 'ContactPerson');
  if (contact) {
    const values = {sequenceNumber:'1',name:operator.name,eMailAddress:operator.email};
    declaration.children.push({tag:'ContactPerson',text:'',children:contact.children.filter(n=>!n.system && (Object.hasOwn(values,n.tag)||n.min>0)).map(n=>leaf(n.tag,values[n.tag]||''))});
  }
  const next = structuredClone(tree), oldIndex = next.children.findIndex(n=>n.tag === 'Declarant');
  if (oldIndex < 0) next.children.push(declaration); else next.children[oldIndex] = declaration;
  if (next.paper_data) next.paper_data.declarant_source = 'field14';
  return next;
}
