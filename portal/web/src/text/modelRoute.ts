// The model route line shown above the Send button before a question is sent (web.md,
// section 7). `region` is me.region ("EU" or "US"). The wording, in English and French, is in
// i18n/messages/screens.ts (web.md 4.4): change it there only.

import { messages } from "../i18n";
import type { Lang } from "../i18n/lang";

/** The lines of one language. */
export function modelRouteLinesFor(lang: Lang = "en") {
  return messages(lang).screens.modelRoute;
}

/** The lines in English (web.md 7, word for word). */
export const modelRouteLines = modelRouteLinesFor("en");
