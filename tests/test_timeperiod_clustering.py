from datetime import datetime

from app.analysis import clustering, timeperiod

PERIODS = {"early": "05:00", "noon": "10:00", "afternoon": "14:00", "evening": "18:00"}


def test_midnight_belongs_to_previous_day():
    dt = datetime(2026, 3, 6, 1, 30)
    assert timeperiod.bio_day(dt, 5).isoformat() == "2026-03-05"
    assert timeperiod.period_of(dt, PERIODS) == "evening"


def test_noon_label():
    dt = datetime(2026, 3, 5, 12, 20)
    assert timeperiod.period_of(dt, PERIODS) == "noon"


def test_cluster_long_gap_still_two():
    clusters, merged = clustering.cluster_times([120, 168, 720], 2000.0, 4)
    assert len(clusters) == 2
    assert merged is False


def test_cluster_adjacent_morning_one():
    clusters, merged = clustering.cluster_times([150, 165, 210], 2000.0, 4)
    assert len(clusters) == 1


def test_cluster_five_merges_to_four():
    clusters, merged = clustering.cluster_times([60, 200, 360, 520, 680], 2000.0, 4)
    assert len(clusters) == 4
    assert merged is True
