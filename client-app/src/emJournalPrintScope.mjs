import {validateFilters} from './emJournalFilterProfiles.mjs';
export const largePrintThreshold=500;
const statuses={'':'Visos',draft:'Juodraštis',validated:'Patikrinta',frozen:'Užfiksuota',submitted:'Pateikta',accepted:'Priimta',rejected:'Atmesta',closed:'Uždaryta'};
export function printScopeSummary(scope){
 const f=validateFilters(scope.filters);
 return {period:`${f.date_from||'be pradžios ribos'} – ${f.date_to||'be pabaigos ribos'} (sukūrimo data, UTC, imtinai)`,
  search:f.q||'Visi LRN / MRN',status:statuses[f.status],reading:{all:'Visi',read:'Skaityti',unread:'Neskaityti'}[f.reading],
  total:scope.total,warning:scope.total>largePrintThreshold||(!f.date_from&&!f.date_to)};
}
export function guardDailyPrintTotal(total,approved){
 if(total>largePrintThreshold&&!approved)throw Object.assign(Error('Atrinktų įrašų padaugėjo. Peržiūrėkite perspėjimą prieš tęsdami.'),{printTotal:total});
}
