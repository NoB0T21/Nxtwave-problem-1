import re

from app.features.routing.rerank.base import Reranker, RerankResult

_STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in _TOKEN_RE.findall(text.lower())
        if len(tok) > 1 and tok not in _STOP_WORDS
    }


class FakeReranker(Reranker):
    """Deterministic lexical-overlap reranker for tests and offline demo mode."""

    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int | None = None,
    ) -> list[RerankResult]:
        if not documents:
            return []

        q_tokens = _tokenize(query)
        scored: list[RerankResult] = []
        for idx, doc in enumerate(documents):
            d_tokens = _tokenize(doc)
            if not q_tokens or not d_tokens:
                score = 0.0
            else:
                overlap = len(q_tokens & d_tokens)
                denom = min(len(q_tokens), len(d_tokens))
                ratio = overlap / denom
                score = ratio if overlap < 2 else ratio**0.5
                score = round(min(1.0, score), 4)
            scored.append(RerankResult(index=idx, relevance_score=score))

        scored.sort(key=lambda item: item.relevance_score, reverse=True)
        if top_n is not None:
            return scored[:top_n]
        return scored
