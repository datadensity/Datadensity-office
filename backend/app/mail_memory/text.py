"""Pure helpers of the mail memory: splitting text into pieces, search words,
ranking, and similarity. No database, no network."""

import math
import re
from collections.abc import Iterable, Sequence
from typing import Literal, Protocol

EMBEDDING_DIMENSIONS = 512  # fixed by migration 0013 (vector(512))
CHUNK_CHARS = 1500
CHUNK_OVERLAP = 200
MAX_CHUNKS_PER_SOURCE = 40  # about 60,000 characters of one email or attachment
MAX_TERMS = 16

EmbedKind = Literal["document", "query"]


class Embedder(Protocol):
    """Turns text into vectors for search by meaning (integrations/voyage.py)."""

    async def embed(self, texts: Sequence[str], kind: EmbedKind) -> list[list[float]]:
        """One vector of EMBEDDING_DIMENSIONS per text. Raises EmbedError."""
        ...


class EmbedError(Exception):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


def normalise(text: str) -> str:
    """Collapse runs of blank space, keeping paragraph breaks."""
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def chunks(text: str, *, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Pieces of about `size` characters that overlap a little, cut at a paragraph,
    line or sentence end when one is near, so a fact isn't split in two."""
    text = normalise(text)
    out: list[str] = []
    start = 0
    while start < len(text) and len(out) < MAX_CHUNKS_PER_SOURCE:
        end = min(start + size, len(text))
        if end < len(text):
            window = text[start + size // 2 : end]
            for mark in ("\n\n", "\n", ". "):
                cut = window.rfind(mark)
                if cut != -1:
                    end = start + size // 2 + cut + len(mark)
                    break
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out


_WORD = re.compile(r"[\w@.\-]+", re.UNICODE)
_STOP = frozenset(
    "a an and are as at be by for from has have i in is it me my of on or our show "
    "that the this to was were with all any find bring out get give list mail mails "
    "email emails inbox please".split()
)


def terms(text: str) -> list[str]:
    """Search words from a query: lower case, no stop words, no duplicates."""
    found: list[str] = []
    for raw in _WORD.findall(text.lower()):
        word = raw.strip(".-")
        if len(word) < 2 or word in _STOP or word in found:
            continue
        found.append(word)
        if len(found) >= MAX_TERMS:
            break
    return found


def tsquery(words: Iterable[str]) -> str:
    """A Postgres to_tsquery('simple', ...) string: any word, each as a prefix.
    Only letters and digits get through, so nothing in it is query syntax."""
    safe: list[str] = []
    for word in words:  # "ada@example.com" -> ada, example, com
        safe += [p for p in re.split(r"[^\w]+", word) if p and p not in safe]
    return " | ".join(f"{w}:*" for w in safe)


def keyword_score(text: str, words: Sequence[str]) -> int:
    """How many of the words appear (the SQLite fallback of full-text search)."""
    low = text.lower()
    return sum(1 for w in words if w in low)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


MIN_SIMILARITY = 0.3  # cosine; unrelated text scores lower with Voyage's models
RELATIVE_SIMILARITY = 0.75  # and at least this share of the best piece's score


def close_enough[K](scored: Sequence[tuple[K, float]]) -> list[K]:
    """Keep the matches by meaning that are close enough to count, best first."""
    if not scored:
        return []
    best = max(score for _, score in scored)
    floor = max(MIN_SIMILARITY, best * RELATIVE_SIMILARITY)
    return [key for key, score in scored if score >= floor]


def fuse[K](rankings: Sequence[Sequence[K]], k: int = 60) -> list[K]:
    """Reciprocal rank fusion: merge best-first lists from different searches
    (words, meaning) without comparing their scores."""
    score: dict[K, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking):
            score[key] = score.get(key, 0.0) + 1.0 / (k + rank + 1)
    return sorted(score, key=lambda key: score[key], reverse=True)


HEAD = re.compile(r"\A(?:(?:From|To|Date|Subject|Attachments): [^\n]*\n+)+")


def without_head(text: str) -> str:
    """An email's first piece without the lines above its text (who, when, subject):
    they are searched, and shown in columns of their own."""
    return HEAD.sub("", text).strip() or text


def snippet(text: str, words: Sequence[str], width: int = 280) -> str:
    """The part of a piece around the first search word, for the answer and table."""
    text = " ".join(text.split())
    low = text.lower()
    at = min((i for w in words if (i := low.find(w)) != -1), default=0)
    start = max(0, at - width // 3)
    piece = text[start : start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(text) else "")
