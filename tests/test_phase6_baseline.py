"""Hand-verifiable checks for the reference report's ranking and latency metrics."""
import math

import pytest

from scripts.benchmark_phase6 import latency, ranking_metrics


def test_reference_metrics_keep_first_occurrence_and_grade_multiple_sources():
    result = ranking_metrics(['X', 'X', 'B', 'A'], ['A', 'B'])
    assert result['recall_at_5'] == 1.0
    assert result['mrr_at_10'] == 0.5
    assert result['ndcg_at_5'] == pytest.approx(
        (1 / math.log2(3) + 1 / math.log2(4)) / (1 + 1 / math.log2(3))
    )


def test_reference_metrics_handle_missing_annotations_and_missing_hits():
    assert ranking_metrics(['A'], []) is None
    assert ranking_metrics([], ['A']) == {'recall_at_5': 0, 'mrr_at_10': 0, 'ndcg_at_5': 0}


def test_reference_metrics_apply_distinct_cutoffs():
    rank = [str(i) for i in range(1, 12)]
    assert ranking_metrics(rank, ['6', '11']) == {'recall_at_5': 0, 'mrr_at_10': 1 / 6, 'ndcg_at_5': 0}


def test_reference_latency_uses_nearest_rank_for_small_samples():
    assert latency([4, 2, 1, 3]) == {'n': 4, 'median_seconds': 2.5, 'p95_seconds': 4.0}
    assert latency([]) is None
