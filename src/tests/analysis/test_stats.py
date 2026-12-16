import json
import statistics
from datetime import datetime, timedelta, timezone

import pytest

from geralt.analysis import stats
from geralt.core.contract import METRICS, read_geralt_snapshot
from geralt.core.make_demo import DEMO_PATH

START = datetime(2026, 12, 6, tzinfo=timezone.utc)
DEFAULTS = {
    "soil_moisture": 55.0,
    "light": 8000.0,
    "air_temperature": 21.0,
    "air_humidity": 48.0,
    "mood": 80.0,
    "health": 95.0,
    "toxicity": 5.0,
}


def _at(minutes: float) -> str:
    return (START + timedelta(minutes=minutes)).isoformat()


def _points(minutes: list[float], **series: list[float]) -> list[dict]:
    return [
        {"time": _at(m), **DEFAULTS, **{k: v[i] for k, v in series.items()}}
        for i, m in enumerate(minutes)
    ]


def _event(minutes: float, kind: str) -> dict:
    return {"time": _at(minutes), "kind": kind, "source": "user", "detail": kind}


EVERY_2_MIN_2H = list(range(0, 121, 2))


# soil_forecast


def test_soil_straight_drain():
    soil = [60 - 3 * m / 60 for m in EVERY_2_MIN_2H]
    result = stats.soil_forecast(_points(EVERY_2_MIN_2H, soil_moisture=soil))
    assert result["slope_per_hour"] == pytest.approx(-3.0, abs=1e-9)
    assert result["fitted"] == pytest.approx(soil)
    assert result["hours_to_thirsty"] == pytest.approx((54 - 25) / 3)


def test_soil_sawtooth_fits_each_stretch():
    first = list(range(0, 61, 2))
    second = list(range(62, 123, 2))
    soil = [40 - 10 * m / 60 for m in first] + [70 - 2 * (m - 62) / 60 for m in second]
    result = stats.soil_forecast(_points(first + second, soil_moisture=soil))
    assert result["slope_per_hour"] == pytest.approx(-2.0)
    assert result["fitted"][0] == pytest.approx(40.0)


def test_soil_weighting_follows_recent_rate():
    soil = [60 - 2 * m / 60 if m <= 60 else 58 - 4 * (m - 60) / 60 for m in EVERY_2_MIN_2H]
    slope = stats.soil_forecast(_points(EVERY_2_MIN_2H, soil_moisture=soil))["slope_per_hour"]
    ols = statistics.linear_regression([m / 60 for m in EVERY_2_MIN_2H], soil).slope
    assert abs(slope + 4) < abs(ols + 4)


def test_soil_already_thirsty():
    soil = [30 - 5 * m / 60 for m in EVERY_2_MIN_2H]
    assert (
        stats.soil_forecast(_points(EVERY_2_MIN_2H, soil_moisture=soil))["hours_to_thirsty"] == 0.0
    )


def test_soil_rising_has_no_thirst_time():
    soil = [30 + i for i in range(10)]
    result = stats.soil_forecast(_points(list(range(0, 20, 2)), soil_moisture=soil))
    assert result["slope_per_hour"] > 0
    assert result["hours_to_thirsty"] is None


def test_soil_short_stretch_is_none():
    result = stats.soil_forecast(_points([0, 2, 4, 6], soil_moisture=[50, 49.9, 80, 79.9]))
    assert result == {"slope_per_hour": None, "hours_to_thirsty": None, "fitted": [None] * 4}


def test_soil_no_points():
    assert stats.soil_forecast([]) == {
        "slope_per_hour": None,
        "hours_to_thirsty": None,
        "fitted": [],
    }


# event_effects


def test_effect_rise_has_no_recovery():
    mood = [50.0 if m <= 60 else 80.0 for m in EVERY_2_MIN_2H]
    points = _points(EVERY_2_MIN_2H, mood=mood)
    assert stats.event_effects(points, [_event(60, "water")]) == [
        {
            "kind": "water",
            "count": 1,
            "mood_before": 50.0,
            "mood_after": 80.0,
            "recovery_minutes": None,
        }
    ]


def test_effect_drop_and_recovery():
    mood = [40.0 if 62 <= m <= 78 else 80.0 for m in EVERY_2_MIN_2H]
    [effect] = stats.event_effects(
        _points(EVERY_2_MIN_2H, mood=mood), [_event(60, "pests_appeared")]
    )
    assert effect["mood_before"] == 80.0
    assert effect["mood_after"] < 80.0
    assert effect["recovery_minutes"] == 20.0


