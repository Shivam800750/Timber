"""Turn an approved policy PDF into passages the assistant can retrieve and cite by page."""
from __future__ import annotations

import re

from . import documents

MAX_BYTES = 15 * 1024 * 1024
MAX_PAGES = 300
TARGET = 700  # characters per passage: long enough to carry a whole rule, short enough to cite precisely

_SENTENCE = re.compile(r"(?<=[.;:])\s+(?=[A-Z0-9(])")


def _paragraphs(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text)
    if len(blocks) == 1:  # many PDFs have no blank lines; fall back to one line per paragraph
        blocks = text.splitlines()
    return [" ".join(b.split()) for b in blocks if b.strip()]


def _hard_wrap(text: str, target: int) -> list[str]:
    """Last resort for run-on text with no sentence breaks: cut at word boundaries."""
    if len(text) <= target:
        return [text]
    out, buf = [], ""
    for word in text.split():
        if buf and len(buf) + len(word) + 1 > target:
            out.append(buf)
            buf = ""
        buf = f"{buf} {word}".strip()
    return out + ([buf] if buf else [])


def chunk_pages(pages: list[str], target: int = TARGET) -> list[tuple[int, int, str]]:
    """Pack paragraphs into passages of about `target` characters. Passages never cross a page boundary, so a
    citation's page number is always exact."""
    out = []
    for pno, text in enumerate(pages, 1):
        seq, buf = 1, ""
        pieces = []
        for para in _paragraphs(text):
            for sentence in (_SENTENCE.split(para) if len(para) > target else [para]):
                pieces += _hard_wrap(sentence, target)
        for piece in pieces:
            if buf and len(buf) + len(piece) + 1 > target:
                out.append((pno, seq, buf))
                seq, buf = seq + 1, ""
            buf = f"{buf} {piece}".strip()
        if buf:
            out.append((pno, seq, buf))
    return out


def analyse(data: bytes) -> dict:
    r = documents.read_pages(data, max_bytes=MAX_BYTES, max_pages=MAX_PAGES)
    visible = [p["visible"] for p in r["pages"]]
    findings = [{"kind": "hidden_text", "excerpt": h[:140]} for h in r["hidden"]]
    # A PDF that is mostly hidden text must be quarantined with the reason shown, not rejected as "scanned".
    if sum(len(v.strip()) for v in visible) < 50 and not findings and not r["hidden_unlocated"]:
        raise documents.DocumentError("We couldn’t find any text in this PDF. It may be a scanned image; please "
                                      "upload the text version published on the regulator’s or bank’s website.")
    if r["hidden_unlocated"]:
        findings.append({"kind": "hidden_text", "excerpt": "Text drawn invisibly in a font we couldn’t decode"})
    for pno, v in enumerate(visible, 1):
        for line in v.splitlines():
            if documents.INSTRUCTION.search(line):
                findings.append({"kind": "instruction_warning", "excerpt": f"p{pno}: {line.strip()[:140]}"})
    return {"pages": len(r["pages"]), "chunks": chunk_pages(visible), "findings": findings[:20],
            # Hidden text in a document the assistant will quote is never acceptable; a visible instruction-like
            # line may be legitimate wording, so it is shown to the admin as a warning instead.
            "quarantine": any(f["kind"] == "hidden_text" for f in findings)}
