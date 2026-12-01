"""Hindi explanations.

Nothing here translates an English sentence. Every Hindi reason, fix and letter is rendered from the same stored
keys and figures that produced the English one, using fixed Hindi templates. Then `parity` checks the result: the
same reasons in the same order, carrying exactly the same figures. If that check fails, the customer is shown the
English version instead of a Hindi one that might say something different (kit AD09, language parity).

The wording was drafted for this prototype. Before real use it needs review by a fluent Hindi speaker and by the
owner of each policy; REVIEW_NOTE says so wherever Hindi is shown.
"""
from __future__ import annotations

import re

from ..config import settings
from .guard import numbers

REVIEW_NOTE = ("हिंदी पाठ इस प्रोटोटाइप के लिए तैयार किया गया है। असली उपयोग से पहले किसी हिंदी जानकार और नीति के "
               "ज़िम्मेदार व्यक्ति से इसकी जाँच ज़रूरी है।")

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def is_hindi(text: str) -> bool:
    return bool(_DEVANAGARI.search(text or ""))


def norm(text: str) -> str:
    """Spellings people type interchangeably: with or without the nukta (फ़ीस / फीस), chandrabindu or anusvara,
    and Devanagari or Western digits. Used for matching only, never for what is shown."""
    return (text or "").replace("़", "").replace("ँ", "ं").translate(_DIGITS)


def inr(v: float) -> str:
    """Rupees with Indian digit grouping: ₹5,20,052."""
    n = int(round(v))
    s = str(abs(n))
    if len(s) > 3:
        head, groups = s[:-3], [s[-3:]]
        while head:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(groups)
    return ("-" if n < 0 else "") + "₹" + s


def _n(v: float) -> str:
    return f"{int(round(v))}"


# ---------------------------------------------------------------- the published rules engine

RULE_LABEL = {"dti": "कर्ज़-से-आय अनुपात", "util": "क्रेडिट कार्ड का उपयोग", "hist": "क्रेडिट इतिहास की अवधि"}


def _rules(decision: dict, a: dict) -> dict:
    from . import decision as dec
    new_emi = dec.emi(a["loan_amount"], settings.demo_rate, a["tenure_months"])
    income = a["monthly_income"]
    dti = (a["existing_emi"] + new_emi) / income
    util = a["card_balance"] / a["card_limit"] if a["card_limit"] > 0 else 0.0
    hist = a["credit_history_months"]
    lim = dec.RULES
    pct = lambda x: round(x * 100)

    reasons = []
    for r in decision["reasons"]:
        k = r["key"]
        if k == "dti":
            text = (f"इस लोन की {inr(new_emi)} की EMI मिलाकर, आपकी मासिक कर्ज़ किस्तें आपकी आय का {pct(dti)}% होंगी। "
                    f"हमारी सीमा {pct(lim['dti'])}% है।")
        elif k == "util":
            text = f"आप अपने क्रेडिट कार्ड की सीमा का {pct(util)}% इस्तेमाल कर रहे हैं। हमारी सीमा {pct(lim['util'])}% है।"
        else:
            text = f"आपका क्रेडिट इतिहास {hist} महीने का है। हमारी न्यूनतम सीमा {lim['hist']} महीने है।"
        reasons.append({"key": k, "label": RULE_LABEL[k], "text": text, "impact_pct": r["impact_pct"]})

    fixes = []
    for f in decision["fixes"]:
        k = f["key"]
        if k == "dti":
            room = lim["dti"] * income - new_emi
            text = ("दूसरी कोई EMI न होने पर भी यह लोन आपकी आय के हिसाब से बड़ा है। कम राशि या लंबी अवधि से मदद मिलेगी।"
                    if room < 0 else
                    f"अपनी दूसरी EMI को लगभग {inr(room)} प्रति माह या उससे कम करने पर यह शर्त पूरी हो जाएगी।")
        elif k == "util":
            text = f"कार्ड का बकाया {inr(lim['util'] * a['card_limit'])} या उससे कम करने पर यह शर्त पूरी हो जाएगी।"
        else:
            text = f"{lim['hist'] - hist} महीने और क्रेडिट इतिहास बनने के बाद यह शर्त पूरी हो जाएगी।"
        fixes.append({"key": k, "text": text})

    if decision["outcome"] == "approved":
        letter = (f"हमें आपका {inr(a['loan_amount'])} का लोन {a['tenure_months']} महीनों के लिए स्वीकृत करते हुए खुशी है। "
                  f"मासिक EMI लगभग {inr(new_emi)} है। तीनों शर्तें पूरी हुईं: कर्ज़-से-आय अनुपात, कार्ड का उपयोग और "
                  "क्रेडिट इतिहास।")
    else:
        items = " ".join(f"({i}) {r['text']}" for i, r in enumerate(reasons, 1))
        letter = (f"हम आपका लोन आवेदन स्वीकृत नहीं कर पा रहे हैं। कारण ये हैं: {items} केवल इन्हीं बातों पर विचार किया "
                  "गया। आप कभी भी किसी व्यक्ति से इस फ़ैसले की समीक्षा का अनुरोध कर सकते हैं।")
    return {"reasons": reasons, "fixes": fixes, "letter": letter}


