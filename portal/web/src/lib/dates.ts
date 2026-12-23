// Dates as "D Mon YYYY", times in UTC with the letters "UTC" (web.md 5.4).

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

function parse(value: string): Date | null {
  const m = DATE_ONLY.exec(value);
  const d = m ? new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))) : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "2026-12-18" or "2026-12-21T08:40:58Z" -> "18 Dec 2026" (the UTC day). */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "-";
  const d = parse(value);
  if (!d) return value;
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** "2026-12-21T08:40:58Z" -> "21 Dec 2026 08:40 UTC". */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "-";
  const d = parse(value);
  if (!d) return value;
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${formatDate(value)} ${hh}:${mm} UTC`;
}

function plural(n: number, unit: string): string {
  return `${n} ${unit}${n === 1 ? "" : "s"}`;
}

/** 2073 -> "35 minutes"; 604800 -> "7 days". */
export function formatDuration(seconds: number): string {
  const s = Math.max(0, seconds);
  if (s < 3600) return plural(Math.max(1, Math.round(s / 60)), "minute");
  if (s < 2 * 86400) return plural(Math.round(s / 3600), "hour");
  return plural(Math.round(s / 86400), "day");
}

/** Today's date in UTC as YYYY-MM-DD. */
export function todayUtc(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}
