from math import isfinite

import pytest

from geralt.analysis import health

COMFY = {
    "soil_moisture": 55.0,
    "light": 8000.0,
    "air_temperature": 21.0,
    "air_humidity": 60.0,
    "toxicity": 0.0,
    "pests": None,
    "daytime": True,
}


def _rate(**changes):
    return health.assess({**COMFY, **changes})["health_per_hour"]


def test_comfy_plant_recovers_and_deadly_conditions_hurt_finitely():
    assert _rate() > 0
    deadly = _rate(soil_moisture=0.0, air_temperature=5.0)
    assert deadly < 0 and isfinite(deadly)


def test_pests_hurt_and_are_reported():
    reaction = health.assess({**COMFY, "pests": "spider_mite"})
    assert reaction["health_per_hour"] < _rate()
    assert any(n["metric"] == "pests" and n["severity"] == "bad" for n in reaction["notices"])


def test_pest_damage_grows_with_infestation_pressure():
    light = _rate(pests="spider_mite", pest_pressure=0.1)
    heavy = _rate(pests="spider_mite", pest_pressure=0.5)
    assert _rate() > light > heavy > _rate(pests="spider_mite")


def test_hot_air_hurts_more_when_it_is_also_dry():
    assert _rate(air_temperature=32.0, air_humidity=25.0) < _rate(air_temperature=32.0)


@pytest.mark.parametrize(
    ("pair", "first", "second"),
    [
        ("cold_wet", {"air_temperature": 17.0}, {"soil_moisture": 85.0}),
        ("hot_dry", {"air_temperature": 32.0}, {"soil_moisture": 20.0}),
        ("salty_dry", {"toxicity": 70.0}, {"soil_moisture": 20.0}),
    ],
)
def test_pairs_only_bite_together(pair, first, second):
    together = {**first, **second}
    assert _rate(**together) < min(_rate(**first), _rate(**second))
    notices = health.assess({**COMFY, **together})["notices"]
    assert any(n["metric"] == pair for n in notices)


def test_rate_is_zero_at_neutral_and_steeper_further_down():
    assert health.health_rate(health.NEUTRAL) == pytest.approx(0)
    assert health.health_rate(0.1) < health.health_rate(0.4) < 0
