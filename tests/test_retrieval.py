"""Unit tests for syntax/cosine re-ranking. Every input here is synthetic."""

import unittest
from collections import Counter
from fractions import Fraction
from math import log, sqrt

from contract_reference_detection.retrieval import (
    cosine_rank,
    document_frequency,
    fused_selection,
    lexical_ranks,
    syntax_index,
    syntax_rerank,
    syntax_tokens,
    term_weights,
    window_counts,
)

REFERENCE_UNITS = {
    "r_a": ("function a() public { require(x); }",),
    "r_b": ("contract Z { uint y; }",),
    "r_c": ("event E(uint v);",),
}
QUERY = "function a() public { require(x); }"


class TokenMaskingTests(unittest.TestCase):
    """Identifiers and literals are masked; keywords and numeric types stay."""

    def test_identifiers_and_literals_are_masked(self):
        self.assertEqual(
            list(
                syntax_tokens(
                    "function transfer(address to, uint amount) public { total += amount; }"
                )
            ),
            [
                "function",
                "@id",
                "(",
                "address",
                "@id",
                ",",
                "uint",
                "@id",
                ")",
                "public",
                "{",
                "@id",
                "+",
                "=",
                "@id",
                ";",
                "}",
            ],
        )
        self.assertEqual(
            list(syntax_tokens('x = "abc"; y = 42;')),
            ["@id", "=", "@literal", ";", "@id", "=", "@literal", ";"],
        )

    def test_numeric_type_names_are_not_identifiers(self):
        self.assertEqual(list(syntax_tokens("uint256 bytes32")), ["uint256", "bytes32"])


class TrigramWeightTests(unittest.TestCase):
    """Trigrams, document frequency and TF-IDF weights."""

    def test_trigrams_never_cross_declaration_boundaries(self):
        self.assertEqual(
            window_counts(["if x return", "revert y"]), Counter({("if", "@id", "return"): 1})
        )

    def test_weights_are_sublinear_tfidf_normalised(self):
        self.assertEqual(term_weights(Counter({("g",): 1}), {("g",): 2.0}), {("g",): 1.0})
        two = term_weights(Counter({("a",): 1, ("b",): 1}), {("a",): 1.0, ("b",): 1.0})
        self.assertAlmostEqual(two[("a",)], 1 / sqrt(2))
        self.assertEqual(term_weights(Counter({("x",): 1}), {}), {})

    def test_document_frequency_is_smoothed(self):
        idf = document_frequency(
            {"d1": Counter({("g",): 1, ("h",): 1}), "d2": Counter({("g",): 1})}
        )
        self.assertEqual(idf[("g",)], 1.0)
        self.assertAlmostEqual(idf[("h",)], 1 + log(1.5))


class RankingTests(unittest.TestCase):
    """Competition ranks, byte eligibility and reciprocal rank fusion."""

    def test_lexical_ranks_share_ties_and_drop_zero_scores(self):
        ranks, scores = lexical_ranks(
            ["a", "b", "c"], {"g": 1.0}, {"a": {"g": 1.0}, "b": {"g": 1.0}, "c": {"g": 0.5}}
        )
        self.assertEqual(ranks, {"a": 1, "b": 1, "c": 3})
        self.assertEqual(scores["c"], 0.5)

    def test_fusion_adds_both_rank_votes(self):
        rid, place, score, n = fused_selection(
            ["r1", "r2", "r3"], {"r3": 1}, {"r1": 100, "r2": 100, "r3": 100}
        )
        self.assertEqual((rid, place, n), ("r3", 3, 3))
        self.assertEqual(score, Fraction(1, 63) + Fraction(1, 61))

    def test_fusion_excludes_candidates_outside_twenty_percent(self):
        rid, place, _, n = fused_selection(["r1", "r2"], {"r2": 1}, {"r1": 100, "r2": 200})
        self.assertEqual((rid, place, n), ("r1", 1, 1))

    def test_cosine_rank_orders_and_excludes(self):
        rows = cosine_rank([1, 0], [[1, 0], [0, 1], [0.6, 0.8]], ["a", "b", "c"])
        self.assertEqual([r["reference_id"] for r in rows], ["a", "c", "b"])
        self.assertEqual(
            [
                r["reference_id"]
                for r in cosine_rank([1, 0], [[1, 0], [0.6, 0.8]], ["a", "c"], exclude=("a",))
            ],
            ["c"],
        )

    def test_cosine_rank_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            cosine_rank([2, 0], [[1, 0]], ["a"])
        with self.assertRaises(ValueError):
            cosine_rank([1, 0], [[1, 0]], ["a"], exclude=("zz",))
        with self.assertRaises(ValueError):
            cosine_rank([1, 0], [[1, 0], [0, 1]], ["a", "a"])
        with self.assertRaises(ValueError):
            cosine_rank([1, 0, 0], [[1, 0]], ["a"])


