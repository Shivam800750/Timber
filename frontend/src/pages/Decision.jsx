import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, inr } from "../api.js";
import { DocumentCard, Evidence } from "../components/Docs.jsx";
import { LangToggle, useLang } from "../lang.jsx";

const T = {
  en: {
    app: "Application", reviewing: "Being reviewed", approved: "Approved", declined: "Declined",
    pending: {
      borderline: "This was a close decision, so a person is reviewing it before it’s final. You don’t need to do anything.",
      document_mismatch: "Your documents and your answers don’t quite match, so a person is checking before this decision is final.",
      document_flagged: "A person needs to check one of your documents before this decision is final.",
      other: "A person is reviewing this decision. Their answer and reasons will appear here.",
    },
    overturned: "A person reviewed this decision and approved your application.",
    upheld: "A person reviewed this decision and agreed with it.", noteAsWritten: "",
    terms: (a, d) => `${inr(a.loan_amount)} over ${a.tenure_months} months. Monthly EMI ${inr(d.emi)}.`,
    provisional: "Provisional until the check is finished:", counted: "How much each reason counted",
    help: "What could help", docs: "Your documents", ask: "Ask about this decision", review: "Ask a person to review this",
    how: "How this decision was made", by: "Decided by", model: "Scoring model", rules: "Published rules",
    version: "Version", risk: "Assessed risk", limit: "Our limit", protected: "Protected attributes used", none: "None",
    modelNote: "A scoring model assessed the chance of repayment difficulty. The reasons above are the factors that moved that score the most, taken straight from the model. No AI wrote them, and the same application always gives the same reasons.",
    rulesNote: "Published rules decided this. The reasons above are exactly the checks that were not met.",
    never: "Your religion, gender, caste, marital status and location were never collected and are not used. You can ask for a human review of any decision.",
  },
  hi: {
    app: "आवेदन", reviewing: "समीक्षा जारी", approved: "स्वीकृत", declined: "अस्वीकृत",
    pending: {
      borderline: "यह फ़ैसला बहुत करीबी था, इसलिए अंतिम होने से पहले कोई व्यक्ति इसकी समीक्षा कर रहा है। आपको कुछ करने की ज़रूरत नहीं है।",
      document_mismatch: "आपके दस्तावेज़ और आपके जवाब पूरी तरह मेल नहीं खाते, इसलिए फ़ैसला अंतिम होने से पहले कोई व्यक्ति जाँच कर रहा है।",
      document_flagged: "फ़ैसला अंतिम होने से पहले किसी व्यक्ति को आपके एक दस्तावेज़ की जाँच करनी है।",
      other: "कोई व्यक्ति इस फ़ैसले की समीक्षा कर रहा है। उनका जवाब और कारण यहाँ दिखेंगे।",
    },
    overturned: "एक व्यक्ति ने इस फ़ैसले की समीक्षा की और आपका आवेदन स्वीकृत कर दिया।",
    upheld: "एक व्यक्ति ने इस फ़ैसले की समीक्षा की और इससे सहमति जताई।",
    noteAsWritten: "समीक्षक की टिप्पणी, जैसी उन्होंने लिखी:",
    terms: (a, d) => `${inr(a.loan_amount)}, ${a.tenure_months} महीनों के लिए। मासिक EMI ${inr(d.emi)}।`,
    provisional: "जाँच पूरी होने तक यह अस्थायी है:", counted: "हर कारण का कितना असर पड़ा",
    help: "क्या मदद कर सकता है", docs: "आपके दस्तावेज़", ask: "इस फ़ैसले के बारे में पूछें",
    review: "किसी व्यक्ति से समीक्षा करवाएँ",
    how: "यह फ़ैसला कैसे हुआ", by: "किसने तय किया", model: "स्कोरिंग मॉडल", rules: "प्रकाशित नियम",
    version: "संस्करण", risk: "आकलित जोखिम", limit: "हमारी सीमा", protected: "संरक्षित विशेषताओं का उपयोग", none: "कोई नहीं",
    modelNote: "एक स्कोरिंग मॉडल ने आकलन किया कि लोन चुकाने में मुश्किल की कितनी संभावना है। ऊपर दिए कारण वे बातें हैं जिनका इस स्कोर पर सबसे ज़्यादा असर पड़ा, सीधे मॉडल से लिए गए। इन्हें किसी AI ने नहीं लिखा, और एक ही आवेदन पर हमेशा वही कारण मिलते हैं।",
    rulesNote: "यह फ़ैसला प्रकाशित नियमों से हुआ। ऊपर दिए कारण ठीक वही शर्तें हैं जो पूरी नहीं हुईं।",
    never: "आपका धर्म, लिंग, जाति, वैवाहिक स्थिति और स्थान न कभी लिए गए और न इस्तेमाल हुए। आप किसी भी फ़ैसले की समीक्षा किसी व्यक्ति से करवा सकते हैं।",
    faithful: "यह हिंदी पाठ अनुवाद नहीं है: यह आपके फ़ैसले के रिकॉर्ड से बना है, और जाँचा गया है कि इसमें वही कारण और ठीक वही आँकड़े हैं जो अंग्रेज़ी में हैं।",
  },
};

