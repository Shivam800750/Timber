"""What Timber holds about a customer, why, and for how long. One table drives the privacy notice, the erasure
plan, the purge, and the evidence pack, so they can't drift apart.

Legal basis in brief (checked December 2026; not legal advice):
  DPDP Act 2023      s6 consent and withdrawal, s7(a) legitimate use, s8(7) erase when the purpose is served
                     unless another law requires keeping it, s11 access, s12 correction and erasure, s13 grievances,
                     s14 nomination, s17(1)(c) exemption for preventing and investigating offences.
  DPDP Rules 2025    notified 14 Nov 2025; rights and most duties apply from 14 May 2027; grievances answered
                     within 90 days; processing logs kept at least one year.
  PMLA 2002 s12      transaction records 5 years from the transaction (s12(3)); identity records, account files
                     and business correspondence 5 years after the relationship ends (s12(4)).
"""
NOTICE_VERSION = "2026-12-01"
RESPONSE_DAYS = 90  # the outer limit in the DPDP Rules; a real bank would publish a shorter promise
KEEP_YEARS = 5      # PMLA s12(3) and s12(4)
LOG_DAYS = 365      # DPDP Rules: processing logs kept at least one year

# keep: "now"         erased as soon as the erasure request is carried out
#       "closure"     kept, locked away, for KEEP_YEARS after the account closes, then erased
#       "transaction" kept for KEEP_YEARS from each transaction's own date
#       "log"         kept LOG_DAYS from each entry
CATEGORIES = [
    {"key": "sign_in", "what": "Your password (stored scrambled), Google link and active sessions",
     "why": "To let you sign in", "keep": "now",
     "basis": "Only needed while you use the account"},
    {"key": "identity", "what": "Your name and email address",
     "why": "To identify you and contact you about your account", "keep": "closure",
     "basis": "Identity records: PMLA s12(1)(e) and s12(4)"},
    {"key": "applications", "what": "Loan applications, the decisions and the reasons given",
     "why": "To decide your application and answer any complaint about it", "keep": "closure",
     "basis": "Account files: PMLA s12(1)(e) and s12(4)"},
    {"key": "documents", "what": "Payslips and bank statements you uploaded, and the figures read from them",
     "why": "To check the income and payments you told us about", "keep": "closure",
     "basis": "Account files: PMLA s12(1)(e) and s12(4)"},
    {"key": "transactions", "what": "Your transactions",
     "why": "To run your account", "keep": "transaction",
     "basis": "Transaction records: PMLA s12(1)(a) and s12(3)"},
    {"key": "complaints", "what": "Complaints and requests you raised, and our replies",
     "why": "To resolve them", "keep": "closure",
     "basis": "Business correspondence: PMLA s12(1)(e) and s12(4)"},
    {"key": "chat", "what": "Questions you asked the assistant and its answers",
     "why": "To answer you, and to check the assistant answers correctly", "keep": "now",
     "basis": "No law requires us to keep them (DPDP s8(7))"},
    {"key": "nominee", "what": "The person you nominated", "why": "So they can act for you if you can't",
     "keep": "now", "basis": "Only needed while you have an account (DPDP s14)"},
    {"key": "consents", "what": "What you agreed to and when", "why": "To respect your choices", "keep": "closure",
     "basis": "We must be able to prove consent (DPDP s6(10))"},
    {"key": "logs", "what": "A record of actions on your account, such as sign-ins and requests",
     "why": "Security and accountability", "keep": "log",
     "basis": "DPDP Rules 2025: processing logs kept at least one year"},
]

PURPOSES = {
    "ai_wording": {
        "basis": "consent", "default": False,
        "title": "Let an outside AI service reword the assistant’s answers",
        "detail": "When you ask a policy question, your question and the matching policy text are sent to Anthropic, an "
                  "AI provider outside India, to write a plainer answer. Your account details are never sent. "
                  "Without this, you get our policy wording exactly as written.",
    },
    "email_updates": {
        "basis": "legitimate_use", "default": True,
        "title": "Email me when my application or complaint changes",
        "detail": "You gave us your email for this service, so we send these updates unless you tell us to stop "
                  "(DPDP s7(a)). Emails you ask for, such as a password reset or a reply to a data request, are "
                  "always sent.",
    },
}

SHARED_WITH = [
    {"who": "Google (Gmail)", "what": "Emails we send you", "when": "When email is switched on for this bank"},
    {"who": "Anthropic", "what": "Your policy question and our policy text, never your account details",
     "when": "Only if you agree to AI rewording"},
]

RIGHTS = [
    "See what we hold and download a copy (DPDP s11)",
    "Correct your details, or ask us to (DPDP s12)",
    "Erase your account, apart from what the law makes us keep, and only for as long as it does (DPDP s12)",
    "Withdraw consent as easily as you gave it (DPDP s6(4))",
    "Nominate someone to act for you (DPDP s14)",
    "Complain to us, and then to the Data Protection Board of India (DPDP s13)",
]

EXCLUDED = ("Some information is left out where the law requires it, for example anything shared with agencies "
            "that prevent or investigate offences (DPDP s11(2)).")
