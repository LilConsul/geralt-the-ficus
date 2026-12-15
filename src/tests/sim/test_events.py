import random

from geralt.core.contract import PESTS, WEATHER
from geralt.sim.events import roll_events


class FixedRoll(random.Random):
    def __init__(self, value: float = 0.0):
        super().__init__(0)
        self.value = value

    def random(self) -> float:
        return self.value


def test_eligible_weather_pests_and_draft_can_roll_together():
    sim_time = "2026-12-06T16:00:00+00:00"
    state = {"weather": "sunny", "pests": None, "alive": True, "sim_time": sim_time}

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
    assert all(event["time"] == sim_time for event in rolled.values())
    assert state == {"weather": "sunny", "pests": None, "alive": True, "sim_time": sim_time}


def test_pests_and_drafts_do_not_stack():
    state = {
        "weather": "cloudy",
        "weather_age_s": 0,
        "pests": "aphids",
        "draft_active": True,
    }

    assert roll_events(FixedRoll(), state, 120) == []


def test_no_events_when_no_simulated_time_passes():
    state = {"weather": "sunny", "pests": None, "alive": True}

    assert roll_events(FixedRoll(), state, 0) == []


def test_longer_steps_give_drafts_more_chances_to_occur():
    state = {"weather": "cloudy", "weather_age_s": 0, "pests": None, "alive": False}

    assert roll_events(FixedRoll(0.1), state, 120) == []
    assert [event["kind"] for event in roll_events(FixedRoll(0.1), state, 3600)] == ["anomaly"]
