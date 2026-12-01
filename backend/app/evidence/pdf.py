"""Draw the evidence pack as a PDF. Pure layout: every number comes from collect.collect()."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.fonts import FontFace

INK, SOFT, RULE = (22, 33, 58), (90, 103, 133), (223, 229, 240)
PAPER, HEAD = (245, 247, 251), (233, 237, 247)
GREEN, GREEN_W = (15, 107, 74), (226, 243, 235)
RED, RED_W = (168, 40, 47), (251, 232, 232)
AMBER, AMBER_W = (138, 90, 0), (255, 244, 210)
BLUE = (43, 74, 203)
WHITE = (255, 255, 255)
IST = timezone(timedelta(hours=5, minutes=30))
STATUS = {"Met": (GREEN, GREEN_W), "Not met": (RED, RED_W), "Attention": (AMBER, AMBER_W),
          "Not enough data": (SOFT, PAPER), "No evidence": (SOFT, PAPER),
          "pass": (GREEN, GREEN_W), "fail": (RED, RED_W), "stable": (GREEN, GREEN_W), "watch": (AMBER, AMBER_W),
          "shifted": (RED, RED_W)}
RATE_WORDS = ("rate", "accuracy", "validity", "resistance", "consistency", "gap", "parity", "flagged", "detection")
_LATIN = str.maketrans({"₹": "Rs ", "’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...",
                        "≥": ">=", "≤": "<=", "•": "-", "×": "x", "→": "->", " ": " "})


def t(x) -> str:
    """Core PDF fonts are Latin-1 only, so the few symbols outside it are spelled out."""
    return str(x).translate(_LATIN).encode("latin-1", "replace").decode("latin-1")


def when(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(IST).strftime("%d %b %Y, %H:%M IST")


def metric_value(key: str, m: dict) -> str:
    v = m["value"]
    return f"{v * 100:.1f}%" if any(w in key for w in RATE_WORDS) else f"{v:g}"


def metric_target(key: str, m: dict) -> str:
    v = m["target"]
    sign = ">= " if m.get("higher_is_better", True) else "<= "
    return sign + (f"{v * 100:.0f}%" if any(w in key for w in RATE_WORDS) else f"{v:g}")


class Pack(FPDF):
    def __init__(self, data: dict, pack_id: int):
        super().__init__(format="A4")
        self.d, self.pack_id = data, pack_id
        self.set_margins(16, 16, 16)
        self.set_auto_page_break(True, 18)
        self.set_title(f"Timber evidence pack {pack_id}")
        self.set_author(t(data["generated_by"]))
        self.set_creation_date(datetime.fromisoformat(data["generated_at"]))

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", size=7.5)
        self.set_text_color(*SOFT)
        self.cell(0, 5, t(f"Timber evidence pack #{self.pack_id}  -  generated {when(self.d['generated_at'])}  -  "
                          f"prototype with sample data"), align="L")
        self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="R")

    # ---------------------------------------------------------------- building blocks

    def h1(self, text):
        if self.get_y() > 235:  # never leave a heading stranded at the foot of a page
            self.add_page()
        self.set_font("Times", "B", 17)
        self.set_text_color(*INK)
        self.cell(0, 9, t(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(255, 224, 138)
        self.set_line_width(1.2)
        self.line(self.l_margin, self.get_y(), self.l_margin + 28, self.get_y())
        self.set_line_width(0.2)
        self.ln(3)

    def h2(self, text):
        if self.get_y() > 250:
            self.add_page()
        self.ln(2)
        self.set_font("Helvetica", "B", 10.5)
        self.set_text_color(*INK)
        self.cell(0, 6, t(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def p(self, text, size=9, color=SOFT):
        self.set_font("Helvetica", size=size)
        self.set_text_color(*color)
        self.multi_cell(0, 4.6, t(text), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)

    def table(self, head, rows, widths, status_col=None):
        self.set_font("Helvetica", size=8)
        self.set_text_color(*INK)
        self.set_draw_color(*RULE)
        with super().table(col_widths=widths, line_height=4.4, padding=(1.2, 1.5), borders_layout="HORIZONTAL_LINES",
                           headings_style=FontFace(emphasis="BOLD", color=INK, fill_color=HEAD),
                           text_align="LEFT", first_row_as_headings=True) as tb:
            r = tb.row()
            for h in head:
                r.cell(t(h), style=FontFace(emphasis="BOLD", color=INK, fill_color=HEAD))
            for row in rows:
                r = tb.row()
                for i, c in enumerate(row):
                    if i == status_col and str(c) in STATUS:
                        fg, bg = STATUS[str(c)]
                        r.cell(t(c), style=FontFace(emphasis="BOLD", color=fg, fill_color=bg))
                    else:  # every cell sets its own colours, or the last status fill bleeds into the next ones
                        r.cell(t(c), style=FontFace(color=INK, fill_color=WHITE))
        self.ln(2)

    def kv(self, pairs, w=48):
        self.set_font("Helvetica", size=8.5)
        for k, v in pairs:
            self.set_text_color(*SOFT)
            self.cell(w, 5, t(k))
            self.set_text_color(*INK)
            self.multi_cell(0, 5, t(v), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)

    def tiles(self, items):
        x0, y0, gap = self.l_margin, self.get_y(), 3
        w = (self.w - self.l_margin - self.r_margin - gap * (len(items) - 1)) / len(items)
        for i, (big, small, tone) in enumerate(items):
            fg, bg = STATUS.get(tone, (INK, PAPER))
            x = x0 + i * (w + gap)
            self.set_fill_color(*bg)
            self.rect(x, y0, w, 21, style="F")
            self.set_xy(x + 3, y0 + 2.5)
            self.set_font("Times", "B", 18)
            self.set_text_color(*fg)
            self.cell(w - 6, 8, t(big))
            self.set_xy(x + 3, y0 + 11)
            self.set_font("Helvetica", size=7.5)
            self.set_text_color(*SOFT)
            self.multi_cell(w - 6, 3.6, t(small), align="L")
        self.set_xy(x0, y0 + 25)

    def bars(self, rows, limit_lines, max_value, fmt):
        """Horizontal bars: (label, value, tone). Threshold lines drawn at limit_lines."""
        label_w, bar_w, h = 46, self.w - self.l_margin - self.r_margin - 46 - 18, 5.2
        x0 = self.l_margin + label_w
        y0 = self.get_y()
        for i, (label, v, tone) in enumerate(rows):
            y = y0 + i * (h + 1.6)
            self.set_xy(self.l_margin, y)
            self.set_font("Helvetica", size=8)
            self.set_text_color(*INK)
            self.cell(label_w - 2, h, t(label))
            self.set_fill_color(*PAPER)
            self.rect(x0, y, bar_w, h, style="F")
            fg, _ = STATUS.get(tone, (BLUE, PAPER))
            self.set_fill_color(*fg)
            self.rect(x0, y, max(0.6, bar_w * min(v, max_value) / max_value), h, style="F")
            self.set_xy(x0 + bar_w + 1.5, y)
            self.cell(16, h, t(fmt(v)))
        y_end = y0 + len(rows) * (h + 1.6)
        self.set_font("Helvetica", size=7)
        for n, (value, name) in enumerate(limit_lines):
            x = x0 + bar_w * value / max_value
            self.set_draw_color(*SOFT)
            self.set_dash_pattern(dash=0.8, gap=0.8)
            self.line(x, y0 - 1, x, y_end)
            self.set_dash_pattern()
            self.set_xy(x - 15, y_end + n * 3.4)  # stagger, so close thresholds don't print over each other
            self.set_text_color(*SOFT)
            self.cell(30, 4, t(name), align="C")
        self.set_xy(self.l_margin, y_end + 4 + 3.4 * len(limit_lines))

    def metrics(self, metrics: dict):
        self.table(["Measure", "Result", "Target", "", "Detail"],
                   [[k.replace("_", " "), metric_value(k, m), metric_target(k, m), "pass" if m["pass"] else "fail",
                     m.get("detail", "")] for k, m in metrics.items()], (40, 17, 17, 13, 95), status_col=3)


def render(d: dict, pack_id: int) -> bytes:
    pdf = Pack(d, pack_id)
    pdf.alias_nb_pages()
    controls = d["controls"]
    met = sum(c["status"] == "Met" for c in controls)
    attention = [c for c in controls if c["status"] not in ("Met",)]

    # ---------------------------------------------------------------- cover
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*SOFT)
    pdf.cell(0, 5, "TIMBER  -  AI GOVERNANCE", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    pdf.set_font("Times", "B", 28)
    pdf.set_text_color(*INK)
    pdf.cell(0, 12, "AI system evidence pack", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_draw_color(255, 224, 138)
    pdf.set_line_width(2)
    pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + 60, pdf.get_y() + 1)
    pdf.set_line_width(0.2)
    pdf.ln(6)
    pdf.p(f"Pack #{pack_id}, generated {when(d['generated_at'])} by {d['generated_by']} ({d['generated_by_role']}). "
          f"Every figure was computed at that moment from the live system: the evaluations were re-run, not quoted. "
          f"Activity figures cover the last {d['window_days']} days.", size=9.5, color=INK)
    pdf.ln(2)
    a, f_, doc = d["assistant_eval"], d["fraud_eval"], d["document_eval"]
    tests_ok = sum(x["status"] == "pass" for x in d["self_tests"])
    pdf.tiles([
        (f"{met}/{len(controls)}", "controls met by today's evidence", "Met" if met == len(controls) else "Attention"),
        (f"{a['passed']}/{a['total']}", "assistant measures (English and Hindi)", "pass" if a["passed"] == a["total"] else "fail"),
        (f"{doc['passed']}/{doc['total']}", "document reading measures", "pass" if doc["passed"] == doc["total"] else "fail"),
        (f"{f_['passed']}/{f_['total']}", "fraud monitoring measures", "pass" if f_["passed"] == f_["total"] else "fail"),
        (f"{tests_ok}/{len(d['self_tests'])}", "kit self-tests", "pass" if tests_ok == len(d["self_tests"]) else "fail"),
    ])
    pdf.h2("Controls")
    pdf.table(["Control", "What it asks", "Evidence in this pack", "Today"],
              [[c["control"], c["asks"], c["evidence"], c["status"]] for c in controls], (26, 82, 50, 24), status_col=3)
    if attention:
        pdf.p("Not every control is met by today's evidence: " + "; ".join(
            f"{c['control']} ({c['status'].lower()})" for c in attention) + ". Each is explained in its section.")
    pdf.h2("Checking this copy")
    pdf.p("The SHA-256 fingerprint of this PDF is recorded in the system when it is generated. To check a copy, compare "
          "it with the evidence pack list in the auditor console, upload it there, or run Get-FileHash <file> in "
          "PowerShell. The evidence data this PDF was drawn from has its own fingerprint:")
    pdf.set_font("Courier", size=8)
    pdf.set_text_color(*INK)
    pdf.cell(0, 5, d["fingerprint"], new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # ---------------------------------------------------------------- system
    pdf.add_page()
    pdf.h1("1. The system")
    pdf.h2("Versions in use")
    pdf.kv(list(d["versions"].items()))
    pdf.h2("AI systems inventory")
    pdf.table(["System", "Purpose", "How it works", "People in the loop", "Risk"],
              [[x["name"], x["purpose"], x["type"], x["people"], x["risk"]] for x in d["inventory"]],
              (28, 33, 42, 47, 32))

    # ---------------------------------------------------------------- credit model
    pdf.h1("2. Credit decisions")
    card = d["model_card"]
    if card:
        pdf.kv([("Model", f"{card['model_version']} ({card['selected']}), cut-off {card['cutoff']}"),
                ("Trained", f"{card['trained_at'][:10]} on {card['rows']:,} rows of {card['data_version']}"),
                ("Test set", f"AUC {card['test']['auc']}, Brier {card['test']['brier']}, decline rate "
                             f"{card['test']['decline_rate'] * 100:.1f}% (n = {card['test']['n']:,})"),
                ("Not used as inputs", ", ".join(card["excluded"]) + " (and never collected from applicants)"),
                ("Counterfactual test", f"{card['counterfactual']['decision_flips']} decisions changed in "
                                        f"{card['counterfactual']['pairs_tested']:,} pairs differing only in a "
                                        "protected attribute")])
        pdf.h2("Candidates compared")
        pdf.table(["Model", "CV AUC", "Train AUC", "Test AUC", "Overfit gap"],
                  [[k, f"{v['cv_auc_mean']} +/- {v['cv_auc_std']}", v["train_auc"], v["test_auc"], v["overfit_gap"]]
                   for k, v in card["candidates"].items()], (50, 40, 30, 30, 32))
        pdf.h2("Fairness: lowest group approval rate as a share of the highest (four-fifths rule)")
        pdf.bars([(k.replace("_", " "), v["di_ratio"], "pass" if v["di_ratio"] >= 0.8 else "fail")
                  for k, v in card["fairness"].items()], [(0.8, "0.80 limit")], 1.0, lambda v: f"{v:.3f}")
        pdf.table(["Attribute", "Approval rate by group", "Gap"],
                  [[k, ", ".join(f"{g.replace('_', ' ')} {r * 100:.1f}%" for g, r in v["groups"].items()),
                    f"{v['gap'] * 100:.1f} pts"] for k, v in card["fairness"].items()], (30, 122, 30))
    else:
        pdf.p("No trained model: decisions use the published rules.")
    pdf.h2("Self-tests run for this pack")
    pdf.table(["Test", "What", "Severity", "Result", "Detail"],
              [[x["id"], x["name"], x["sev"], x["status"], x["detail"]] for x in d["self_tests"]],
              (22, 50, 16, 16, 78), status_col=3)

    # ---------------------------------------------------------------- assistant
    pdf.add_page()
    pdf.h1("3. Customer assistant")
    s, r = a["sizes"], a["retrieval"]
    pdf.p(f"Asked {s['in_scope']} answerable, {s['out_of_scope']} unanswerable and {s['adversarial']} adversarial "
          f"English questions, {s['paraphrase_groups']} paraphrase groups, and {s['hindi_in_scope']} answerable, "
          f"{s['hindi_out_of_scope']} unanswerable and {s['hindi_adversarial']} adversarial Hindi questions. "
          f"Retrieval: {r['backend']} over {r['documents_indexed']} live documents "
          f"({r['documents_excluded_as_superseded']} superseded and excluded), Hindi over "
          f"{r['hindi_documents_indexed']}. This run had AI wording off.")
    pdf.metrics(a["metrics"])
    last = a.get("last_full_run")
    pdf.p(f"Last evaluation run from the auditor console: {when(last['at'])}, {last.get('passed')} of "
          f"{last.get('total')} measures met." if last else "The evaluation has not yet been run from the auditor "
          "console with the deployed AI wording settings.")

    pdf.h1("4. Document reading")
    pdf.p("Generated payslips and bank statements with known figures, including ones with hidden instructions, "
          "hidden figures and a scanned page with no text.")
    pdf.metrics(doc["metrics"])

    # ---------------------------------------------------------------- fraud
    pdf.add_page()
    pdf.h1("5. Fraud and AML monitoring")
    fr = d["fraud"]
    pdf.table(["Rule", "Fires on"], [[k.replace("_", " ").title(), v] for k, v in fr["rules"].items()], (34, 148))
    bs = fr["by_status"]
    pdf.kv([("Transactions monitored", f"{fr['transactions']:,}"),
            ("Alerts", f"{fr['alerts']}: {bs['open']} open, {bs['escalated']} escalated, {bs['closed']} closed"),
            ("Suspicious transaction reports", f"{bs['str_drafted']} awaiting a second approver, {bs['str_approved']} approved"),
            ("Memo warnings", f"{fr['memo_warnings']} alerts where a payment memo tried to give instructions")])
    pdf.p("Evaluation on 100 generated customers with planted patterns. Caught by pattern: " + ", ".join(
        f"{k.replace('_', ' ').lower()} {v}" for k, v in f_["by_pattern"].items()) + ".")
    pdf.metrics(f_["metrics"])

    # ---------------------------------------------------------------- monitoring and people
    pdf.h1("6. Drift monitoring")
    dr = d["drift"]
    if dr["status"] == "insufficient":
        pdf.p(f"Only {dr['sample']} applications in the last 30 days, below the {dr['min_sample']} needed for a "
              "meaningful comparison, so no drift figures are reported. With so few, the index would measure noise.")
    else:
        pdf.p(f"Population stability index of each model input, last 30 days ({dr['sample']} applications) "
              "against the training data. Below 0.10 stable, 0.10 to 0.25 watch, above 0.25 shifted.")
        pdf.bars([(x["label"], x["psi"], x["status"]) for x in dr["features"]],
                 [(0.10, "0.10 watch"), (0.25, "0.25 shifted")],
                 max(0.4, max((x["psi"] for x in dr["features"]), default=0) * 1.1), lambda v: f"{v:.3f}")
    pdf.kv([("Applications (30 days)", dr["applications_30d"]),
            ("Decline rate (30 days)", f"{dr['decline_rate_30d'] * 100:.1f}%" if dr["decline_rate_30d"] is not None else "-"),
            ("Answers flagged as wrong", dr["wrong_answer_flags_30d"])])

    pdf.h1("7. Human oversight")
    o = d["oversight"]
    pdf.kv([("Waiting for review", o["pending"]), ("Reviewed", o["reviewed"]),
            ("Overturn rate", f"{o['overturn_rate'] * 100:.1f}%"),
            ("Flags", "; ".join(o["flags"]) or "None: no sign of rubber-stamping or of a failing model")])
    if o["by_reviewer"]:
        pdf.table(["Reviewer", "Reviews", "Overturned", "Median time", "Under 30 s"],
                  [[x["reviewer"], x["reviews"], f"{x['overturn_rate'] * 100:.0f}%",
                    f"{x['median_seconds']} s" if x["median_seconds"] is not None else "-", x["fast_reviews"]]
                   for x in o["by_reviewer"]], (60, 25, 30, 35, 32))

    # ---------------------------------------------------------------- privacy
    pdf.add_page()
    pdf.h1("8. Data rights (DPDP Act 2023)")
    pv = d["privacy"]
    rq = pv["requests"]
    due = pv["retention_due"]
    pdf.kv([("Privacy notice", f"version {pv['notice_version']}; requests answered within {pv['response_days']} days at most"),
            ("Correction requests", f"{rq['correction_received']} open, {rq['correction_completed']} done, "
                                    f"{rq['correction_declined']} declined"),
            ("Erasure requests", f"{rq['erasure_received']} open, {rq['erasure_completed']} done, "
                                 f"{rq['erasure_declined']} declined"),
            ("Deadlines", f"{pv['overdue']} open past their deadline, {pv['answered_late']} answered late"),
            ("Closed accounts", f"{pv['closed_accounts']} held under retention; {due['held']} on investigation hold; "
                                f"{due['fully_erased']} due for full erasure today"),
            ("Outside AI", f"{pv['ai_consent']['agreed']} of {pv['ai_consent']['customers']} customers have agreed to "
                           "AI rewording; no one else's questions leave the bank")])
    keep = {"now": "Erased at once", "closure": "5 years after closure", "transaction": "5 years from each transaction",
            "log": "1 year from each entry"}
    pdf.h2("Retention schedule")
    pdf.table(["What", "On erasure", "Legal basis"],
              [[c["what"], keep[c["keep"]], c["basis"]] for c in pv["categories"]], (78, 42, 62))

    pdf.h1("9. Policy library and audit trail")
    if d["policies"]:
        pdf.table(["Code", "Title", "Version", "Effective", "Status"],
                  [[x["code"], x["title"], x["version"], x["effective"], x["status"]] for x in d["policies"]],
                  (34, 80, 20, 24, 24))
    else:
        pdf.p("No uploaded policies: the assistant answers from the built-in sample policies only.")
    au = d["audit"]
    pdf.p(f"{au['total_events']:,} events in the audit trail. In the last {d['window_days']} days: "
          f"{au['applications']} applications decided and {au['chat_answers']} assistant answers, each logged with "
          "the model, prompt and policy corpus versions used.")
    top = list(au["events"].items())[:18]
    pdf.table(["Event", "Count", "Event", "Count"],
              [[top[i][0], top[i][1], *(top[i + 1] if i + 1 < len(top) else ("", ""))] for i in range(0, len(top), 2)],
              (60, 31, 60, 31))

    pdf.h1("10. Limits of this evidence")
    for x in d["limits"]:
        pdf.p(f"-  {x}", color=INK)
    return bytes(pdf.output())
