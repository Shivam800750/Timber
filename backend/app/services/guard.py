import re

_NUM = re.compile(r"[0-9][0-9,]*\.?[0-9]*")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def numbers(text: str) -> set[str]:
    """Every figure in a text, with grouping commas removed, so ₹5,20,052 and ₹520,052 count as the same figure.
    Devanagari digits are read as figures too, so a Hindi answer can't slip an unchecked number past the guard."""
    text = (text or "").translate(_DEVANAGARI_DIGITS)
    return {n.replace(",", "").rstrip(".") for n in _NUM.findall(text)}


def validate(obj: dict | None, hits) -> dict:
    """Citations must exist in the approved set and every figure must appear in the cited text."""
    ids = [h[0] for h in hits]
    cites = [c for c in (obj or {}).get("cites", []) if c in ids] if isinstance((obj or {}).get("cites", []), list) else []
    source_numbers = numbers(" ".join(h[3] for h in hits if h[0] in cites))
    answer = (obj or {}).get("answer", "") or ""
    figures_ok = numbers(answer) <= source_numbers
    answerable = (obj or {}).get("answerable") is True
    return {"ok": bool(answerable and cites and figures_ok), "cites": cites, "cites_ok": bool(cites), "figures_ok": figures_ok, "answerable": answerable}
