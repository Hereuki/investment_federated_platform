// The time chip (web.md 5.3): "Latest", or two dates. "As known on" is sent as the end of
// that day in UTC. Checked before sending: neither date is in the future, and "true as of"
// is not after "as known on".

import type { TimeFixed, TimeLatest } from "../api/generated/model";
import { formatDate, todayUtc } from "./dates";

export type TimeChoice = { mode: "latest" } | { mode: "fixed"; asOf: string; knownOn: string };

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** null when the choice may be sent; otherwise the sentence to show. */
export function timeProblem(choice: TimeChoice, today: string = todayUtc()): string | null {
  if (choice.mode === "latest") return null;
  if (!DAY.test(choice.asOf) || !DAY.test(choice.knownOn)) return "Enter both dates.";
  if (choice.asOf > today || choice.knownOn > today) return "A date cannot be in the future.";
  if (choice.asOf > choice.knownOn) return "\"True as of\" cannot be after \"As known on\".";
  return null;
}

export function timeRequest(choice: TimeChoice): TimeLatest | TimeFixed {
  if (choice.mode === "latest") return { mode: "latest" };
  return { mode: "fixed", as_of: choice.asOf, known_at: `${choice.knownOn}T23:59:59Z` };
}

/** A turn's or a conversation's `time` object in words. */
export function timeInWords(time: Record<string, unknown> | null | undefined): string {
  if (!time || time.mode !== "fixed") return "Latest";
  const asOf = typeof time.as_of === "string" ? time.as_of : null;
  const knownAt = typeof time.known_at === "string" ? time.known_at : null;
  return `True as of ${formatDate(asOf)}, as known on ${formatDate(knownAt)}`;
}
