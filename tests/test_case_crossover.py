import numpy as np
import pytest

from aetherguard.verify import case_crossover as cc


def test_rank_share_counts_ties_half_and_uses_only_the_own_group():
    score = np.array([5.0, 1.0, 5.0, 9.0, 0.0, 100.0])
    label = np.array([1, 0, 0, 0, 1, 0])
    ids, shares = cc.rank_shares(score, label, np.array([3, 3, 3, 3, 8, 8]))
    assert ids.tolist() == [3, 8]
    assert shares.tolist() == [0.5, 0.0]


def test_rank_share_needs_one_event_per_group():
    with pytest.raises(ValueError, match="exactly one"):
        cc.rank_shares(np.zeros(3), np.array([1, 1, 0]), np.zeros(3))


def test_score_that_only_knows_the_place_is_at_chance_whatever_the_reporting():
    rng = np.random.default_rng(1)
    place = np.repeat(np.arange(40), 30)
    label = np.zeros(1200, dtype=int)
    label[np.arange(40) * 30 + rng.integers(0, 30, 40)] = 1
    _, shares = cc.rank_shares(place.astype(float), label, place)
    assert (shares == 0.5).all()
    assert cc.top_day_hits(place.astype(float), label, place, 3) == pytest.approx(np.full(40, 0.1))


def test_top_day_hits_shares_ties():
    score = np.array([2.0, 3.0, 2.0, 2.0, 1.0])
    label = np.array([1, 0, 0, 0, 0])
    assert cc.top_day_hits(score, label, np.zeros(5), 1).tolist() == [0.0]
    assert cc.top_day_hits(score, label, np.zeros(5), 2) == pytest.approx([1 / 3])
    assert cc.top_day_hits(score, label, np.zeros(5), 4).tolist() == [1.0]


def test_weighted_auc_matches_pair_counting():
    rng = np.random.default_rng(2)
    pos, neg, w = rng.integers(0, 6, 30).astype(float), rng.integers(0, 6, 50).astype(float), rng.random(50)
    pairs = ((pos[:, None] > neg) + (pos[:, None] == neg) / 2) @ w / w.sum()
    assert cc.weighted_auc(pos, neg, w) == pytest.approx(pairs.mean())


def test_cluster_draws_move_whole_clusters():
    draws = cc.cluster_draws(np.array([7, 7, 2, 9]), 200, 0)
    assert (draws[:, 0] == draws[:, 1]).all()
    assert (draws[:, [0, 2, 3]].sum(axis=1) == 3).all()


def test_month_e_value_has_mean_one_over_the_days_for_dependent_storms():
    first, second = np.array([1.0, 0.0, 0.0, 0.5]), np.array([0.0, 0.0, 1.0, 1.0])
    values = [cc.month_e_value([first, second], [d, (d + 1) % 4], 0.5) for d in range(4)]
    assert np.mean(values) == pytest.approx(1.0)
    assert cc.month_e_value([np.zeros(4)], [2], 0.5) == 1.0
    assert cc.month_e_value([], [], 0.5) == 1.0


def test_running_evidence_multiplies_months():
    assert cc.running_evidence([2.0, 0.5, 3.0]).tolist() == [2.0, 1.0, 3.0]


def test_the_calendar_law_leans_to_the_dates_of_past_storms_and_is_even_without_any():
    june = np.arange(152, 182)
    law = cc.calendar_law(june, np.full(200, 175))
    assert law.sum() == pytest.approx(1) and june[law.argmax()] == 175 and law.min() > 0
    assert np.allclose(cc.calendar_law(june, np.array([])), 1 / 30)


def test_the_recent_rate_covers_the_day_and_thirty_before_it_and_skips_days_without_a_statement():
    share = np.r_[1.0, np.zeros(40)]
    rate = cc.recent_rate(share)
    assert rate[0] == 1 and rate[1] == 0.5 and rate[30] == pytest.approx(1 / 31) and rate[31] == 0
    said = np.array([True, False, True])
    assert cc.recent_rate(np.array([1.0, 0.0, 0.0]), said).tolist() == [1.0, 1.0, 0.5]


def test_the_day_by_day_bet_by_hand():
    law, share, rate = np.array([0.2, 0.3, 0.5]), np.array([0.0, 1.0, 1.0]), np.array([0.0, 0.5, 0.25])
    second = 0.3 / 0.8
    assert cc.day_by_day_e_value(share, rate, 0, 0.5, law) == 1
    assert cc.day_by_day_e_value(share, rate, 1, 0.5, law) == pytest.approx(1.5 / (1 - second + second * 1.5))
    assert cc.day_by_day_e_value(share, rate, 2, 0.5, law) == pytest.approx(1 / (1 - second + second * 1.5))    # the last day is certain


@pytest.mark.parametrize("before", [1.0, 0.0])
def test_what_a_service_does_after_the_storm_cannot_raise_the_day_by_day_value(before):
    """The mean over the law stays 1 when the alert is withdrawn or raised after the storm; the whole-month bet fails this."""
    law = cc.calendar_law(np.arange(152, 182), np.array([160, 175, 176]))
    daily, monthly = np.empty(30), np.empty(30)
    noise = np.random.default_rng(3).integers(0, 2, 30).astype(float)
    for d in range(30):
        share = np.where(np.arange(30) <= d, np.maximum(noise, before), 1 - before)
        daily[d] = cc.day_by_day_e_value(share, cc.recent_rate(share), d, 0.5, law)
        monthly[d] = cc.month_e_value([share], [d], 0.5, law)
    assert law @ daily == pytest.approx(1)
    assert abs(law @ monthly - 1) > 0.05
