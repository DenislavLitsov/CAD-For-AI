"""Op search (section 4.4 Registry.find): BM25 over name segments, summary and keywords, with synonym expansion.

Synonyms come from data/synonyms.json (WP-agent) when present: task words in US and UK spellings mapped to op
vocabulary ("gap" -> clearance, "wall" -> thickness, "weight" -> mass). Query phrases such as "this face" supply
context that distinguishes a viewer pick from a request to list all faces. Tokens are lowercase words. Dotted
op names and snake_case keys split into their parts, and a light plural rule maps "holes" to "hole" on both sides.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

__all__ = ["BM25_B", "BM25_K1", "SYNONYM_WEIGHT", "extract_codes", "load_synonyms", "rank", "tokenize"]

BM25_K1 = 1.2
BM25_B = 0.75
SYNONYM_WEIGHT = 0.5  # a query word's synonyms count half as much as the word itself
_WORD_RE = re.compile(r"[^\W_]+")
_CODE_RE = re.compile(r"(?<![\w.])[EW]_(?!MM\b)[A-Z][A-Z0-9_]+\b", re.IGNORECASE | re.ASCII)
# Pronouns and common verbs in a question can outweigh a technical term when only one op's summary
# happens to use them. Keep them for phrase matching and out of the individual word scores.
_QUESTION_WORDS = frozenset(
    "a an am and are as at be by can could did do does for from has have how i in into is it its me my "  # noqa: SIM905
    "of on or our should that the their there these this to was were what when which who why will with would you your".split()
)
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
    localized = raw.get("localized", {}) if isinstance(raw, Mapping) else {}
    out: dict[str, list[str]] = {}
    for source in (table, localized):
        if not isinstance(source, Mapping):
            continue
        for word, expansions in source.items():
            if isinstance(word, str) and isinstance(expansions, (list, tuple)):
                out[word.lower()] = [str(e).lower() for e in expansions if isinstance(e, str)]
    _SYNONYMS.clear()
    _SYNONYMS[key] = out
    return out


def extract_codes(query: str) -> tuple[str, set[str]]:
    """Keep error and warning identifiers whole. Their E and W prefixes can also be sketch dimensions."""
    codes = {word.upper() for word in _CODE_RE.findall(query)}
    return (_CODE_RE.sub(" ", query).strip(), codes) if codes else (query, codes)


@lru_cache(maxsize=1024)
def _document(text: str) -> tuple[int, Counter[str]]:
    """Reuse unchanged term counts in a warm agent. Corpus statistics still respect namespace filters."""
    tokens = tokenize(text)
    return len(tokens), Counter(tokens)


def _query_weights(query: str, synonyms: Mapping[str, Sequence[str]] | None) -> dict[str, float]:
    weights: dict[str, float] = {}
    text = re.sub(r"\bcad[_ -]?for[_ -]?ai\b", "cadforai", query.lower())
    text = re.sub(r"\bwhat['’]s\b", "what is", text)
    text = re.sub(r"['’](?:m|s|ve|re|d|ll)\b", "", text)
    words = [match.strip("._") for match in re.findall(r"[\w.]+", text) if match.strip("._")]
    for i, word in enumerate(words):
        instruction = len(words) > 1 and word in ("show", "find", "get")
        if not instruction and word not in _QUESTION_WORDS:
            for tok in tokenize(word):
                if tok not in _QUESTION_WORDS:
                    weights[tok] = 1.0
        if synonyms:
            for end in range(i + (2 if instruction else 1), min(len(words), i + 3) + 1):
                phrase = " ".join(words[i:end])
                expansions = (
                    synonyms.get(phrase) or synonyms.get(_stem(phrase)) or synonyms.get(phrase.replace(" ", "-"), ())
                )
                for expansion in expansions:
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
    tokenized = {key: _document(text) for key, text in docs.items()}
    n = len(tokenized)
    avg = sum(length for length, _ in tokenized.values()) / n or 1.0
    df: Counter[str] = Counter()
    for _, tf in tokenized.values():
        df.update(tf.keys())
    scored: list[tuple[str, float]] = []
    for key, (length, tf) in tokenized.items():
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
