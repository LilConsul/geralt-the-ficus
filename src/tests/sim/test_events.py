import random

from geralt.core.contract import PESTS, WEATHER
from geralt.sim.events import roll_events

SIM_TIME = "2026-12-06T16:00:00+00:00"


class FixedRoll(random.Random):
    def __init__(self, value: float = 0.0):
        super().__init__(0)
        self.value = value

    def random(self) -> float:
        return self.value


def test_eligible_weather_pests_and_draft_can_roll_together():
    state = {
        "weather": "sunny",
        "weather_age_s": 8 * 3600,
        "pests": None,
        "alive": True,
        "sim_time": SIM_TIME,
    }
    original_state = state.copy()

    rolled = {event["kind"]: event for event in roll_events(FixedRoll(), state, 120)}

    assert set(rolled) == {"weather_change", "pests_appeared", "anomaly"}
    assert rolled["weather_change"]["effect"]["weather"] in set(WEATHER) - {"sunny"}
    assert rolled["pests_appeared"]["effect"]["pests"] in PESTS
    assert rolled["anomaly"]["effect"] == {
        "metric": "air_temperature",
        "delta": -4.0,
        "duration_s": 600,
    }
    assert all(event["source"] == "random" and event["detail"] for event in rolled.values())
    assert all(event["time"] == SIM_TIME for event in rolled.values())
    assert state == original_state


def test_weather_with_no_elapsed_age_cannot_change():
    state = {"weather": "sunny", "pests": None, "alive": False, "sim_time": SIM_TIME}

    [draft] = roll_events(FixedRoll(), state, 120)
    assert draft["kind"] == "anomaly"
    assert draft["time"] == SIM_TIME


def test_pests_and_drafts_do_not_stack():
    state = {
        "weather": "cloudy",
        "weather_age_s": 0,
        "pests": "aphids",
        "draft_active": True,
        "sim_time": SIM_TIME,
    }

    assert roll_events(FixedRoll(), state, 120) == []


def test_no_events_when_no_simulated_time_passes():
    state = {"weather": "sunny", "pests": None, "alive": True}

    assert roll_events(FixedRoll(), state, 0) == []


def test_longer_steps_give_drafts_more_chances_to_occur():
    state = {
        "weather": "cloudy",
        "weather_age_s": 0,
        "pests": None,
        "alive": False,
        "sim_time": SIM_TIME,
    }

    assert roll_events(FixedRoll(0.1), state, 120) == []
    assert [event["kind"] for event in roll_events(FixedRoll(0.1), state, 3600)] == ["anomaly"]


def test_warm_dry_air_makes_spider_mites_more_likely():
    state = {"weather": "sunny", "pests": None, "draft_active": True, "sim_time": SIM_TIME}
    mild = {**state, "air_temperature": 21.0, "air_humidity": 55.0}
    warm_and_dry = {**state, "air_temperature": 30.0, "air_humidity": 35.0}

    assert roll_events(FixedRoll(0.1), mild, 3600) == []
    [infestation] = roll_events(FixedRoll(0.1), warm_and_dry, 3600)
    assert infestation["effect"]["pests"] == "spider_mite"
