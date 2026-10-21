/** Locale presentation only; never coerce authoritative decimal strings to Number. */
export function compactDecimal(value: unknown): { value: string; scale: string } {
  const text = String(value ?? "");
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(text);
  if (!match) return { value: text || "—", scale: "" };
  const [, sign, integer, fraction = ""] = match;
  const digits = integer.replace(/^0+(?=\d)/, "");
  const power = digits.length > 8 ? 8 : digits.length > 4 ? 4 : 0;
  if (!power) return { value: `${sign}${digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${fraction ? `.${fraction}` : ""}`, scale: "" };
  const raw = BigInt(digits + fraction);
  const divisor = 10n ** BigInt(power + fraction.length);
  const cents = (raw * 100n + divisor / 2n) / divisor;
  return { value: `${sign}${cents / 100n}.${String(cents % 100n).padStart(2, "0")}`, scale: power === 8 ? "亿" : "万" };
}
