// Observed column names/order/widths: EM video 02-filters/28.png and 64.png.
// A reference name does not establish a Web Assessor data binding.
export const avildaEmReference = Object.freeze([
  [null, 'Sistema', 50, 'Susieto pranešimo sistema dar neprijungta prie šio stulpelio.'],
  ['open', 'Veiksmai', 150], ['lrn', 'Numeris (LRN)', 150], ['mrn', 'MRN', 150],
  ['type', 'Tipas', 45],
  [null, 'Rūšis', 45, 'Deklaracijos rūšies susiejimas dar nepatvirtintas.'],
  ['created', 'Data', 70], ['process', 'Būklė', 360], ['response', 'Būklės pranešimas', 65],
  ['consignor', 'Siuntėjas', 140], ['consignee', 'Gavėjas', 140], ['declarant', 'Deklarantas', 140],
  ['carrier', 'Vežėjas', 140],
  [null, 'Transportas', 140, 'Fizinio transporto susiejimas dar nepatvirtintas; pristatymo būsena jo neatstoja.'],
  [null, 'Termino data', 70, 'Termino reikšmė ir jos šaltinis dar nepatvirtinti.'],
  ['office', 'Muitinės įstaiga', 100], ['responseDate', 'Paskutinio pranešimo data', 100],
  [null, 'Pranešimas', 100, 'Paskutinio ir būklės pranešimų atskyrimas dar neprijungtas.'],
  [null, 'Vartotojas', 100, 'Nežinoma, kurį veiksmą atlikusį darbuotoją Avilda čia rodo.'],
  [null, 'Pranešimo požymis', null, 'Pranešimo požymio reikšmė ir šaltinis dar nepatvirtinti.'],
  [null, 'Pagrindinis pranešimas', null, 'Pagrindinio pranešimo atrankos taisyklė dar nepatvirtinta.'],
].map(([id, label, width, unavailable]) => Object.freeze({ id, label, width, unavailable })));

// Separate catalog order observed at 244–272s of the 2026-10-24 EM video.
// It does not reorder any saved profile, and the unnamed row is not invented.
const chooserLabels = ['Sistema','Numeris (LRN)','MRN','Tipas','Rūšis','Būklė','Pranešimo požymis','Pagrindinis pranešimas','Siuntėjas','Gavėjas','Vežėjas','Transportas','Deklarantas','Muitinės įstaiga','Data','Termino data','Paskutinio pranešimo data','Veiksmai','Pranešimas','Būklės pranešimas','Vartotojas'];
export const avildaEmChooser = Object.freeze(chooserLabels.map(label => avildaEmReference.find(c => c.label === label)));

export function moveVisibleColumn(columns, id, step) {
  if (step !== -1 && step !== 1) throw new Error('Netinkama perkėlimo kryptis.');
  const result = columns.map(c => ({ ...c }));
  const visible = result.filter(c => c.visible), index = visible.findIndex(c => c.id === id);
  if (index < 0) throw new Error('Pasirinkite matomą stulpelį.');
  const other = visible[index + step];
  if (other) {
    const a = result.findIndex(c => c.id === id), b = result.findIndex(c => c.id === other.id);
    [result[a], result[b]] = [result[b], result[a]];
  }
  return result;
}
