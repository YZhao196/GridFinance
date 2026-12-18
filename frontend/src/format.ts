export const MINUS = "\u2212";
export const EM = "\u2014";

let currency = "AUD";
export const setCurrency = (c: string) => (currency = c || "AUD");

const symbols: Record<string, string> = { AUD: "$", USD: "$", CAD: "$", NZD: "$", GBP: "£", EUR: "€", JPY: "¥" };
export const symbol = () => symbols[currency] ?? "";

/** Money: a null is absence (an em dash), never $0.00 (FRONTEND.md §8). */
export function money(v: number | null | undefined, opts: { sign?: boolean; compact?: boolean; decimals?: number } = {}): string {
  if (v === null || v === undefined || Number.isNaN(v)) return EM;
  const abs = Math.abs(v);
  let body: string;
  const tier = opts.compact ? ([[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "k"]] as const).find(([n]) => abs >= n) : undefined;
  if (tier) {
    body = (abs / tier[0]).toLocaleString("en-AU", { maximumFractionDigits: abs / tier[0] >= 10 ? 0 : 1 }) + tier[1];
  } else {
    const d = opts.decimals ?? 2;
    body = abs.toLocaleString("en-AU", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const s = symbol();
  const rounded = Math.round(abs * 100) === 0;
  const glyph = v < 0 && !rounded ? MINUS : opts.sign && v > 0 ? "+" : "";
  return `${glyph}${s}${body}`;
}

export const pct = (v: number | null | undefined, d = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? EM : `${(v * 100).toFixed(d)}%`;

export const signClass = (n: number | null | undefined) => (n && n > 0 ? "pos" : n && n < 0 ? "neg" : "");

export function parseDay(s: string | null | undefined): Date | null {
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
}
export const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export function shortDate(s: string | null | undefined): string {
  const d = parseDay(s);
  return d ? d.toLocaleDateString("en-AU", { day: "numeric", month: "short" }) : EM;
}
export function longDate(s: string | null | undefined): string {
  const d = parseDay(s);
  return d ? d.toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : EM;
}
export function monthLabel(s: string): string {
  const d = parseDay(s);
  return d ? d.toLocaleDateString("en-AU", { month: "short" }) : s;
}
export function when(s: string | null | undefined): string {
  if (!s) return EM;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString("en-AU", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** Fuzzy highlight: the matched characters, for the palette. */
export function matchIndexes(text: string, query: string): number[] | null {
  const q = query.toLowerCase();
  const t = text.toLowerCase();
  if (!q) return [];
  const sub = t.indexOf(q);
  if (sub >= 0) return Array.from({ length: q.length }, (_, i) => sub + i);
  const out: number[] = [];
  let at = 0;
  for (const ch of q) {
    const i = t.indexOf(ch, at);
    if (i < 0) return null;
    out.push(i);
    at = i + 1;
  }
  return out;
}

/** A plain whole number, never money: a count of rules or items is not a dollar figure. */
export const count = (n: number | null | undefined) => String(Math.round(n ?? 0));
export const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;
export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
