// The preview belongs to the participant and environment present at opening.
// Compare contents: callers may rebuild an equivalent schema/node on each render.
export function capturePartyPickerContext({schema,node,contextKey}){
 return {schema:JSON.stringify(schema),node:JSON.stringify(node),contextKey};
}
export function partyPickerProblem(opened,current){
 if(current.readOnly)return 'Blanką leidžiama tik peržiūrėti. Registro pasirinkimo pritaikyti negalima.';
 if(!opened)return 'Atverkite organizacijų pasirinkimą iš naujo.';
 if(opened.contextKey!==current.contextKey||opened.schema!==JSON.stringify(current.schema)||opened.node!==JSON.stringify(current.node))return 'Pasikeitė deklaracija, dalyvio duomenys arba naudotojo aplinka. Uždarykite šį langą ir atverkite pasirinkimą iš naujo.';
 return '';
}
export function commitPartyPickerChoice(opened,current,value,onChange){
 const problem=partyPickerProblem(opened,current);
 if(problem)throw new Error(problem);
 return onChange(value);
}
