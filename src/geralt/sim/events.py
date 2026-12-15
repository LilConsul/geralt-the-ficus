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


def roll_events(rng: random.Random, state: dict, sim_dt_seconds: float) -> list[dict]:
    """Roll events without mutating state.

    Pass the current ISO simulated timestamp as `sim_time` to stamp events.
    The model also passes weather age at the end of the tick and whether a
    draft is active. Without those fields, weather and drafts are eligible.
    """
    if sim_dt_seconds <= 0:
        return []

    stamp = {"source": "random"}
    if "sim_time" in state:
        stamp["time"] = state["sim_time"]
    rolled = []
    weather_age = state.get("weather_age_s", MIN_WEATHER_SECONDS + sim_dt_seconds)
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

    if (
        state.get("alive", True)
        and state["pests"] is None
        and _occurs(rng, sim_dt_seconds, PEST_MEAN_HOURS)
    ):
        pest = rng.choice(PESTS)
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
