export function emptyNode(s){return {tag:s.tag,text:'',children:s.children.flatMap(c=>c.system?[]:Array.from({length:c.children.length?c.min:1},()=>emptyNode(c)))}}
