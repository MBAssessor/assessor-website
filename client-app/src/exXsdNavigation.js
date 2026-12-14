// XSD diagnostics refer to the saved tree, never an editable draft or XML text.
export function exXsdIssuePath(issue, tree) {
  if (typeof issue !== 'string' || tree?.tag !== 'Declaration') return null;
  const path = issue.split(' — ')[0];
  if (!/^Declaration(?:\/[A-Za-z][A-Za-z0-9]*\[[1-9]\d*\])+$/.test(path)) return null;
  let node = tree;
  for (const part of path.slice(12).split('/')) {
    const [, tag, ordinal] = /^([A-Za-z][A-Za-z0-9]*)\[([1-9]\d*)\]$/.exec(part);
    const index = Number(ordinal);
    if (!Number.isSafeInteger(index)) return null;
    node = node.children?.filter(child => child.tag === tag)[index - 1];
    if (!node) return null;
  }
  return path;
}