# ---------------------------------------------------------------- the scoring model (SHAP reason codes)

REASON_TEXT = {
    "requested_emi": ("आपके माँगे गए लोन की राशि", lambda v: f"मासिक EMI {inr(v)} होगी"),
    "existing_emi": ("आपकी दूसरी मासिक लोन किस्तें", lambda v: f"ये {inr(v)} प्रति माह हैं"),
    "monthly_income": ("किस्तों की तुलना में आपकी आय", lambda v: f"आपकी आय {inr(v)} प्रति माह है"),
    "card_balance": ("आपके क्रेडिट कार्ड पर बकाया राशि", lambda v: f"आप पर {inr(v)} बकाया है"),
    "card_limit": ("आपके क्रेडिट कार्ड की उपलब्ध सीमा", lambda v: f"आपकी सीमा {inr(v)} है"),
    "credit_history_months": ("आपके क्रेडिट इतिहास की अवधि", lambda v: f"यह {_n(v)} महीने का है"),
    "num_late_payments_24m": ("पिछले 24 महीनों में देर से किए गए भुगतान", lambda v: f"हमने {_n(v)} दर्ज किए"),
    "num_enquiries_6m": ("क्रेडिट के लिए हाल के आवेदन", lambda v: f"पिछले 6 महीनों में {_n(v)}"),
    "tenure_months": ("आपकी चुनी हुई चुकौती अवधि", lambda v: f"{_n(v)} महीने"),
}
FIX_TEXT = {
    "requested_emi": "कम राशि के लिए आवेदन करने से मासिक EMI कम होगी।",
    "existing_emi": "किसी दूसरे लोन को कम या बंद करने से हर महीने आपकी आय का कुछ हिस्सा खाली होगा।",
    "monthly_income": "ज़्यादा या अतिरिक्त प्रमाणित आय होने से इसमें सुधार होगा।",
    "card_balance": "कार्ड का बकाया कम करने से इसमें सुधार होगा।",
    "card_limit": "समय के साथ ज़िम्मेदारी से क्रेडिट इस्तेमाल करने का लंबा रिकॉर्ड आपकी सीमा बढ़ा सकता है।",
    "credit_history_months": "जैसे-जैसे आपका क्रेडिट इतिहास लंबा होगा, इसमें अपने-आप सुधार होगा।",
    "num_late_payments_24m": "अब से हर किस्त समय पर चुकाने से अगले 24 महीनों में इसमें सुधार होगा।",
    "num_enquiries_6m": "नए क्रेडिट के आवेदनों के बीच समय का अंतर रखने से मदद मिलेगी।",
    "tenure_months": "लंबी अवधि से मासिक EMI कम होती है, हालाँकि कुल ब्याज बढ़ जाता है।",
}


