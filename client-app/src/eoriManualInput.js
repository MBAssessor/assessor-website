export function manualEoris(text){
 const values=String(text||'').split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
 if(!values.length||values.length>10)throw new Error('Įrašykite nuo 1 iki 10 EORI numerių, po vieną atskiroje eilutėje.');
 if(values.some(v=>!(/^[A-Z]{2}[!-~]{1,15}$/).test(v)||v==='LT999999999999999'))throw new Error('Patikrinkite EORI numerius: šalies raidės turi būti didžiosios, numerio viduje negali būti tarpų. Fizinio asmens pakaitinis žymuo nėra EORI.');
 return values;
}
export function officialEoriLabel(description){
 if(description==='Valid')return 'Galioja';
 if(description==='Invalid')return 'Negalioja';
 return description||'Nepatvirtinta';
}
