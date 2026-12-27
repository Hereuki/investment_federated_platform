// The interface language (web.md 4.4, branch 56a): English or French.
//
// The first visit follows the browser's language (French when it starts with "fr", otherwise
// English); the switch in the frame changes it, and the choice is kept in the browser
// (localStorage "ifp-lang"), never on the server. The language is carried to Keycloak's sign-in
// page through the sign-in link (`lang`, web.md 5.1). Text that comes from the platform (answers,
// facts, names, routing reasons) is shown as sent: only the application's own words change.
//
// Outside a LangProvider (most component tests) the language is English.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Lang = "en" | "fr";
export const LANGS: readonly Lang[] = ["en", "fr"];
export const LANG_KEY = "ifp-lang";

export function isLang(value: unknown): value is Lang {
  return value === "en" || value === "fr";
}

export function storedLang(): Lang | null {
  try {
    const value = window.localStorage.getItem(LANG_KEY);
    return isLang(value) ? value : null;
  } catch {
    return null;
  }
}

export function browserLang(): Lang {
  const first = (navigator.languages?.[0] ?? navigator.language ?? "").toLowerCase();
  return first.startsWith("fr") ? "fr" : "en";
}

export function initialLang(): Lang {
  return storedLang() ?? browserLang();
}

type LangState = { lang: Lang; setLang: (lang: Lang) => void };

const LangContext = createContext<LangState>({ lang: "en", setLang: () => {} });

export function LangProvider({ children, initial }: { children: ReactNode; initial?: Lang }) {
  const [lang, setState] = useState<Lang>(() => initial ?? initialLang());
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const setLang = useCallback((next: Lang) => {
    setState(next);
    try {
      window.localStorage.setItem(LANG_KEY, next);
    } catch {
      // A browser that refuses storage keeps the choice for this page only.
    }
  }, []);
  const value = useMemo(() => ({ lang, setLang }), [lang, setLang]);
  return <LangContext.Provider value={value}>{children}</LangContext.Provider>;
}

export function useLang(): LangState {
  return useContext(LangContext);
}
