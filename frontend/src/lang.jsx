import { useState } from "react";

const KEY = "clearbank.lang";

/** The reader's language for customer pages. Remembered in this browser only, as a convenience. */
export function useLang() {
  const [lang, set] = useState(() => { try { return localStorage.getItem(KEY) || "en"; } catch { return "en"; } });
  const setLang = (l) => { set(l); try { localStorage.setItem(KEY, l); } catch { /* private window */ } };
  return [lang, setLang];
}

export function LangToggle({ lang, setLang }) {
  return (
    <span className="langs" role="group" aria-label="Language / भाषा">
      <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>English</button>
      <button type="button" aria-pressed={lang === "hi"} lang="hi" onClick={() => setLang("hi")}>हिंदी</button>
    </span>
  );
}
