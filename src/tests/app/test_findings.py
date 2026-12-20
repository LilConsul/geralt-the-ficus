import pytest

from geralt.app import findings
from geralt.core.contract import COMFORT, EVENT_KINDS


def _forecast(hours, slope=-8.0):
    return {"hours_to_thirsty": hours, "slope_per_hour": slope, "fitted": []}


def test_forecast_gives_simulated_and_real_time():
    text = findings.forecast_text(_forecast(0.96), time_scale=120)
    assert "58 simulated minutes" in text and "29 real seconds" in text
    assert "real" not in findings.forecast_text(_forecast(4.15))


@pytest.mark.parametrize(
    ("forecast", "expected"),
    [
        (_forecast(0.0), "Thirsty now"),
        (_forecast(None, slope=None), "not enough readings"),
        (_forecast(None, slope=0.5), "not drying out"),
    ],
)
def test_forecast_without_a_countdown(forecast, expected):
    assert expected in findings.forecast_text(forecast)


@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (1 / 60, "1 simulated minute"),
        (0.999, "1 simulated hour"),
        (1.0, "1 simulated hour"),
        (2.25, "2.2 simulated hours"),
    ],
)
def test_duration(hours, expected):
    assert findings.duration(hours) == expected


@pytest.mark.parametrize(
    ("share", "expected"),
    [(None, "No data"), (0.0, "0%"), (0.001, "1%"), (0.689, "69%"), (0.999, "99%"), (1.0, "100%")],
)
def test_percent_never_rounds_to_all_or_none(share, expected):
    assert findings.percent(share) == expected


def test_weakest_condition():
    shares = dict.fromkeys(COMFORT, 1.0)
    assert "Every condition" in findings.weakest_text(shares)
    assert "soil moisture (comfortable range: 40–70%)" in findings.weakest_text(
        {**shares, "soil_moisture": 0.69}
    )
    assert "at least 5000 lux" in findings.weakest_text({**shares, "light": 0.0})
    assert "Not enough" in findings.weakest_text(dict.fromkeys(COMFORT))


def _effect(kind, before, after, recovery=None):
    return {
        "kind": kind,
        "count": 2,
        "mood_before": before,
        "mood_after": after,
        "recovery_minutes": recovery,
    }


def test_effects_put_the_biggest_change_first_and_missing_data_last():
    rows = findings.effect_rows(
        [
            _effect("window_close", None, None),
            _effect("window_open", 96.0, 94.0),
            _effect("anomaly", 50.0, 76.0),
            _effect("water", 95.3, 55.0, 135.0),
        ]
    )
    assert [row["Event"] for row in rows] == [
        "Watering",
        "Strange disturbance",
        "Window opened",
        "Window closed",
    ]
    assert [row["Mood before → after"] for row in rows] == [
        "95 → 55",
        "50 → 76",
        "96 → 94",
        "Not enough data yet",
    ]
    assert [row["Recovered in"] for row in rows] == ["2.2 simulated hours", "–", "Not yet", "–"]


def test_anomalies_are_newest_first():
    rows = findings.anomaly_rows(
        [
            {"time": "2026-12-06T10:00:00+00:00", "metric": "air_temperature", "value": 9, "z": -4},
            {"time": "2026-12-06T11:00:00+00:00", "metric": "air_humidity", "value": 90, "z": 5},
        ]
    )
    assert [row["Value"] for row in rows] == ["90.0%", "9.0 °C"]
    assert [row["Compared with nearby readings"] for row in rows] == ["Too high", "Too low"]


def test_every_metric_and_event_has_a_name():
    assert set(findings.METRIC_NAMES) == set(findings.METRIC_UNITS) == set(COMFORT)
    assert set(findings.EVENT_NAMES) == set(EVENT_KINDS)
