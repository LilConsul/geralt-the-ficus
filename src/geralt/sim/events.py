"""Seeded weather, pests and cold drafts for the plant model."""

import random
from math import expm1

from geralt.core.contract import PESTS, WEATHER

MIN_WEATHER_SECONDS = 6 * 3600
WEATHER_CHANGE_MEAN_HOURS = 8.0  # after the minimum duration
PEST_MEAN_HOURS = 18.0
DRAFT_MEAN_HOURS = 4.0
DRAFT_DURATION_SECONDS = 600
WEATHER_WEIGHTS = {"sunny": 1.0, "cloudy": 1.0, "heatwave": 0.1}


def _occurs(rng: random.Random, seconds: float, mean_hours: float) -> bool:
    # Probability of at least one arrival in the elapsed interval.
    return rng.random() < -expm1(-seconds / (mean_hours * 3600))


def pest_suitability(pest: str, temperature: float, humidity: float) -> float:
    """Relative pressure from pests that favor warm, dry or mild, humid air."""
    if pest == "spider_mite":
        warmth = min(1.0, max(0.0, (temperature - 22.0) / 8.0))
        dryness = min(1.0, max(0.0, (55.0 - humidity) / 20.0))
        return warmth * dryness
    mildness = max(0.0, 1.0 - abs(temperature - 21.0) / 8.0)
    dampness = min(1.0, max(0.0, (humidity - 55.0) / 20.0))
    return mildness * dampness


def roll_events(rng: random.Random, state: dict, sim_dt_seconds: float) -> list[dict]:
    """Roll events without mutating state. The model stamps them with its clock.

    Standalone callers can supply `sim_time` to stamp the results. Weather age,
    draft state and room readings are optional.
    """
    if sim_dt_seconds <= 0:
        return []

    stamp = {"source": "random"}
    if "sim_time" in state:
        stamp["time"] = state["sim_time"]
    rolled = []
    weather_age = state.get("weather_age_s", 0.0)
    eligible_seconds = min(sim_dt_seconds, max(0.0, weather_age - MIN_WEATHER_SECONDS))
    if _occurs(rng, eligible_seconds, WEATHER_CHANGE_MEAN_HOURS):
        alternatives = [weather for weather in WEATHER if weather != state["weather"]]
        [weather] = rng.choices(alternatives, weights=[WEATHER_WEIGHTS[w] for w in alternatives])
        rolled.append(
            {
                "kind": "weather_change",
                **stamp,
                "detail": f"Weather changed to {weather}",
                "effect": {"weather": weather},
            }
        )

    if state.get("alive", True) and state["pests"] is None:
        temperature = state.get("air_temperature", 21.0)
        humidity = state.get("air_humidity", 55.0)
        rates = [1.0 + 4.0 * pest_suitability(pest, temperature, humidity) for pest in PESTS]
        mean_hours = PEST_MEAN_HOURS * len(PESTS) / sum(rates)
        if _occurs(rng, sim_dt_seconds, mean_hours):
            [pest] = rng.choices(PESTS, weights=rates)
            rolled.append(
                {
                    "kind": "pests_appeared",
                    **stamp,
                    "detail": f"{pest.replace('_', ' ').capitalize()} on the leaves",
                    "effect": {"pests": pest},
                }
            )

    if not state.get("draft_active", False) and _occurs(rng, sim_dt_seconds, DRAFT_MEAN_HOURS):
        rolled.append(
            {
                "kind": "anomaly",
                **stamp,
                "detail": "A cold draft dropped the room temperature",
                "effect": {
                    "metric": "air_temperature",
                    "delta": -4.0,
                    "duration_s": DRAFT_DURATION_SECONDS,
                },
            }
        )
    return rolled
