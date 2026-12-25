export type ParsedLimit = { ok: true; usd: number | null } | { ok: false; message: string };

/** What someone typed as a monthly limit: an amount in dollars, or null (left empty) for no limit. */
export function parseLimit(text: string): ParsedLimit {
  const amount = text.trim().replace(/^\$\s*/, "");
  if (amount === "") return { ok: true, usd: null };
  // A comma only counts as a thousands separator: "10,50" must never be read as 1050.
  if (!/^(\d{1,6}|\d{1,3},\d{3})(\.\d{1,2})?$/.test(amount)) {
    return { ok: false, message: "Enter an amount in dollars, like 10 or 25.50." };
  }
  const usd = Number(amount.replace(",", ""));
  if (usd === 0) return { ok: false, message: "To stop Redline completely, remove the key instead." };
  return { ok: true, usd };
}

/** The saved limit as it's shown in the form: "10", "25.50", or empty for no limit. */
export function limitText(usd: number | null): string {
  if (usd === null) return "";
  return Number.isInteger(usd) ? String(usd) : usd.toFixed(2);
}

/** When the monthly limit starts over, by the same calendar as the worker (UTC): "January 1". */
export function nextMonth(now = new Date()): string {
  const first = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
  return first.toLocaleDateString("en-US", { month: "long", day: "numeric", timeZone: "UTC" });
}
