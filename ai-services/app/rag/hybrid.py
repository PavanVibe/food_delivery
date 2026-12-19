import re
from collections import defaultdict


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def rrf(rankings: list[list[int]], k_rrf: int = 60, weights: list[float] | None = None) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion; scores are normalised so rank 1 in every list scores 1.0."""
    weights = weights or [1.0] * len(rankings)
    scores: dict[int, float] = defaultdict(float)
    for ranking, weight in zip(rankings, weights, strict=True):
        for rank, item in enumerate(ranking, start=1):
            scores[item] += weight / (k_rrf + rank)
    best = sum(weights) / (k_rrf + 1)
    return [(item, round(score / best, 3)) for item, score in sorted(scores.items(), key=lambda kv: -kv[1])]
