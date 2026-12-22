/**
 * Currency formatting and conversion utilities.
 * All monetary values in BITESYNC are stored as integer paise.
 */

export function formatPaise(paise, { showDecimals = true } = {}) {
  const safePaise = Number.isFinite(paise) ? Math.round(paise) : 0;
  const isNegative = safePaise < 0;
  const absPaise = Math.abs(safePaise);
  const rupees = absPaise / 100;

  const formatted = showDecimals
    ? rupees.toLocaleString('en-IN', {
        minimumFractionDigits: absPaise % 100 === 0 ? 0 : 2,
        maximumFractionDigits: 2,
      })
    : Math.round(rupees).toLocaleString('en-IN');

  return `${isNegative ? '-' : ''}₹${formatted}`;
}

export function formatPaiseExact(paise) {
  const safePaise = Number.isFinite(paise) ? Math.round(paise) : 0;
  const isNegative = safePaise < 0;
  const rupees = Math.abs(safePaise) / 100;
  return `${isNegative ? '-' : ''}₹${rupees.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function rupeesToPaise(rupees) {
  const num = Number(rupees);
  if (!Number.isFinite(num)) return 0;
  return Math.round(num * 100);
}
