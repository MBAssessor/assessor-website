import {validateFilters} from './emJournalFilterProfiles.mjs';

// Selection does not include ordering. A filter draft may temporarily contain
// an incomplete/invalid date range; validation still belongs to Apply/Save.
export function hasFilterSelection(value){
 return !!(value.q||value.status||value.date_from||value.date_to||value.reading!=='all');
}

export function clearFilterSelection(value){
 return validateFilters({...value,q:'',status:'',date_from:'',date_to:'',reading:'all'});
}
