// Display-only working totals. Saved reconciliation and Apply remain server-owned.
const scale = 1000000n;
function decimal(value) {
  if (typeof value !== 'string' || !/^\d{1,16}(\.\d{1,6})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  return BigInt(whole) * scale + BigInt(fraction.padEnd(6, '0'));
}
function format(value) {
  const fraction = (value % scale).toString().padStart(6, '0').replace(/0+$/, '');
  return (value / scale).toString() + (fraction ? '.' + fraction : '');
}
function grouped(lines, field, unitField, validUnit) {
  if (!lines.length) return '—';
  const groups = new Map(); let incomplete = false;
  for (const row of lines) {
    const amount = decimal(row[field]), unit = row[unitField];
    if (amount === null || typeof unit !== 'string' || !validUnit(unit)) { incomplete = true; continue; }
    groups.set(unit, (groups.get(unit) || 0n) + amount);
  }
  const known = [...groups].map(([unit, value]) => `${format(value)} ${unit}`).join('; ');
  return incomplete ? (known ? `TODO · žinoma: ${known}` : 'TODO') : known;
}
export function goodsTableTotals(lines) {
  return {
    count: lines.length,
    quantity: grouped(lines, 'quantity', 'unit', value => !!value.trim() && value === value.trim()),
    amount: grouped(lines, 'line_amount', 'currency', value => /^[A-Z]{3}$/.test(value)),
    net: grouped(lines, 'net_weight', 'mass_unit', value => value === 'kg'),
    gross: grouped(lines, 'gross_weight', 'mass_unit', value => value === 'kg'),
  };
}
