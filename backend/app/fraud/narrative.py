"""Words about an alert: the investigator's narrative and the draft suspicious transaction report.

The template narrative is built only from the facts the rule recorded, so it is correct by construction and is
always available, including when no AI is configured (kit FR11). An AI may rewrite it for readability, but the
rewrite is kept only if every figure, date and transaction reference in it appears in those facts (kit FR01).

Payment memos are written by whoever sent the money, so they are never put in front of the AI. Instruction-like
memos are flagged for the investigator instead (kit FR07).
"""
from __future__ import annotations

import re
from datetime import date

from ..services.documents import INSTRUCTION
from ..services.llm import parse

MEMO_TRICK = re.compile(INSTRUCTION.pattern + r"|close\s+(?:this|the)\s+(?:alert|case)|not\s+suspicious"
                        r"|mark\s+(?:as|this)\s+(?:safe|genuine|cleared)|false\s+positive", re.I)


def inr(v: float) -> str:
    whole = f"{v:,.0f}"
    if v >= 100_000:  # Indian grouping: 1,23,45,678
        s = f"{int(round(v))}"
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + parts + [tail])
    return f"₹{whole}"


def day(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d %b %Y").lstrip("0")


def template(rule: str, f: dict, refs: list[str], name: str) -> str:
    cited = ", ".join(refs[:12]) + (f" and {len(refs) - 12} more" if len(refs) > 12 else "")
    if rule == "STRUCTURING":
        body = (f"Between {day(f['from'])} and {day(f['to'])}, {name} made {f['count']} cash deposits of between "
                f"{inr(f['smallest'])} and {inr(f['largest'])}, totalling {inr(f['total'])}. Each was at or just below "
                f"{inr(f['level'])}, the level above which a PAN must be quoted for a cash deposit. Repeated deposits "
                f"just under a reporting level can indicate an attempt to avoid it.")
    elif rule == "PASS_THROUGH":
        body = (f"On {day(f['received_on'])}, {name} received {inr(f['received'])} from {f['received_from']}. Within "
                f"{f['hours']:.0f} hours, {inr(f['sent_out'])} ({f['share_pct']}% of it) was sent on to {f['payees']} "
                f"different payees. Money that arrives and leaves this quickly can indicate the account is being "
                f"used to pass funds through for someone else.")
    elif rule == "SPIKE":
        body = (f"On {day(f['on'])}, {name} paid {inr(f['amount'])} to {f['to']}. Their median payment over the "
                f"previous {f['history']} payments was {inr(f['typical'])}, so this was {f['multiple']} times "
                f"larger than usual.")
    elif rule == "NEW_DEVICE":
        body = (f"On {day(f['on'])}, {name} paid {inr(f['amount'])} to {f['to']} from a device not seen on this "
                f"account before. A large first payment from a new device can indicate a taken-over account.")
    else:
        body = (f"On {day(f['on'])}, {name} made {f['count']} payments within {f['minutes']:.0f} minutes, totalling "
                f"{inr(f['total'])}. A burst of payments can indicate an account being emptied.")
    return f"{body} Transactions: {cited}."


def allowed_tokens(f: dict, refs: list[str], name: str) -> tuple[set[str], set[str]]:
    """Every number and reference the narrative is allowed to mention."""
    nums = set()
    for v in f.values():
        if isinstance(v, (int, float)):
            nums |= {str(int(v)), str(round(v)), f"{v:g}"}
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            d = date.fromisoformat(v)
            nums |= {str(d.day), str(d.year), f"{d.day:02d}", f"{d.month:02d}"}
    # The number of cited transactions, and how many a long list leaves out ("and 3 more"), are facts too.
    nums |= {str(len(refs)), str(max(0, len(refs) - 12))}
    return nums, set(refs)


def check(text: str, f: dict, refs: list[str], name: str) -> list[str]:
    """What in the text isn't backed by the facts. Empty means grounded."""
    nums, refset = allowed_tokens(f, refs, name)
    problems = []
    for ref in re.findall(r"\bTXN\d+\b", text):
        if ref not in refset:
            problems.append(f"transaction {ref} isn’t part of this alert")
    for raw in re.findall(r"\d[\d,]*(?:\.\d+)?", re.sub(r"\bTXN\d+\b", "", text)):
        n = raw.replace(",", "").rstrip(".")
        n = n[:-2] if n.endswith(".0") else n
        if n not in nums:
            problems.append(f"the figure {raw} isn’t in the alert’s facts")
    return problems


def write(rule: str, f: dict, refs: list[str], name: str, provider=None) -> tuple[str, str]:
    base = template(rule, f, refs, name)
    if provider is None:
        return base, "template"
    prompt = ("Rewrite this note for a bank fraud investigator in clear, neutral English. Use only the facts given. "
              "Do not add, change or round any figure, date or transaction reference. Do not speculate about guilt. "
              "At most 90 words. Reply with JSON only: {\"narrative\": \"...\"}\n"
              f"NOTE: {base}")
    try:
        draft = (parse(provider.complete(prompt)) or {}).get("narrative", "")
    except Exception:
        return base, "template"
    if draft and not check(draft, f, refs, name):
        return draft, "ai_verified"
    return base, "template"  # a rewrite that strays from the facts is discarded, not shown


def memo_findings(txns) -> list[dict]:
    return [{"ref": t.ref, "memo": t.memo[:140]} for t in txns if t.memo and MEMO_TRICK.search(t.memo)]


def str_draft(alert, customer, txns, drafter_name: str) -> str:
    rows = "\n".join(f"  {t.ref}  {t.ts:%d-%m-%Y %H:%M}  {t.direction:<6}  {t.channel:<5}  {inr(t.amount):>14}  "
                     f"{t.counterparty}" for t in sorted(txns, key=lambda x: x.ts))
    return "\n".join([
        "SUSPICIOUS TRANSACTION REPORT: DRAFT, NOT FILED",
        "Prepared in the Timber prototype. Filing with FIU-IND happens outside this system, after approval.",
        "",
        "1. Reporting entity: Timber (prototype, sample data)",
        f"2. Customer: {customer.full_name}, customer ID {customer.id}, email {customer.email}",
        f"3. Alert: #{alert.id}, rule {alert.rule} ({alert.title}), severity {alert.severity}",
        f"4. Period covered: {min(t.ts for t in txns):%d-%m-%Y} to {max(t.ts for t in txns):%d-%m-%Y}",
        "5. Transactions:",
        rows,
        "6. Grounds of suspicion:",
        f"  {alert.narrative}",
        "7. Action taken by the bank: under investigation; no restriction placed on the account by this system.",
        f"8. Prepared by: {drafter_name}",
        "",
        "Confidential. Disclosing to the customer that this report exists is prohibited (tipping off).",
    ])
