// Dates as "D Mon YYYY", times in UTC with the letters "UTC" (web.md 5.4). In French the month is
// French ("18 déc. 2026"); every function takes the language, English by default (web.md 4.4).

import { messages } from "../i18n";
import type { Lang } from "../i18n/lang";

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

function parse(value: string): Date | null {
  const m = DATE_ONLY.exec(value);
  const d = m ? new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))) : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "2026-12-18" or "2026-12-21T08:40:58Z" -> "18 Dec 2026" (the UTC day). */
export function formatDate(value: string | null | undefined, lang: Lang = "en"): string {
  if (!value) return "-";
  const d = parse(value);
  if (!d) return value;
  return `${d.getUTCDate()} ${messages(lang).dates.months[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** "2026-12-21T08:40:58Z" -> "21 Dec 2026 08:40 UTC". */
export function formatDateTime(value: string | null | undefined, lang: Lang = "en"): string {
  if (!value) return "-";
  const d = parse(value);
  if (!d) return value;
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${formatDate(value, lang)} ${hh}:${mm} UTC`;
}

/** 2073 -> "35 minutes"; 604800 -> "7 days". */
export function formatDuration(seconds: number, lang: Lang = "en"): string {
  const words = messages(lang).dates;
  const s = Math.max(0, seconds);
  if (s < 3600) return words.minutes(Math.max(1, Math.round(s / 60)));
  if (s < 2 * 86400) return words.hours(Math.round(s / 3600));
  return words.days(Math.round(s / 86400));
}

/** Today's date in UTC as YYYY-MM-DD. */
export function todayUtc(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}
