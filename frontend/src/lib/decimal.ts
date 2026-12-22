/**
 * Exact decimal arithmetic for live previews in forms, using BigInt.
 * Mirrors backend/app/finance/money.py (half-up rounding per line, totals are
 * sums of rounded lines) so the preview always equals what the server saves.
 * The server remains the authority: it recomputes everything on save.
 */

interface Dec {
  units: bigint; // value = units / 10^scale
  scale: number;
}

const DECIMAL = /^-?\d+(\.\d+)?$/;

export function parseDecimal(text: string): Dec | null {
  const s = text.trim();
  if (!DECIMAL.test(s)) return null;
  const [whole, frac = ""] = s.split(".");
  return { units: BigInt(whole + frac), scale: frac.length };
}

function rescale(d: Dec, scale: number): Dec {
  return { units: d.units * 10n ** BigInt(scale - d.scale), scale };
}

function add(a: Dec, b: Dec): Dec {
  const scale = Math.max(a.scale, b.scale);
  return { units: rescale(a, scale).units + rescale(b, scale).units, scale };
}

function mul(a: Dec, b: Dec): Dec {
  return { units: a.units * b.units, scale: a.scale + b.scale };
}

/** Round half away from zero (Python's ROUND_HALF_UP) to `places` decimals. */
function round(d: Dec, places: number): Dec {
  if (d.scale <= places) return rescale(d, places);
  const divisor = 10n ** BigInt(d.scale - places);
  const negative = d.units < 0n;
  const abs = negative ? -d.units : d.units;
  let q = abs / divisor;
  if ((abs % divisor) * 2n >= divisor) q += 1n;
  return { units: negative ? -q : q, scale: places };
}

export function formatDecimal(d: Dec): string {
  const negative = d.units < 0n;
  const digits = (negative ? -d.units : d.units).toString().padStart(d.scale + 1, "0");
  const whole = digits.slice(0, digits.length - d.scale);
  const frac = d.scale ? `.${digits.slice(digits.length - d.scale)}` : "";
  return `${negative ? "-" : ""}${whole}${frac}`;
}

const ZERO: Dec = { units: 0n, scale: 0 };

export interface LineAmounts {
  subtotal: string;
  tax: string;
  total: string;
}

/** Amounts of one line, or null while its inputs are incomplete. */
export function lineAmounts(
  quantity: string,
  unitPrice: string,
  taxRate: string,
  minorUnits: number,
): LineAmounts | null {
  const q = parseDecimal(quantity);
  const p = parseDecimal(unitPrice);
  const r = parseDecimal(taxRate || "0");
  if (!q || !p || !r) return null;
  const subtotal = round(mul(q, p), minorUnits);
  const tax = round({ ...mul(subtotal, r), scale: subtotal.scale + r.scale + 2 }, minorUnits);
  return {
    subtotal: formatDecimal(subtotal),
    tax: formatDecimal(tax),
    total: formatDecimal(add(subtotal, tax)),
  };
}

/** Sum of decimal strings, at `minorUnits` places. */
export function sumAmounts(values: string[], minorUnits: number): string {
  const total = values.reduce((acc, v) => add(acc, parseDecimal(v) ?? ZERO), ZERO);
  return formatDecimal(round(total, minorUnits));
}
