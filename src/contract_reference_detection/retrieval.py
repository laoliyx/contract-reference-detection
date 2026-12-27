"""Re-ranking of reference candidates by syntax similarity fused with embedding cosine.

Two rankers score the same candidate list and are fused by reciprocal rank
fusion. The syntax ranker compares Solidity token trigrams under TF-IDF weights
fitted on the reference pool, with identifiers and literals masked so that
structure, not naming, decides. The cosine ranker compares unit-length embedding
vectors. A candidate is eligible for fusion only when its appendix is within
20 percent of the original top candidate's size, so a much longer or shorter
reference cannot win on rank alone. Everything except `cosine_rank` is pure
Python; `cosine_rank` needs NumPy.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from fractions import Fraction
from math import fsum, log, sqrt

import numpy as np

from .lexer import IDENTIFIER, normalized_tokens

RRF_OFFSET = 60
LANGUAGE_WORDS = frozenset(
    """
address anonymous as assembly bool break bytes calldata catch constant constructor
continue delete do else emit enum error event external false fallback for function
if immutable import indexed interface internal is library mapping memory modifier
new override payable pragma private public pure receive return returns revert storage
string struct transient true try type unchecked using view virtual while
""".split()
)
NUMBER_TYPE = re.compile(r"(?:u?int(?:[0-9]+)?|bytes[0-9]+|u?fixed(?:[0-9]+x[0-9]+)?)\Z")


def syntax_tokens(body: str) -> Iterator[str]:
    """Yield tokens of `body` with identifiers replaced by `@id` and literals by `@literal`.

    Solidity keywords and numeric type names (`uint256`, `bytes32`, ...) are kept
    as they are, so the token stream carries structure rather than naming.
    """
    for token in normalized_tokens(body):
        if token[0] in "\"'" or token.isdecimal():
            yield "@literal"
        elif (
            IDENTIFIER.fullmatch(token)
            and token not in LANGUAGE_WORDS
            and not NUMBER_TYPE.fullmatch(token)
        ):
            yield "@id"
        else:
            yield token


def window_counts(declarations: Iterable[str]) -> Counter:
    """Count token trigrams inside each declaration, never across two declarations."""
    counts: Counter = Counter()
    for body in declarations:
        tokens = tuple(syntax_tokens(body))
        counts.update(zip(tokens, tokens[1:], tokens[2:]))
    return counts


def document_frequency(counts: dict[str, Counter]) -> dict[tuple, float]:
    """Return smoothed inverse document frequency for a pool of trigram counts.

    `counts` maps a reference id to its `window_counts`. The smoothing is
    `1 + log((N + 1) / (df + 1))`, so a trigram seen in every reference still
    weighs 1 and unseen trigrams are simply absent.
    """
    frequencies = Counter(gram for doc in counts.values() for gram in doc)
    return {
        gram: 1 + log((len(counts) + 1) / (frequency + 1))
        for gram, frequency in frequencies.items()
    }


def term_weights(document_counts: Counter, idf: dict) -> dict[tuple, float]:
    """Return sublinear TF-IDF weights for one document, normalised to unit length.

    Trigrams missing from `idf` are dropped. An empty or all-dropped document
    yields an empty dict.
    """
    weights = {
        gram: (1 + log(count)) * idf[gram] for gram, count in document_counts.items() if gram in idf
    }
    norm = sqrt(fsum(value * value for value in weights.values()))
    return {gram: value / norm for gram, value in weights.items()} if norm else {}


def lexical_ranks(
    eligible: Iterable[str], query: dict, reference_weights: dict[str, dict]
) -> tuple[dict, dict]:
    """Score every eligible reference by TF-IDF cosine against `query` and assign competition ranks.

    Returns `(ranks, scores)`. Scores are rounded to 12 places so exact ties
    are exact. References with a non-positive score receive no rank. Equal
    scores share one rank and the next distinct score jumps to its position
    (1, 1, 3). Raises ValueError when an eligible id is missing from
    `reference_weights`.
    """
    eligible = list(eligible)
    missing = [rid for rid in eligible if rid not in reference_weights]
    if missing:
        raise ValueError(f"reference_weights lacks {missing[0]!r}")
    scores = {
        rid: round(
            fsum(value * reference_weights[rid].get(gram, 0) for gram, value in query.items()), 12
        )
        for rid in eligible
    }
    ordered = sorted(eligible, key=lambda rid: (-scores[rid], rid))
    ranks: dict[str, int] = {}
    best = None
    for i, rid in enumerate(ordered, start=1):
        if scores[rid] <= 0:
            break
        if scores[rid] != best:
            best = scores[rid]
            competition_rank = i
        ranks[rid] = competition_rank
    return ranks, scores


def fused_selection(
    original: list[str], lexical_order: dict[str, int], appendix_bytes: dict[str, int]
) -> tuple[str, int, Fraction, int]:
    """Pick the fused winner among candidates whose appendix size is close to the original top.

    A candidate `rid` at cosine place `i` contributes `1 / (RRF_OFFSET + i)`
    plus `1 / (RRF_OFFSET + lexical_order[rid])` when it has a syntax rank.
    Eligible are candidates with `5 * |bytes - bytes_of_original_top| <= bytes_of_original_top`
    (within 20 percent). Returns `(rid, cosine_place, fused_score,
    eligible_count)`; ties go to the better cosine place, then the smaller
    id. Raises ValueError when `original` is empty, when an id is missing
    from `appendix_bytes`, or when no candidate is within the size rule.
    """

    def fused(place: int, rid: str) -> Fraction:
        """Combine the cosine and syntax rank votes of `rid` as one exact fraction."""
        value = Fraction(1, RRF_OFFSET + place)
        if rid in lexical_order:
            value += Fraction(1, RRF_OFFSET + lexical_order[rid])
        return value

    if not original:
        raise ValueError("Fusion needs at least one candidate")
    absent = [rid for rid in original if rid not in appendix_bytes]
    if absent:
        raise ValueError(f"appendix_bytes lacks {absent[0]!r}")
    baseline_size = appendix_bytes[original[0]]
    eligible = [
        (rid, i, fused(i, rid))
        for i, rid in enumerate(original, start=1)
        if 5 * abs(appendix_bytes[rid] - baseline_size) <= baseline_size
    ]
    if not eligible:
        raise ValueError("No candidate lies within 20 percent of the original top's size")
    rid, place, score = min(eligible, key=lambda row: (-row[2], row[1], row[0]))
    return rid, place, score, len(eligible)


def cosine_rank(
    query, reference_vectors, reference_ids: list[str], *, exclude: Iterable[str] = ()
) -> list[dict]:
    """Rank references by cosine similarity to `query`, highest first.

    `query` is one unit vector, `reference_vectors` one unit vector per id in
    `reference_ids`. `exclude` removes ids from the output. Ties break on the
    smaller reference id. Raises ValueError when shapes or ids disagree, when
    a vector is not finite and unit-length, or when an exclusion is unknown.
    """
    query = np.asarray(query, dtype=np.float32)
    references = np.asarray(reference_vectors, dtype=np.float32)
    if (
        query.ndim != 1
        or references.ndim != 2
        or references.shape != (len(reference_ids), len(query))
        or len(set(reference_ids)) != len(reference_ids)
    ):
        raise ValueError("Reference identifiers and embedding dimensions do not match")
    if (
        not np.isfinite(query).all()
        or not np.isfinite(references).all()
        or not np.allclose(np.linalg.norm(query), 1, rtol=2e-4, atol=2e-4)
        or not np.allclose(np.linalg.norm(references, axis=1), 1, rtol=2e-4, atol=2e-4)
    ):
        raise ValueError("Cosine ranking requires finite unit vectors")
    excluded = set(exclude)
    if not excluded.issubset(reference_ids):
        raise ValueError("Exclusions must refer to the supplied reference library")
    result = [
        {"reference_id": rid, "cosine": float(score)}
        for rid, score in zip(reference_ids, query @ references.T, strict=True)
        if rid not in excluded
    ]
    return sorted(result, key=lambda row: (-row["cosine"], row["reference_id"]))


def syntax_index(reference_units: dict[str, Iterable[str]]) -> tuple[dict, dict[str, dict]]:
    """Fit the TF-IDF transform on a reference pool.

    `reference_units` maps a reference id to a sequence of declaration texts;
    a bare string is refused with ValueError because it would be read one
    character at a time. Returns `(idf, weights)` where `weights[rid]` are that
    reference's unit-length trigram weights.
    """
    for rid, units in reference_units.items():
        if isinstance(units, str):
            raise ValueError(
                f"reference {rid!r} must hold a sequence of declarations, not one string"
            )
    counts = {rid: window_counts(units) for rid, units in reference_units.items()}
    idf = document_frequency(counts)
    return idf, {rid: term_weights(counter, idf) for rid, counter in counts.items()}


def syntax_rerank(
    query_text: str, ranking: list[dict], appendix_bytes: dict[str, int], index: tuple[dict, dict]
) -> tuple[str, int, Fraction, int]:
    """Fuse a cosine `ranking` with the syntax ranker fitted in `index`.

    `ranking` is the output of `cosine_rank` (or any list of
    `{"reference_id", "cosine"}` rows in cosine order). `appendix_bytes` maps
    reference ids to rendered appendix sizes. Returns what `fused_selection`
    returns. Raises ValueError when the ranking is empty.
    """
    original = [row["reference_id"] for row in ranking]
    if not original:
        raise ValueError("Syntax fusion requires at least one eligible reference")
    idf, reference_weights = index
    query = term_weights(window_counts((query_text,)), idf)
    syntax_order, _ = lexical_ranks(original, query, reference_weights)
    return fused_selection(original, syntax_order, appendix_bytes)
