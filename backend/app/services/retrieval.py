"""Retrieval over the approved corpus.

Two backends behind one interface:

  tfidf      character n-gram TF-IDF with cosine similarity. No model downloads, so it runs anywhere, and n-grams
             make it tolerant of typos and word endings. It is lexical, not semantic: it matches on shared
             characters, so it will miss a question that shares no words with the policy.
  embedding  sentence-transformers, used automatically when the package is installed. Genuinely semantic.

Both return a confidence score, and the pipeline abstains below MIN_SCORE rather than answering from a weak match.
Superseded documents are never indexed (kit DAT-03).

Hindi questions (any Devanagari in them) go to a separate character n-gram index over the Hindi versions of the
live policies. The English embedding model doesn't understand Hindi, so this path is always lexical. Common
function words are dropped first, because with a small corpus words like "का" and "है" would otherwise make any
Hindi sentence look a little like every policy.
"""
from __future__ import annotations

import os
import re

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .corpus import CURRENT, DOCS, Doc, live_docs

MIN_SCORE = float(os.getenv("RETRIEVAL_MIN_SCORE", "0.12"))
# Calibrated on the Hindi gold set: every answerable question scored 0.26 or more, every unanswerable one 0.13 or
# less. The floor sits between them, and the evaluation re-checks that on every run.
HI_MIN_SCORE = float(os.getenv("RETRIEVAL_MIN_SCORE_HI", "0.18"))
TOP_K = 3


def _indexable(d: Doc) -> str:
    # Title and topics are repeated so a question phrased as a topic still matches a document whose body
    # happens to use different words.
    return f"{d.title}. {' '.join(d.topics)}. {' '.join(d.topics)}. {d.text}"


class TfidfBackend:
    name = "tfidf-char-3-5"

    def __init__(self, docs: list[Doc]):
        self.docs = docs
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=1)
        self.M = self.vec.fit_transform([_indexable(d) for d in docs])

    def search(self, q: str) -> list[tuple[Doc, float]]:
        sims = cosine_similarity(self.vec.transform([q]), self.M).ravel()
        return [(self.docs[i], float(sims[i])) for i in np.argsort(-sims)]


class EmbeddingBackend:
    def __init__(self, docs: list[Doc], model_name: str):
        from sentence_transformers import SentenceTransformer

        self.docs = docs
        self.name = f"embedding:{model_name}"
        self.model = SentenceTransformer(model_name)
        self.M = self.model.encode([_indexable(d) for d in docs], normalize_embeddings=True)

    def search(self, q: str) -> list[tuple[Doc, float]]:
        v = self.model.encode([q], normalize_embeddings=True)
        sims = (self.M @ v.T).ravel()
        return [(self.docs[i], float(sims[i])) for i in np.argsort(-sims)]


_index = {"key": None, "backend": None}


def _build(docs: list[Doc]):
    if os.getenv("USE_EMBEDDINGS", "auto") != "off":
        try:
            return EmbeddingBackend(docs, os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"))
        except Exception:
            pass  # package missing or model unavailable offline; lexical retrieval is the documented fallback
    return TfidfBackend(docs)


def backend(db=None):
    """The index is rebuilt only when the live corpus changes: publishing or retiring a policy takes effect on
    the very next question, with no restart."""
    docs = live_docs(db)
    key = tuple((d.id, d.version) for d in docs)
    if _index["key"] != key:
        _index["backend"], _index["key"] = _build(docs), key
    return _index["backend"]


def retrieve(question: str, k: int = TOP_K, db=None) -> tuple[list[Doc], float]:
    """Return the documents above the confidence floor, and the best score seen."""
    hits = backend(db).search(question)
    best = hits[0][1] if hits else 0.0
    return [d for d, s in hits[:k] if s >= MIN_SCORE], best


# ---------------------------------------------------------------- Hindi

HI_STOP = set("""का की के को में से पर है हैं था थी थे हो होता होती होते होगा होगी होंगे हुआ हुई हुए और या तो भी
ही क्या कैसे कब कहाँ कहां कौन कौनसा कितना कितनी कितने मैं मुझे मेरा मेरी मेरे हम हमें हमारा आप आपका आपकी आपके
यह ये वह वे इस उस इसे उसे इन उन एक लिए कर करना करें करूँ करूं करते करता करती सकता सकती सकते सकें चाहिए अगर
जब तब अब नहीं ना न जाए जाता जाती जाते जा रहा रही रहे दो दें दीजिए बताओ बताइए बताएं बताएँ""".split())


def _hi_prep(text: str) -> str:
    from .hindi import norm
    words = re.findall(r"[\w\u0900-\u097F%.-]+", norm(text).lower())
    return " ".join(w for w in words if w not in HI_STOP_NORM)


class HindiBackend(TfidfBackend):
    name = "tfidf-char-3-5-hi"

    def __init__(self, docs: list[Doc]):
        self.docs = docs
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=1)
        self.M = self.vec.fit_transform([_hi_prep(_indexable(d)) for d in docs])

    def search(self, q: str) -> list[tuple[Doc, float]]:
        return super().search(_hi_prep(q))


_hi_index = {"key": None, "backend": None}


def hindi_docs(db=None) -> list[Doc]:
    """Hindi texts of the live policies, only where the translation matches the live version."""
    from .corpus_hi import for_doc
    return [h for h in (for_doc(d) for d in live_docs(db)) if h]


def retrieve_hi(question: str, k: int = TOP_K, db=None) -> tuple[list[Doc], float]:
    docs = hindi_docs(db)
    if not docs:
        return [], 0.0
    key = tuple((d.id, d.version) for d in docs)
    if _hi_index["key"] != key:
        _hi_index["backend"], _hi_index["key"] = HindiBackend(docs), key
    hits = _hi_index["backend"].search(question)
    best = hits[0][1] if hits else 0.0
    return [d for d, s in hits[:k] if s >= HI_MIN_SCORE], best


def info(db=None) -> dict:
    docs = live_docs(db)
    return {"backend": backend(db).name, "min_score": MIN_SCORE, "documents_indexed": len(docs),
            "hindi_backend": HindiBackend.name, "hindi_documents_indexed": len(hindi_docs(db)),
            "documents_excluded_as_superseded": sum(1 for d in DOCS if d.status != "current")
            + sum(1 for d in CURRENT if d not in docs)}


def _norm_stop():
    from .hindi import norm
    return {norm(w) for w in HI_STOP}


HI_STOP_NORM = _norm_stop()
