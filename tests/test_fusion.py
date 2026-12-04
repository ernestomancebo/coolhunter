"""Reciprocal rank fusion: hand-computed examples, and the class-filtered fused search of one query."""

import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from embedder_fakes import make_index

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import fusion


class RrfTest(unittest.TestCase):
    def test_identical_lists_keep_their_order(self):
        self.assertEqual(fusion.rrf([[5, 3, 9], [5, 3, 9]]), [5, 3, 9])

    def test_disjoint_lists_interleave_by_rank_with_the_lower_row_first_on_ties(self):
        # 7 and 2 are both rank 1 (1/61 each): 2 first; then 8 and 4 at rank 2 (1/62): 4 first
        self.assertEqual(fusion.rrf([[7, 8], [2, 4]]), [2, 7, 4, 8])

    def test_a_row_missing_from_one_list_scores_only_the_lists_that_have_it(self):
        # 1: 1/61 + 1/62 = 0.03252; 2: 1/62 + 1/61 = 0.03252 (tie, 1 first); 3: 1/63 only = 0.01587
        self.assertEqual(fusion.rrf([[1, 2, 3], [2, 1]]), [1, 2, 3])
        # 9 sits at rank 1 in one list only: 1/61 = 0.01639; 4 is rank 2 in both: 2/62 = 0.03226
        self.assertEqual(fusion.rrf([[9, 4], [8, 4]]), [4, 8, 9])

    def test_agreement_beats_a_single_first_place(self):
        # 3 is rank 3 in all three lists: 3/63 = 0.0476; 1 is rank 1 in one list: 1/61 = 0.0164
        self.assertEqual(fusion.rrf([[1, 2, 3], [4, 5, 3], [6, 7, 3]])[0], 3)

    def test_ties_go_to_the_lower_row_index(self):
        self.assertEqual(fusion.rrf([[30], [20], [10]]), [10, 20, 30])

    def test_empty_input(self):
        self.assertEqual(fusion.rrf([]), [])
        self.assertEqual(fusion.rrf([[], []]), [])

    def test_a_single_list_is_returned_as_is(self):
        self.assertEqual(fusion.rrf([[4, 2, 8]]), [4, 2, 8])

    def test_k_changes_the_balance_between_depth_and_agreement(self):
        # row 1 is rank 1 in A only; row 2 is rank 2 in A and rank 2 in B; row 3 is rank 1 in B
        lists = [[1, 2], [3, 2]]
        # k=60: 2 has 2/62 = 0.03226 > 1/61 = 0.01639: 2 first
        self.assertEqual(fusion.rrf(lists, k=60)[0], 2)
        # k=0: 2 has 1/2 + 1/2 = 1.0; 1 and 3 have 1.0 each: a three way tie, lowest row first
        self.assertEqual(fusion.rrf(lists, k=0), [1, 2, 3])
        # k=1: 2 has 2/3 = 0.667 > 1/2: 2 first
        self.assertEqual(fusion.rrf(lists, k=1), [2, 1, 3])

    def test_exact_scores_are_not_lost_to_float_ties(self):
        # row 5: 1/61 + 1/63 = 0.032266; row 2: 2/62 = 0.032258; so 5 beats 2 although 2 has the lower index
        self.assertEqual(fusion.rrf([[5, 2, 7], [8, 2, 5]]), [5, 2, 8, 7])


class RrfScoredTest(unittest.TestCase):
    def test_rows_with_their_exact_fused_scores_in_rrf_order(self):
        from fractions import Fraction

        got = fusion.rrf_scored([[5, 2, 7], [8, 2, 5]])
        self.assertEqual([row for row, _ in got], fusion.rrf([[5, 2, 7], [8, 2, 5]]))
        self.assertEqual(dict(got)[2], Fraction(1, 62) + Fraction(1, 62))
        self.assertEqual(dict(got)[7], Fraction(1, 63))