export default function Decision() {
  const { id } = useParams();
  const [a, setA] = useState(null);
  const [err, setErr] = useState("");
  const [reqErr, setReqErr] = useState("");
  const [lang, setLang] = useLang();
  const [hi, setHi] = useState(null);
  useEffect(() => { api.application(id).then(setA).catch((e) => setErr(e.message)); }, [id]);
  useEffect(() => {
    if (lang === "hi" && !hi) api.explainHindi(id).then(setHi).catch(() => setHi({ ok: false }));
  }, [lang, id]);
  if (err) return <p className="err" role="alert">{err}</p>;
  if (!a) return <p>Loading…</p>;

  const d = a.decision;
  const showHi = lang === "hi" && hi?.ok;
  const t = T[showHi ? "hi" : "en"];
  const words = showHi ? { letter: hi.letter, reasons: hi.reasons, fixes: hi.fixes }
                       : { letter: d.letter, reasons: d.reasons, fixes: d.fixes };
  const declined = d.outcome !== "approved";
  const final = a.final_outcome || a.outcome;
  const review = async () => {
    setReqErr("");
    try { setA(await api.requestReview(a.id)); } catch (e) { setReqErr(e.message); }
  };
  return (
    <div className="grid2" lang={showHi ? "hi" : "en"}>
      <section className="card">
        <div className="row between" style={{ marginBottom: ".4rem" }}>
          <LangToggle lang={lang} setLang={setLang} />
        </div>
        {lang === "hi" && hi && !hi.ok && (
          <p className="note" role="status" lang="hi">हिंदी संस्करण की जाँच में अंग्रेज़ी रिकॉर्ड से फ़र्क मिला, इसलिए यह
            पेज अंग्रेज़ी में दिखाया जा रहा है। <span lang="en">The Hindi version didn’t match the English record, so
            this page is shown in English.</span></p>)}
        <h1>{t.app} #{a.id} {a.review_status === "pending"
          ? <span className="pill">{t.reviewing}</span>
          : <span className={`pill ${final}`}>{final === "approved" ? t.approved : t.declined}</span>}</h1>
        {a.review_status === "pending" && (
          <p className="note" role="status">{t.pending[a.review_reason] || t.pending.other}</p>)}
        {a.review && (
          <div className={`rule ${a.review.outcome_after === "approved" ? "y" : "n"}`} role="status">
            {a.review.action === "overturn" ? t.overturned : t.upheld}
            <p style={{ fontWeight: 400, margin: ".4rem 0 0" }}>
              {t.noteAsWritten && <span className="fine">{t.noteAsWritten} </span>}
              <span lang="en">{a.review.note}</span></p>
          </div>)}
        <p className="fine">{t.terms(a, d)}</p>
        {a.review_status === "pending" && <p className="fine">{t.provisional}</p>}
        <p className={`letter${a.review_status === "pending" ? " provisional" : ""}`}>{words.letter}</p>
        {declined && words.reasons.length > 0 && (
          <>
            <h2>{t.counted}</h2>
            {words.reasons.map((r, i) => (
              <div className="f" key={r.key} style={{ "--i": i }}>
                <div className="t"><span>{r.label}</span><span>{r.impact_pct}%</span></div>
                <div className="bar"><i style={{ "--w": `${r.impact_pct}%` }} /></div>
              </div>
            ))}
            <h2>{t.help}</h2>
            <ul>{words.fixes.map((f) => <li key={f.key}>{f.text}</li>)}</ul>
          </>
        )}
        {a.documents?.length > 0 && (
          <div lang="en">
            <h2>{t.docs}</h2>
            <Evidence ev={a.evidence} />
            {a.documents.map((doc) => <DocumentCard key={doc.id} doc={doc} />)}
          </div>)}
        {reqErr && <p className="err" role="alert">{reqErr}</p>}
        <div className="row">
          <Link className="ghost" to="/assistant">{t.ask}</Link>
          {declined && a.review_status === "none" && <button className="ghost" onClick={review}>{t.review}</button>}
        </div>
      </section>
      <section className="card">
        <h2>{t.how}</h2>
        <dl className="dl">
          <div><dt>{t.by}</dt><dd>{d.engine === "model" ? t.model : t.rules}</dd></div>
          <div><dt>{t.version}</dt><dd>{d.model_version}</dd></div>
          {d.probability !== undefined && (<>
            <div><dt>{t.risk}</dt><dd>{(d.probability * 100).toFixed(1)}%</dd></div>
            <div><dt>{t.limit}</dt><dd>{(d.cutoff * 100).toFixed(0)}%</dd></div>
          </>)}
          <div><dt>{t.protected}</dt><dd>{t.none}</dd></div>
        </dl>
        <p className="fine">{d.engine === "model" ? t.modelNote : t.rulesNote}</p>
        <p className="fine">{t.never}</p>
        {showHi && <p className="fine">{t.faithful} {hi.review_note}</p>}
      </section>
    </div>
  );
}