class EndToEndTests(unittest.TestCase):
    """The fitted index and the fusion working together."""

    def setUp(self):
        self.index = syntax_index(REFERENCE_UNITS)
        self.bytes = {"r_a": 100, "r_b": 100, "r_c": 100}

    def test_syntax_vote_beats_a_one_place_cosine_deficit(self):
        ranking = [{"reference_id": "r_b", "cosine": 0.9}, {"reference_id": "r_a", "cosine": 0.8}]
        rid, place, score, n = syntax_rerank(QUERY, ranking, self.bytes, self.index)
        self.assertEqual((rid, place, n), ("r_a", 2, 2))
        self.assertEqual(score, Fraction(1, 62) + Fraction(1, 61))

    def test_equal_fused_score_goes_to_the_better_cosine_place(self):
        ranking = [{"reference_id": "r_c", "cosine": 0.9}, {"reference_id": "r_a", "cosine": 0.8}]
        rid, place, score, n = syntax_rerank(QUERY, ranking, self.bytes, self.index)
        self.assertEqual((rid, place, n), ("r_c", 1, 2))
        self.assertEqual(score, Fraction(1, 61) + Fraction(1, 62))

    def test_much_shorter_reference_is_ineligible(self):
        ranking = [{"reference_id": "r_b", "cosine": 0.9}, {"reference_id": "r_a", "cosine": 0.8}]
        rid, place, _, n = syntax_rerank(QUERY, ranking, {"r_a": 100, "r_b": 1000}, self.index)
        self.assertEqual((rid, place, n), ("r_b", 1, 1))

    def test_empty_ranking_raises(self):
        with self.assertRaises(ValueError):
            syntax_rerank("x", [], self.bytes, self.index)


class InputValidationTests(unittest.TestCase):
    """Malformed inputs are refused, never silently ranked empty (review minors)."""

    def test_a_generator_of_eligible_ids_is_ranked(self):
        ranks, scores = lexical_ranks(
            iter(["a", "b"]), {"g": 1.0}, {"a": {"g": 1.0}, "b": {"g": 1.0}}
        )
        self.assertEqual(ranks, {"a": 1, "b": 1})

    def test_unknown_ids_are_value_errors(self):
        with self.assertRaises(ValueError):
            lexical_ranks(["a", "zz"], {"g": 1.0}, {"a": {"g": 1.0}})
        with self.assertRaises(ValueError):
            fused_selection(["r1", "zz"], {}, {"r1": 100})

    def test_a_bare_string_per_reference_is_refused(self):
        with self.assertRaises(ValueError):
            syntax_index({"r_a": "function a() {}"})


if __name__ == "__main__":
    unittest.main()


class EmptyInputTests(unittest.TestCase):
    """Empty inputs are named errors, not IndexError or min() failures."""

    def test_fusion_without_candidates_is_a_named_error(self):
        with self.assertRaises(ValueError):
            fused_selection([], {}, {"r1": 100})
        self.assertEqual(fused_selection(["r1", "r2"], {}, {"r1": 100, "r2": 5000})[0], "r1")
