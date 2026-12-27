// The application's words in both languages (web.md 4.4). Each area keeps its own file in
// messages/; this file puts them together. `useT()` gives the words of the language in use;
// `messages(lang)` gives them outside a component.

import { useLang, type Lang } from "./lang";
import * as answer from "./messages/answer";
import * as core from "./messages/core";
import * as screens from "./messages/screens";
import * as stewardship from "./messages/stewardship";

const catalogs = {
  en: { ...core.en, answer: answer.en, screens: screens.en, stewardship: stewardship.en },
  fr: { ...core.fr, answer: answer.fr, screens: screens.fr, stewardship: stewardship.fr },
};

export type Messages = typeof catalogs.en;

export function messages(lang: Lang): Messages {
  return catalogs[lang];
}

export function useT(): Messages {
  return messages(useLang().lang);
}

export { LANGS, LangProvider, useLang, type Lang } from "./lang";
