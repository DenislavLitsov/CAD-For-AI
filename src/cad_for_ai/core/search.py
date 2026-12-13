"""Op search (section 4.4 Registry.find): BM25 over name segments, summary and keywords, with synonym expansion.

Synonyms come from data/synonyms.json (WP-agent) when present: task words in US and UK spellings mapped to op
vocabulary ("gap" -> clearance, "wall" -> thickness, "weight" -> mass). Tokens are lowercase words; dotted op names
and snake_case keys split into their parts, and a light plural rule maps "holes" to "hole" on both sides.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = ["BM25_B", "BM25_K1", "SYNONYM_WEIGHT", "load_synonyms", "rank", "tokenize"]

BM25_K1 = 1.2
BM25_B = 0.75
SYNONYM_WEIGHT = 0.5  # a query word's synonyms count half as much as the word itself
_WORD_RE = re.compile(r"[a-z0-9]+")
_SYNONYMS: dict[str, dict[str, list[str]]] = {}


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens; dotted op names and snake_case keys split into their parts."""
    return [_stem(w) for w in _WORD_RE.findall(text.lower().replace("_", " ").replace(".", " "))]


def _synonyms_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "synonyms.json"


def load_synonyms() -> dict[str, list[str]]:
    """data/synonyms.json (word -> expansions) when present, else {}. Memoised per file version."""
    path = _synonyms_path()
    try:
        st = path.stat()
    except OSError:
        return {}
    key = f"{st.st_size}:{st.st_mtime_ns}"
    cached = _SYNONYMS.get(key)
    if cached is not None:
        return cached
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    table = raw.get("synonyms", raw) if isinstance(raw, Mapping) else {}
    out: dict[str, list[str]] = {}
    if isinstance(table, Mapping):
        for word, expansions in table.items():
            if isinstance(word, str) and isinstance(expansions, (list, tuple)):
                out[word.lower()] = [str(e).lower() for e in expansions if isinstance(e, str)]
    _SYNONYMS.clear()
    _SYNONYMS[key] = out
    return out


def _query_weights(query: str, synonyms: Mapping[str, Sequence[str]] | None) -> dict[str, float]:
    weights: dict[str, float] = {}
    for word in re.findall(r"[a-z0-9_.]+", query.lower()):
        for tok in tokenize(word):
            weights[tok] = max(weights.get(tok, 0.0), 1.0)
        if synonyms:
            for expansion in synonyms.get(word, ()) or synonyms.get(_stem(word), ()):
                for tok in tokenize(expansion):
                    weights[tok] = max(weights.get(tok, 0.0), SYNONYM_WEIGHT)
    return weights


def rank(
    query: str,
    docs: Mapping[str, str],
    *,
    synonyms: Mapping[str, Sequence[str]] | None = None,
    limit: int = 15,
) -> list[tuple[str, float]]:
    """BM25 ranking of `docs` (key -> text) for `query`, best first: [(key, score)], at most `limit` rows; documents
    without any query word are left out; ties are ordered by key."""
    weights = _query_weights(query, synonyms)
    if not weights or not docs:
        return []
    tokenized = {key: tokenize(text) for key, text in docs.items()}
    n = len(tokenized)
    avg = sum(len(t) for t in tokenized.values()) / n or 1.0
    df: Counter[str] = Counter()
    for toks in tokenized.values():
        df.update(set(toks))
    scored: list[tuple[str, float]] = []
    for key, toks in tokenized.items():
        tf = Counter(toks)
        length = len(toks)
        score = 0.0
        for term, weight in weights.items():
            f = tf.get(term, 0)
            if not f:
                continue
            idf = math.log(1.0 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += weight * idf * f * (BM25_K1 + 1) / (f + BM25_K1 * (1 - BM25_B + BM25_B * length / avg))
        if score > 0:
            scored.append((key, score))
    scored.sort(key=lambda kv: (-kv[1], kv[0]))
    return scored[: max(0, limit)]