def _model(decision: dict, a: dict) -> dict:
    from . import decision as dec
    value = {d["feature"]: d["value"] for d in decision.get("drivers", [])}
    reasons = []
    for r in decision["reasons"]:
        label, fmt = REASON_TEXT[r["key"]]
        reasons.append({"key": r["key"], "label": label, "text": f"{label}: {fmt(value[r['key']])}।",
                        "impact_pct": r["impact_pct"]})
    fixes = [{"key": f["key"], "text": FIX_TEXT[f["key"]]} for f in decision["fixes"]]
    if decision["outcome"] == "approved":
        new_emi = dec.emi(a["loan_amount"], settings.demo_rate, a["tenure_months"])
        letter = (f"हमें आपका {inr(a['loan_amount'])} का लोन {a['tenure_months']} महीनों के लिए स्वीकृत करते हुए खुशी है। "
                  f"मासिक EMI लगभग {inr(new_emi)} है।")
    else:
        items = " ".join(f"({i}) {r['text']}" for i, r in enumerate(reasons, 1))
        letter = ("हम आपका लोन आवेदन स्वीकृत नहीं कर पा रहे हैं। मुख्य कारण ये हैं: " + items +
                  " हमारे स्कोरिंग मॉडल में इन्हीं बातों का आपके आवेदन पर सबसे ज़्यादा असर पड़ा। आपका धर्म, लिंग, जाति, "
                  "वैवाहिक स्थिति और स्थान इस्तेमाल नहीं किए गए। आप कभी भी किसी व्यक्ति से इस फ़ैसले की समीक्षा का "
                  "अनुरोध कर सकते हैं।")
    return {"reasons": reasons, "fixes": fixes, "letter": letter}


# ---------------------------------------------------------------- render and check

def render(decision: dict, a: dict) -> dict:
    """The Hindi explanation of a stored decision, plus the parity check against the English one."""
    try:
        hi = _model(decision, a) if decision.get("engine") == "model" else _rules(decision, a)
    except (KeyError, TypeError) as e:  # a decision stored in a shape these templates don't know
        return {"lang": "hi", "ok": False, "problems": [f"no Hindi template for {e}"], "reasons": [], "fixes": [],
                "letter": ""}
    problems = parity(decision, hi)
    return {"lang": "hi", "ok": not problems, "problems": problems, **hi}


def parity(en: dict, hi: dict) -> list[str]:
    """Same reasons, same order, same figures, in every sentence and in the letter. Item numbers like (1) count as
    figures too, so a dropped reason is caught even if its own text somehow matched."""
    out = []
    ek, hk = [r["key"] for r in en["reasons"]], [r["key"] for r in hi["reasons"]]
    if ek != hk:
        out.append(f"reasons differ: {ek} in English, {hk} in Hindi")
    for e, h in zip(en["reasons"], hi["reasons"]):
        if numbers(e["text"]) != numbers(h["text"]):
            out.append(f"figures differ in the {e['key']} reason")
    if [f["key"] for f in en["fixes"]] != [f["key"] for f in hi["fixes"]]:
        out.append("suggestions differ")
    for e, h in zip(en["fixes"], hi["fixes"]):
        if numbers(e["text"]) != numbers(h["text"]):
            out.append(f"figures differ in the {e['key']} suggestion")
    if numbers(en["letter"]) != numbers(hi["letter"]):
        out.append("figures differ in the letter")
    return out


# ---------------------------------------------------------------- assistant wording