def test_effect_uncovered_event_counts_only():
    events = [_event(10, "fertilize"), _event(115, "fertilize")]
    assert stats.event_effects(_points(EVERY_2_MIN_2H), events) == [
        {
            "kind": "fertilize",
            "count": 2,
            "mood_before": None,
            "mood_after": None,
            "recovery_minutes": None,
        }
    ]


def test_effect_kinds_ordered_by_contract():
    events = [_event(50, "fertilize"), _event(60, "water")]
    kinds = [e["kind"] for e in stats.event_effects(_points(EVERY_2_MIN_2H), events)]
    assert kinds == ["water", "fertilize"]


def test_effect_no_events():
    assert stats.event_effects(_points(EVERY_2_MIN_2H), []) == []


# anomalies

FOUR_HOURS = list(range(0, 241, 2))


def test_draft_is_flagged():
    draft = set(range(120, 140, 2))
    temperature = [17.0 if m in draft else 21.0 for m in FOUR_HOURS]
    found = stats.anomalies(_points(FOUR_HOURS, air_temperature=temperature))
    assert [row["time"] for row in found] == [_at(m) for m in sorted(draft)]
    assert {row["metric"] for row in found} == {"air_temperature"}
    z = -4.0 / stats.HAMPEL_FLOOR["air_temperature"]
    assert all(row["z"] == pytest.approx(z) for row in found)


def test_constant_series_flags_nothing():
    assert stats.anomalies(_points(FOUR_HOURS)) == []


def test_demo_draft_detected():
    found = stats.anomalies(read_geralt_snapshot(DEMO_PATH)["points"])
    draft = [f"2026-12-06T17:{m:02d}:00+00:00" for m in range(0, 20, 2)]
    for metric in ("air_temperature", "air_humidity"):
        assert [row["time"] for row in found if row["metric"] == metric] == draft


def test_anomalies_empty():
    assert stats.anomalies([]) == []


# correlations


def test_correlation_monotonic_pairs():
    soil = [float(i) for i in range(1, 11)]
    result = stats.correlations(
        _points(
            list(range(10)),
            soil_moisture=soil,
            mood=[2 * s for s in soil],
            toxicity=[-s for s in soil],
        )
    )
    assert result["metrics"] == list(METRICS)
    i = METRICS.index
    assert result["matrix"][i("soil_moisture")][i("mood")] == pytest.approx(1.0)
    assert result["matrix"][i("soil_moisture")][i("toxicity")] == pytest.approx(-1.0)
    assert result["matrix"][i("soil_moisture")][i("soil_moisture")] == pytest.approx(1.0)


def test_correlation_constant_metric_is_none():
    matrix = stats.correlations(_points([0, 2, 4]))["matrix"]
    assert len(matrix) == len(METRICS)
    assert all(cell is None for row in matrix for cell in row)


def test_correlation_two_points():
    matrix = stats.correlations(_points([0, 2], soil_moisture=[40, 50], mood=[60, 70]))["matrix"]
    i = METRICS.index
    assert abs(matrix[i("soil_moisture")][i("mood")]) == pytest.approx(1.0)


# comfort_share


def test_comfort_bounds_inclusive():
    shares = stats.comfort_share(_points([720, 722, 724, 726], soil_moisture=[30, 40, 70, 80]))
    assert shares["soil_moisture"] == 0.5


def test_light_counts_daytime_only():
    shares = stats.comfort_share(_points([120, 720, 722], light=[0, 8000, 100]))
    assert shares["light"] == 0.5


def test_light_all_night_is_none():
    shares = stats.comfort_share(_points([120, 122], light=[0, 0]))
    assert shares["light"] is None
    assert shares["air_temperature"] == 1.0


def test_comfort_no_points():
    assert stats.comfort_share([]) == {
        "soil_moisture": None,
        "air_temperature": None,
        "air_humidity": None,
        "light": None,
    }


# analyze

KEYS = {"soil_forecast", "event_effects", "anomalies", "correlations", "comfort_share"}


def test_analyze_demo():
    result = stats.analyze(read_geralt_snapshot(DEMO_PATH))
    assert set(result) == KEYS
    assert len(result["soil_forecast"]["fitted"]) == 720
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("points", [3, 2, 0])
def test_analyze_tiny_snapshots(make_snapshot, points):
    snapshot = make_snapshot()
    snapshot["points"] = snapshot["points"][:points]
    if not points:
        snapshot["events"] = []
    result = stats.analyze(snapshot)
    assert set(result) == KEYS
    json.dumps(result, allow_nan=False)
