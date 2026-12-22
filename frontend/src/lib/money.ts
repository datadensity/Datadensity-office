/**
 * Display formatting for amounts. Amounts arrive as decimal strings and are
 * formatted as strings (Intl.NumberFormat accepts numeric strings), so no
 * float conversion ever touches a figure the user sees.
 */

const formatters = new Map<string, Intl.NumberFormat>();

function formatter(currency: string): Intl.NumberFormat {
  let f = formatters.get(currency);
  if (!f) {
    try {
      f = new Intl.NumberFormat(undefined, { style: "currency", currency });
    } catch {
      f = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2 });
    }
    formatters.set(currency, f);
  }
  return f;
}

export function formatMoney(amount: string, currency: string): string {
  return formatter(currency).format(amount as Intl.StringNumericLiteral);
}

export function isZero(amount: string): boolean {
  return /^-?0*(\.0*)?$/.test(amount.trim());
}

/** Today's date as YYYY-MM-DD in the browser's time zone (for date inputs). */
export function todayIso(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}
