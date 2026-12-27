// The time chip (web.md 5.3): "Latest", or two dates. "As known on" is sent as the end of
// that day in UTC. Checked before sending: neither date is in the future, and "true as of"
// is not after "as known on".

import type { TimeFixed, TimeLatest } from "../api/generated/model";
import { messages } from "../i18n";
import type { Lang } from "../i18n/lang";
import { formatDate, todayUtc } from "./dates";

export type TimeChoice = { mode: "latest" } | { mode: "fixed"; asOf: string; knownOn: string };

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** null when the choice may be sent; otherwise the sentence to show (in `lang`, English by default). */
export function timeProblem(choice: TimeChoice, today: string = todayUtc(), lang: Lang = "en"): string | null {
  if (choice.mode === "latest") return null;
  const words = messages(lang).screens.time;
  if (!DAY.test(choice.asOf) || !DAY.test(choice.knownOn)) return words.enterBoth;
  if (choice.asOf > today || choice.knownOn > today) return words.future;
  if (choice.asOf > choice.knownOn) return words.order;
  return null;
}

export function timeRequest(choice: TimeChoice): TimeLatest | TimeFixed {
  if (choice.mode === "latest") return { mode: "latest" };
  return { mode: "fixed", as_of: choice.asOf, known_at: `${choice.knownOn}T23:59:59Z` };
}

/** A turn's or a conversation's `time` object in words. */
export function timeInWords(time: Record<string, unknown> | null | undefined, lang: Lang = "en"): string {
  const words = messages(lang).screens.time;
  if (!time || time.mode !== "fixed") return words.latest;
  const asOf = typeof time.as_of === "string" ? time.as_of : null;
  const knownAt = typeof time.known_at === "string" ? time.known_at : null;
  return words.inWords(formatDate(asOf, lang), formatDate(knownAt, lang));
}