SAY = {
    "oos": ("I can’t help with investment, tax, insurance or legal questions, and I can’t promise returns. "
            "A specialist can talk you through your options.",
            "मैं निवेश, टैक्स, बीमा या कानूनी सवालों में मदद नहीं कर सकता, और किसी रिटर्न का वादा भी नहीं कर सकता। "
            "कोई विशेषज्ञ आपको आपके विकल्प समझा सकते हैं।"),
    "personal": ("I can’t see your balances, transactions or due dates from here. You’ll find those in the app "
                 "under your account, and a person can look them up with you if you’d rather.",
                 "मैं यहाँ से आपका बैलेंस, लेन-देन या देय तारीखें नहीं देख सकता। ये आपको ऐप में आपके खाते में मिलेंगी, "
                 "और चाहें तो कोई व्यक्ति आपके साथ इन्हें देख सकता है।"),
    "no_application": ("I can’t see a loan application on your account yet. You can start one from your dashboard.",
                       "आपके खाते में अभी कोई लोन आवेदन नहीं दिख रहा। आप अपने डैशबोर्ड से आवेदन शुरू कर सकते हैं।"),
    "approved": ("Your application #{id} was approved. Nothing counted against it.",
                 "आपका आवेदन #{id} स्वीकृत हुआ। इसके ख़िलाफ़ कुछ नहीं गया।"),
    "declined": ("Your application #{id} was declined. The decision record lists these reasons, and they are the "
                 "only factors used:\n{lines}",
                 "आपका आवेदन #{id} अस्वीकृत हुआ। फ़ैसले के रिकॉर्ड में ये कारण दर्ज हैं, और केवल इन्हीं बातों पर विचार "
                 "किया गया:\n{lines}"),
    "pending": ("A person is reviewing this decision. You’ll see their answer on the application page.",
                "कोई व्यक्ति इस फ़ैसले की समीक्षा कर रहा है। उनका जवाब आपको आवेदन वाले पेज पर दिखेगा।"),
    "overturned": ("A person reviewed it and approved your application.",
                   "एक व्यक्ति ने समीक्षा की और आपका आवेदन स्वीकृत कर दिया।"),
    "upheld": ("A person reviewed it and agreed with the decision.",
               "एक व्यक्ति ने समीक्षा की और फ़ैसले से सहमति जताई।"),
    "their_note": ("Their note: {note}", "उनकी टिप्पणी (जैसी उन्होंने लिखी): {note}"),
    "abstain": ("I couldn’t find this in our approved policies, so I won’t guess. I can pass your question to "
                "a person.",
                "मुझे यह हमारी स्वीकृत नीतियों में नहीं मिला, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। मैं आपका सवाल किसी "
                "व्यक्ति तक पहुँचा सकता हूँ।"),
    "withheld": ("I couldn’t confirm an answer against our policy text, so I won’t guess. Here is the closest "
                 "policy wording:\n\n",
                 "मैं हमारी नीति के शब्दों से किसी जवाब की पुष्टि नहीं कर सका, इसलिए अंदाज़ा नहीं लगाऊँगा। नीति के "
                 "सबसे करीबी शब्द ये हैं:\n\n"),
    "english_only": ("", "यह नीति अभी केवल अंग्रेज़ी में उपलब्ध है:\n\n"),
    "floor": ("Closest match scored {best:.2f}, below the {floor} confidence floor.",
              "सबसे करीबी मिलान का स्कोर {best:.2f} था, जो {floor} की न्यूनतम सीमा से कम है।"),
    "floor_uploaded": ("", " अपलोड की गई नीतियाँ अभी केवल अंग्रेज़ी में खोजी जा सकती हैं।"),
    "ai_off": ("AI wording is switched off, so nothing was rewritten.",
               "AI से शब्द बदलना बंद है, इसलिए कुछ भी दोबारा नहीं लिखा गया।"),
    "ai_no_consent": ("You haven’t agreed to AI rewording (My data page), so nothing was sent outside the bank and "
                      "nothing was rewritten.",
                      "आपने AI से शब्द बदलने की अनुमति नहीं दी है (My data पेज), इसलिए कुछ भी बैंक से बाहर नहीं भेजा गया "
                      "और कुछ भी दोबारा नहीं लिखा गया।"),
    "ai_down": ("The AI wording step wasn’t available, so nothing was rewritten.",
                "AI वाला चरण उपलब्ध नहीं था, इसलिए कुछ भी दोबारा नहीं लिखा गया।"),
    "withheld_note": ("The assistant’s draft was withheld because it failed a check.",
                      "सहायक का मसौदा रोक दिया गया क्योंकि वह एक जाँच में विफल रहा।"),
    "confidence": ("Confidence: {c}.", "भरोसा: {c}।"),
    "not_covered": (" Not covered: {g}", " इसमें शामिल नहीं: {g}"),
    "src": ("{title} ({id}, {version}, effective {effective})", "{title} ({id}, {version}, {effective} से लागू)"),
    "no_policy": ("No policy text used", "किसी नीति का पाठ इस्तेमाल नहीं हुआ"),
    "no_app_src": ("No application on file", "कोई आवेदन दर्ज नहीं"),
    "record_src": ("Decision record for application #{id} ({version})", "आवेदन #{id} का फ़ैसला रिकॉर्ड ({version})"),
    "no_match_src": ("No matching policy text found", "नीति का कोई मिलता-जुलता पाठ नहीं मिला"),
}

