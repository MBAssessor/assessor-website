export function packageChoices(data, day) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day || '') || data?.list?.id !== '437COM' || data.on !== day
      || !Array.isArray(data.items) || data.items.length > 50 || typeof data.has_more !== 'boolean') {
    throw new Error('Pakuočių kodatoriaus atsakymas nepatvirtintas. Esamas kodas nepakeistas.');
  }
  const seen = new Set();
  return data.items.filter(row => {
    if (typeof row?.code !== 'string' || !/^[A-Z0-9]{2}$/.test(row.code) || typeof row.label !== 'string'
        || typeof row.valid_from !== 'string' || typeof row.valid_to !== 'string') throw new Error('Netaisyklingas pakuočių kodatoriaus įrašas.');
    for (const date of [row.valid_from, row.valid_to]) if (date && !/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error('Nepatvirtinta kodo galiojimo data.');
    if (row.valid_from && row.valid_from > day || row.valid_to && row.valid_to < day) return false;
    if (seen.has(row.code)) throw new Error('Kodatoriaus kodas nevienareikšmis.');
    seen.add(row.code);return true;
  });
}
