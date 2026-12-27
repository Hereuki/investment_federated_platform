// The sentences of the Withheld tab (web.md 5.5). Counts only, never content, and never a
// count for one answer or one entity. The wording of the first and the third sentence is
// subject to compliance sign-off: change it in i18n/messages/screens.ts only (English and
// French, web.md 4.4). Every function takes the language, English by default.

import { messages } from "../i18n";
import type { Lang } from "../i18n/lang";

export function outsideViewSentence(count: number, lang: Lang = "en"): string {
  return messages(lang).screens.withheld.outsideView(count);
}

/** The standing restriction notice in English; `standingNotice` gives it in a language. */
export const STANDING_NOTICE = messages("en").screens.withheld.standingNotice;

export function standingNotice(lang: Lang = "en"): string {
  return messages(lang).screens.withheld.standingNotice;
}

export function sourceLeftOutSentence(dataProduct: string, lang: Lang = "en"): string {
  return messages(lang).screens.withheld.sourceLeftOut(dataProduct);
}
