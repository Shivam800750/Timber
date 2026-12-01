import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { LangToggle, useLang } from "../lang.jsx";

const T = {
  en: {
    title: "Ask a question",
    hello: "Hello. Ask me about loans, cards, deposits, charges or complaints, or pick a question below.",
    chips: ["Why was my loan declined?", "Is there a charge to prepay my home loan?", "What is the processing fee on a personal loan?", "My card is lost", "How do I complain?"],
    placeholder: "For example: is there a charge to prepay my home loan?", ask: "Ask", checking: "Checking our policies",
    why: "Why this answer", based: "What it was based on", checks: "Checks run before showing it", good: "Good to know",
    passed: "Passed: ", failed: "Not passed: ", person: "Talk to a person", wrong: "This looks wrong",
    ticket: (ref) => `Your reference is ${ref}. A specialist will contact you within 1 working day. Your question, the sources shown and this reference are kept together so nobody has to ask you to repeat yourself.`,
  },
  hi: {
    title: "सवाल पूछें",
    hello: "नमस्ते। लोन, कार्ड, जमा, शुल्क या शिकायत के बारे में पूछिए, या नीचे से कोई सवाल चुनिए।",
    chips: ["मेरा लोन क्यों अस्वीकार हुआ?", "क्या होम लोन का प्रीपेमेंट करने पर शुल्क लगता है?", "पर्सनल लोन पर प्रोसेसिंग फ़ीस कितनी है?", "मेरा कार्ड खो गया है", "मैं शिकायत कैसे करूँ?"],
    placeholder: "जैसे: क्या होम लोन का प्रीपेमेंट करने पर शुल्क लगता है?", ask: "पूछें", checking: "हमारी नीतियाँ देख रहे हैं",
    why: "यह जवाब क्यों", based: "किस आधार पर", checks: "दिखाने से पहले की गई जाँचें", good: "जानने लायक",
    passed: "पास: ", failed: "पास नहीं: ", person: "किसी व्यक्ति से बात करें", wrong: "यह गलत लगता है",
    ticket: (ref) => `आपका संदर्भ नंबर ${ref} है। कोई विशेषज्ञ 1 कार्य दिवस में आपसे संपर्क करेंगे। आपका सवाल, दिखाए गए स्रोत और यह संदर्भ साथ रखे जाते हैं, ताकि आपको कुछ दोबारा बताना न पड़े।`,
  },
};

function Why({ why, t }) {
  return (
    <details className="why" open>
      <summary>{t.why}</summary>
      <h3>{t.based}</h3>
      <ul>{why.sources.map((s) => <li key={s}>{s}</li>)}</ul>
      <h3>{t.checks}</h3>
      <ul>{why.checks.map(([c, ok]) => <li key={c}><b className={ok ? "ok" : "bad"}>{ok ? t.passed : t.failed}</b>{c}</li>)}</ul>
      {why.note && (<><h3>{t.good}</h3><p>{why.note}</p></>)}
    </details>
  );
}

export default function Assistant() {
  const [lang, setLang] = useLang();
  const t = T[lang];
  const [log, setLog] = useState([{ role: "bot", text: null, lang: null }]);  // null text: the greeting, in the current language
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [log]);
  const push = (m) => setLog((l) => [...l, m]);

  const ask = async (text) => {
    text = text.trim();
    if (!text || busy) return;
    setQ(""); setBusy(true); push({ role: "user", text });
    // In Hindi mode every answer is in Hindi. In English mode the answer follows the question, so a question
    // typed in Hindi still gets a Hindi answer.
    try { const r = await api.chat(text, lang === "hi" ? "hi" : undefined); push({ role: "bot", text: r.answer, why: r.why, chatId: r.id, lang: r.lang }); }
    catch (e) { push({ role: "bot", text: e.message }); }
    finally { setBusy(false); }
  };
  const ticket = async (kind, m) => {
    const tt = T[m.lang || lang];
    try {
      const g = await api.grievance({ kind, subject: kind === "wrong_answer" ? "This answer looks wrong" : "Please call me back", chat_log_id: m.chatId ?? null });
      push({ role: "bot", text: tt.ticket(g.ref), lang: m.lang });
    } catch (e) { push({ role: "bot", text: e.message }); }
  };

  return (
    <section className="card" lang={lang}>
      <div className="row between"><h1>{t.title}</h1><LangToggle lang={lang} setLang={setLang} /></div>
      <div className="log" aria-live="polite">
        {log.map((m, i) => {
          const mt = T[m.lang || lang];
          return (
            <div key={i} className={`m ${m.role === "user" ? "u" : "b"}`} lang={m.lang || undefined}>
              {m.text ?? t.hello}
              {m.why && <Why why={m.why} t={mt} />}
              {m.why && (
                <div className="row">
                  <button className="ghost" onClick={() => ticket("callback", m)}>{mt.person}</button>
                  <button className="ghost" onClick={() => ticket("wrong_answer", m)}>{mt.wrong}</button>
                </div>
              )}
            </div>
          );
        })}
        {busy && <div className="m b">{t.checking} <span className="typing" aria-hidden="true"><i /><i /><i /></span></div>}
        <div ref={end} />
      </div>
      <div className="chips">{t.chips.map((c) => <button key={c} className="chip" onClick={() => ask(c)}>{c}</button>)}</div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} maxLength={300} placeholder={t.placeholder} aria-label={t.title} autoComplete="off" />
        <button className="btn" disabled={busy}>{t.ask}</button>
      </form>
    </section>
  );
}
