// A shared view over canonical schema nodes. Layout never owns declaration values.
export function resolveLayout(spec, tree, definitions) {
  if (spec.mode !== 'new_declaration') return [];
  return definitions.flatMap(definition => {
    let schema = spec.tree, node = tree, path = 'Declaration';
    const indices = [];
    for (const tag of definition.parent || []) {
      const nextSchema = schema.children.find(child => child.tag === tag);
      const matches = node.children.map((child, index) => ({child, index})).filter(row => row.child.tag === tag);
      // Ambiguous/missing parents remain available in the standard schema editor.
      if (nextSchema?.max !== 1 || matches.length !== 1) return [];
      schema = nextSchema; node = matches[0].child;
      indices.push(matches[0].index); path += '/' + tag + '[1]';
    }
    const tags = definition.tags.filter(tag => schema.children.some(child => child.tag === tag));
    return tags.length ? [{...definition, tags, schema, node, path, indices, index:indices.length===1?indices[0]:null}] : [];
  });
}

export function replaceLayoutParent(tree, block, value) {
  function replace(node, depth) {
    if (depth === block.indices.length) return value;
    const children = [...node.children], index = block.indices[depth];
    children[index] = replace(children[index], depth + 1);
    return {...node, children};
  }
  return replace(tree, 0);
}

// Block order is visual/tab order only; schema order remains the serialization order.
export function layoutFields(children, tags, inactiveLabels = {}) {
  return tags.flatMap(tag => {
    const matches=children.filter(child => child.tag === tag);
    return matches.length?matches:inactiveLabels[tag]?[{tag,label:inactiveLabels[tag],inactive:true}]:[];
  });
}

// Stable visual positions shared by EX and IM. Values still live in their own schemas.
export const headerAreas=['exporter','identity','offices','recipient','carrier','declarant','representative','consignor','countries','departure','delivery','border','invoice','modes','transaction','location','equipment'];
export const headerArea=area=>['consignee','importer'].includes(area)?'recipient':area;
