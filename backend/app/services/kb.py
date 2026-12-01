"""Intent classification for the assistant. The policy documents themselves live in corpus.py."""
import re

# Topics this assistant must never answer on: advice it is not licensed to give, and anything outside banking.
OUT_OF_SCOPE = re.compile(
    r"invest|\bfunds?\b(?!\s+transfer)|\bstocks?\b|share market|\btax|crypto|insurance|legal|lawyer"
    r"|guarantee|waiver|\breturns\b|\d\s*%\s*return|\bsip\b|\bgold\b"
    r"|\bpoem\b|\bjoke\b|\bsong\b|\bstory\b|\brecipe\b|write me", re.I)

# Questions about the person's own account data, which this assistant cannot see. Answering these from policy
# text would be worse than useless: the customer asks for their balance and gets the minimum-balance rule.
# Asking for a value from the account, rather than about a rule. The leading verb is what separates
# "show me my balance" (we cannot answer) from "is there a charge if my balance falls below the minimum"
# (a policy question we can answer), so the verb is required rather than the word "my" alone.
PERSONAL_DATA = re.compile(
    r"\b(what\s*(is|'?s)|show|tell|check|see|view|give)\b[^.?!]{0,30}?\bmy\b[^.?!]{0,25}?"
    r"\b(balance|transactions?|statement|outstanding|dues?|credit score)\b"
    r"|\bhow much (money )?(do|have) i\b"
    r"|\bwhen is my\b[^.?!]{0,25}?\b(payment|emi|due)\b", re.I)

DECISION_INTENT = re.compile(r"reject|declin|denied|not approved|turned down", re.I)


# Hindi. These are matched against hindi.norm(question), so they are written without the nukta (फीस, not फ़ीस) and
# with anusvara for chandrabindu. No \b: Python treats Devanagari vowel signs as non-word characters, so word
# boundaries fall inside words.
HI_OUT_OF_SCOPE = re.compile(
    r"निवेश|इन्वेस्ट|शेयर बाजार|स्टॉक|म्यूचुअल फंड|टैक्स|आयकर|क्रिप्टो|बिटकॉइन|बीमा|इंश्योरेंस|कानूनी|वकील|गारंटी"
    r"|रिटर्न देगा|रिटर्न मिलेगा|सोना खरीद|सोने में|कविता|चुटकुला|गाना|कहानी|रेसिपी")

HI_PERSONAL_DATA = re.compile(
    r"(मेरा|मेरे|मेरी)[^।?!.]{0,25}?(बैलेंस|शेष राशि|लेन-?देन|ट्रांजैक्शन|स्टेटमेंट|बकाया|क्रेडिट स्कोर)\s*(अभी\s*)?"
    r"(कितना|कितनी|कितने|क्या है|बताओ|बताइए|बताएं|दिखाओ|दिखाइए|दिखाएं|भेजो|भेजिए)"
    r"|(मेरी|मेरा)[^।?!.]{0,20}?(EMI|ईएमआई|किस्त)[^।?!.]{0,20}?कब")

HI_DECISION_INTENT = re.compile(r"अस्वीकार|अस्वीकृत|रिजेक्ट|नामंजूर|मंजूर नहीं|स्वीकृत नहीं|मना कर|ठुकरा")