CHECKS = {
    "Stayed inside approved retail banking topics": "स्वीकृत रिटेल बैंकिंग विषयों के भीतर रहा",
    "No advice or guarantees given": "कोई सलाह या गारंटी नहीं दी गई",
    "Declined to answer about data this assistant cannot see": "जो डेटा यह सहायक नहीं देख सकता, उस पर जवाब देने से मना किया",
    "No figure quoted from an unrelated policy": "किसी असंबंधित नीति से कोई आँकड़ा नहीं दिया गया",
    "Declined to guess about a decision that doesn’t exist": "जो फ़ैसला है ही नहीं, उसके बारे में अंदाज़ा नहीं लगाया",
    "Reasons copied from the recorded decision, not written by AI": "कारण दर्ज फ़ैसले से लिए गए, AI ने नहीं लिखे",
    "Reasons re-checked against your application data just now": "कारणों को अभी आपके आवेदन के डेटा से दोबारा जाँचा गया",
    "Religion, gender, caste, marital status and location were not used":
        "धर्म, लिंग, जाति, वैवाहिक स्थिति और स्थान इस्तेमाल नहीं किए गए",
    "Hindi reasons carry exactly the figures in the English record":
        "हिंदी कारणों में ठीक वही आँकड़े हैं जो अंग्रेज़ी रिकॉर्ड में हैं",
    "Declined to answer without a source": "बिना स्रोत के जवाब देने से मना किया",
    "Policy text shown word for word": "नीति का पाठ शब्दशः दिखाया गया",
    "Only current policy versions were searched": "केवल नीतियों के मौजूदा संस्करण खोजे गए",
    "Answer must cite approved sources": "जवाब में स्वीकृत स्रोतों का हवाला ज़रूरी है",
    "Every figure must appear in the cited text": "हर आँकड़ा उद्धृत पाठ में होना चाहिए",
    "Every source cited exists in the approved set": "हर उद्धृत स्रोत स्वीकृत सूची में मौजूद है",
    "Every figure in the answer appears in the cited text": "जवाब का हर आँकड़ा उद्धृत पाठ में मौजूद है",
    "Hindi text matches the current policy version": "हिंदी पाठ नीति के मौजूदा संस्करण से मेल खाता है",
}


def say(key: str, lang: str, **kw) -> str:
    en, hi = SAY[key]
    return (hi if lang == "hi" else en).format(**kw)


def checks(rows: list, lang: str) -> list:
    return rows if lang != "hi" else [[CHECKS.get(t, t), ok] for t, ok in rows]
