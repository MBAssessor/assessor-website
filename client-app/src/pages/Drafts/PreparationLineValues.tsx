import React, {useState} from 'react';

const labels = {quantity: 'Kiekis', unit_price: 'Vieneto kaina', line_amount: 'Eilutės suma',
  net_weight: 'Neto masė', gross_weight: 'Bruto masė'};
const notation = {integer_exact: 'Sveikasis skaičius', decimal_dot: 'Taškas kaip dešimtainis skirtukas',
  decimal_comma: 'Kablelis kaip dešimtainis skirtukas'};
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const strings = value => Array.isArray(value) && value.length <= 32 &&
  value.every(item => typeof item === 'string' && item.length <= 100);
const digest = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);

export function validLineValues(value) {
  if (!object(value) || value.contract_version !== 1 || value.scope !== 'invoice_line_numeric_review' ||
      value.requires_review !== true || value.eligible_for_mapping !== false || value.ready_for_submission !== false ||
      !Array.isArray(value.numeric_observations) || value.numeric_observations.length > 5 ||
      !strings(value.diagnostics) || !strings(value.source_issues) || !object(value.context)) return false;
  if (!['unit', 'currency', 'mass_unit'].every(key => value.context[key] === null ||
      (typeof value.context[key] === 'string' && value.context[key].length <= 1000))) return false;
  const fields = new Set();
  return value.numeric_observations.every(item => {
    if (!object(item) || typeof item.field !== 'string' || !Object.hasOwn(labels, item.field) || fields.has(item.field) ||
        !digest(item.id) || (item.raw_value !== null && (typeof item.raw_value !== 'string' || item.raw_value.length > 1000)) ||
        !Number.isInteger(item.column) || item.column <= 0 || !strings(item.diagnostics) ||
        !Array.isArray(item.options) || item.options.length > 1 || typeof item.status !== 'string' ||
        (item.coordinate !== undefined && (typeof item.coordinate !== 'string' || item.coordinate.length > 32)) ||
        !object(item.source) || !Number.isInteger(item.source.document_id) || item.source.document_id <= 0 ||
        !digest(item.source.original_sha256) || !digest(item.source.artifact_sha256)) return false;
    fields.add(item.field);
    return item.options.every(option => {
      if (!object(option) || typeof option.notation !== 'string' || !Object.hasOwn(notation, option.notation) ||
          item.cell_kind !== 'literal' || typeof item.raw_value !== 'string' ||
          typeof option.decimal_value !== 'string') return false;
      if (option.notation === 'integer_exact') return item.status === 'integer_review_required' &&
        /^[0-9]{1,16}$/.test(item.raw_value) && option.decimal_value === item.raw_value;
      const comma = option.notation === 'decimal_comma';
      return item.status === 'notation_review_required' &&
        (comma ? /^[0-9]{1,16},[0-9]{1,6}$/ : /^[0-9]{1,16}\.[0-9]{1,6}$/).test(item.raw_value) &&
        option.decimal_value === (comma ? item.raw_value.replace(',', '.') : item.raw_value);
    });
  });
}

export default function PreparationLineValues({value, onRecord, disabled}) {
  const [reason, setReason] = useState('');
  const [reviewed, setReviewed] = useState(false);
  if (value === undefined) return null;
  if (!validLineValues(value)) return <p role="alert">Skaičių pasiūlymų patikimai parodyti nepavyko. Atnaujinkite peržiūrą.</p>;
  return <details style={{marginTop: 8}}>
    <summary>Kiekių, sumų ir masių skaičių peržiūra</summary>
    <p>Galimi užrašai pateikti tik palyginimui su originalu. Skirtuko reikšmė nepasirinkta; skaičiai į deklaraciją neperkeliami.</p>
    <p>Vienetas: {value.context.unit || 'nenurodytas'}; valiuta: {value.context.currency || 'nenurodyta'}; masės vienetas: {value.context.mass_unit || 'nenurodytas'}.</p>
    {value.numeric_observations.filter(item => item.field !== 'unit_price').map(item => <div key={item.id} style={{marginBottom: 8}}>
      <strong>{labels[item.field]}</strong> · {item.coordinate || `stulpelis ${item.column}`} · originale: {item.raw_value === null ? 'reikšmė neprieinama' : item.raw_value || 'tuščia'}
      {item.options.length ? <ul>{item.options.map(option => <li key={option.notation}>{notation[option.notation]} → {option.decimal_value}. Reikia atskiros žmogaus peržiūros.
        {onRecord ? <button style={{marginLeft: 8}} disabled={disabled || !reviewed || reason.trim().length < 3 || reason.trim().length > 1000}
          onClick={() => onRecord(item.id, option.notation, reason, reviewed)}>Užfiksuoti šį užrašą</button> : null}
      </li>)}</ul> :
        <p>Patikimas skaitinis variantas nepateiktas. Patikrinkite formulę, išsaugotą reikšmę, užrašą ir skaitymo ribas originale.</p>}
    </div>)}
    {!value.numeric_observations.length ? <p>Šios eilutės skaičių pasiūlymų nėra.</p> : null}
    {value.diagnostics.length || value.source_issues.length ? <p>Yra šaltinio arba skaičių interpretavimo pastabų. Variantų buvimas jų nepanaikina.</p> : null}
    {onRecord ? <div>
      <label>Pagrindimas šiam pasirinkimui <input value={reason} maxLength={1000} disabled={disabled}
        onChange={event => {setReason(event.target.value); setReviewed(false);}} /></label>
      <label style={{display: 'block'}}><input type="checkbox" checked={reviewed} disabled={disabled}
        onChange={event => setReviewed(event.target.checked)} /> Sutikrinau originalą ir pasirinkto užrašo skirtuko reikšmę</label>
      <p>Užfiksuojama tik šio skaičiaus interpretacija ir pagrindimas. Vieneto, dokumentų ryšio ar deklaracijos patvirtinimas neatliekamas.</p>
    </div> : null}
    <p>Vienetai nekonvertuojami, sumos neperskaičiuojamos, prekių ir dokumentų ryšiai nepatvirtinami. Tai nėra valiutos ar muitinės tikslumo patikra.</p>
  </details>;
}