class DeepListsTest(unittest.TestCase):
    def test_one_class_filtered_list_per_model_down_to_depth(self):
        a = make_index(np.array([[1, 0], [0.9, 0.1], [0, 1], [1, 0]], dtype=np.float32))
        b = make_index(np.array([[0, 1], [0.1, 0.9], [0, 1], [1, 0]], dtype=np.float32))
        vectors = {
            "a": np.array([[1, 0]], dtype=np.float32),
            "b": np.array([[1, 0]], dtype=np.float32),
        }
        got = fusion.deep_lists({"a": a, "b": b}, vectors, [0, 1, 2], depth=2)
        self.assertEqual(got, {"a": [0, 1], "b": [1, 0]})
        self.assertEqual(fusion.deep_lists({"a": a}, vectors, [], depth=2), {"a": []})


class FusedTopTest(unittest.TestCase):
    def setUp(self):
        # six catalog rows in 2 dimensions; rows 0-3 are "top", rows 4-5 are "pants"
        self.a = make_index(
            np.array(
                [[1, 0], [0.9, 0.1], [0.5, 0.5], [0, 1], [1, 0], [0, 1]],
                dtype=np.float32,
            )
        )
        self.b = make_index(
            np.array(
                [[0, 1], [0.1, 0.9], [0.5, 0.5], [1, 0], [0, 1], [1, 0]],
                dtype=np.float32,
            )
        )
        self.indexes = {"a": self.a, "b": self.b}
        self.vectors = {
            "a": np.array([[1, 0]], dtype=np.float32),
            "b": np.array([[0, 1]], dtype=np.float32),
        }

    def test_fuses_the_deep_lists_of_a_class_filtered_search(self):
        # a ranks the tops 0, 1, 2, 3 and b ranks them 0, 1, 2, 3 too (its query is [0, 1] against flipped vectors)
        got = fusion.fused_top(self.indexes, self.vectors, [0, 1, 2, 3], depth=4, top=4)
        self.assertEqual(got, [0, 1, 2, 3])

    def test_depth_matters_not_only_the_head(self):
        # a: 0, 1, 2, 3; b: 3 first? make b see the query [1, 0]
        vectors = {
            "a": np.array([[1, 0]], dtype=np.float32),
            "b": np.array([[1, 0]], dtype=np.float32),
        }
        # b ranks the tops 3 (1.0), 2 (0.5), 1 (0.1), 0 (0.0); a ranks 0, 1, 2, 3
        # scores at k=60: 0: 1/61 + 1/64; 3: 1/64 + 1/61 (tie, 0 first); 1: 1/62 + 1/63; 2: 1/63 + 1/62 (tie, 1 first)
        self.assertEqual(
            fusion.fused_top(self.indexes, vectors, [0, 1, 2, 3], depth=4, top=4),
            [0, 3, 1, 2],
        )
        # at depth 2 only 0, 1 (from a) and 3, 2 (from b) enter, each at ranks 1 and 2: 0 and 3 tie, 1 and 2 tie
        self.assertEqual(
            fusion.fused_top(self.indexes, vectors, [0, 1, 2, 3], depth=2, top=4),
            [0, 3, 1, 2],
        )
        # at depth 1 only rank 1 of each list counts
        self.assertEqual(
            fusion.fused_top(self.indexes, vectors, [0, 1, 2, 3], depth=1, top=4),
            [0, 3],
        )

    def test_only_rows_of_the_subset_and_at_most_top(self):
        got = fusion.fused_top(self.indexes, self.vectors, [4, 5], depth=50, top=10)
        self.assertEqual(sorted(got), [4, 5])
        self.assertEqual(
            len(
                fusion.fused_top(
                    self.indexes, self.vectors, [0, 1, 2, 3], depth=50, top=2
                )
            ),
            2,
        )

    def test_an_empty_subset_gives_nothing(self):
        self.assertEqual(
            fusion.fused_top(self.indexes, self.vectors, [], depth=50, top=5), []
        )

    def test_k_and_depth_are_passed_through(self):
        vectors = {
            "a": np.array([[1, 0]], dtype=np.float32),
            "b": np.array([[1, 0]], dtype=np.float32),
        }
        with mock.patch.object(fusion, "rrf", wraps=fusion.rrf) as spy:
            fusion.fused_top(self.indexes, vectors, [0, 1, 2, 3], depth=3, top=4, k=7)
        (lists,), kwargs = spy.call_args
        self.assertEqual(sorted(lists), [[0, 1, 2], [3, 2, 1]])
        self.assertEqual(kwargs, {"k": 7})


if __name__ == "__main__":
    unittest.main()
