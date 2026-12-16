"""Geralt's room, care and health on the collector's simulated clock."""

import random
import sys
from datetime import datetime, timedelta, timezone
from math import exp, isfinite, pi, sin
from typing import NamedTuple

from geralt.analysis import health
from geralt.core.contract import COMFORT
from geralt.sim import events

MAX_STEP_SECONDS = 120
LAMP_HOURS = range(7, 20)
MOOD_TIME_CONSTANT_S = 1200.0  # mood covers ~63 % of the gap to its target in 20 sim minutes
TEMPERATURE_TIME_CONSTANT_S = 15 * 60
HUMIDITY_TIME_CONSTANT_S = 30 * 60
THIRSTY = 25.0
GROW_LAMP_LUX = 5000.0
SUNLIGHT_FACTOR = {"sunny": 1.0, "cloudy": 0.35, "heatwave": 1.1}
WEATHER_TEMPERATURE_OFFSET = {"sunny": 0.0, "cloudy": -1.0, "heatwave": 5.0}
OUTDOOR_HUMIDITY = {"sunny": 56.0, "cloudy": 70.0, "heatwave": 38.0}
WINDOW_COOLING_C = 2.5
INITIAL_PEST_PRESSURE = 0.1
MAX_PEST_PRESSURE = 0.5


class _ColdDraft(NamedTuple):
    delta_c: float
    expires_at: datetime


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _inside(metric: str, value: float) -> bool:
    low, high = COMFORT[metric]
    return value >= low and (high is None or value <= high)


def _ideal(metric: str) -> str:
    low, high = COMFORT[metric]
    return f"≥ {low:g}" if high is None else f"{low:g}-{high:g}"


def fallback_assess(conditions: dict) -> dict:
    """A simple comfort check with the same shape as `health.assess` (spec §5.3)."""
    metrics = ["soil_moisture", "air_temperature", "air_humidity"]
    if conditions["daytime"]:
        metrics.append("light")
    notices, inside = [], 0
    for metric in metrics:
        value = conditions[metric]
        ok = _inside(metric, value)
        inside += ok
        severity = "ok" if ok else "warn"
        if metric == "soil_moisture" and value < THIRSTY:
            severity = "bad"
        notices.append(
            {
                "metric": metric,
                "value": round(value, 1),
                "ideal": _ideal(metric),
                "severity": severity,
                "text": f"{metric.replace('_', ' ')} is {value:.0f}; ideal {_ideal(metric)}.",
            }
        )
    target = 100.0 * inside / len(metrics)
    if conditions["pests"]:
        pressure = conditions.get("pest_pressure", 1.0)
        target -= 25 * pressure
        notices.append(
            {
                "metric": "pests",
                "value": None,
                "ideal": "none",
                "severity": "bad" if pressure >= MAX_PEST_PRESSURE else "warn",
                "text": f"{conditions['pests']} on the leaves.",
            }
        )
    if conditions["toxicity"] > 60:
        target -= conditions["toxicity"] - 60
    if conditions["soil_moisture"] < THIRSTY:
        target -= 25
    wet_limit = COMFORT["soil_moisture"][1]
    target -= 50 * max(0.0, conditions["soil_moisture"] - wet_limit) / (100 - wet_limit)
    target = _clamp(target)
    # Severe drought speeds up health loss without changing the comfort range.
    drought = max(0.0, THIRSTY - conditions["soil_moisture"]) / THIRSTY
    health_per_hour = (target - 50) / 50 * 20 - 10 * drought
    if drought:
        health_per_hour = min(health_per_hour, -22 * drought)
    return {"mood_target": target, "health_per_hour": health_per_hour, "notices": notices}


class PlantModel:
    """Geralt and his room, advanced by `tick` on a simulated clock."""

    def __init__(self, seed: int = 7, sim_start: datetime | None = None):
        self.rng = random.Random(seed)
        self._event_rng = random.Random(self.rng.getrandbits(64))
        self.sim_time = sim_start or datetime.now(timezone.utc).replace(microsecond=0)
        self._weather_since = self.sim_time
        self.toggles = {"auto_water": True, "auto_window": True, "grow_lamp": True}
        self.soil, self.mood, self.health, self.toxicity = 55.0, 75.0, 90.0, 0.0
        self.alive, self.window_open = True, False
        self.weather, self.pests = "sunny", None
        self._pest_pressure = 0.0
        self.stuffiness = 0.0
        self._draft: _ColdDraft | None = None
        self._environment(0.0)

    # --- the interface ---------------------------------------------------

    def apply(self, command: dict) -> list[dict]:
        action = command["action"]
        if action == "set_toggle":
            self.toggles[command["toggle"]] = command["enabled"]
            word = "on" if command["enabled"] else "off"
            return [self._event("toggle", "user", f"{command['toggle']} turned {word}")]
        if action == "revive":
            if self.alive:
                return []
            self.alive, self.health, self.mood = True, 40.0, 40.0
            return [self._event("revive", "user", "Revived")]
        if not self.alive:
            return []
        if action == "water_now":
            self.soil = _clamp(self.soil + 35)
            return [self._event("water", "user", "Watered by hand")]
        if action == "fertilize":
            self.toxicity = _clamp(self.toxicity + 20)
            self.mood = _clamp(self.mood + 8)
            return [self._event("fertilize", "user", "Swallow potion")]
        if action == "banish_pests" and self.pests:
            self.pests = None
            self._pest_pressure = 0.0
            return [self._event("pests_banished", "user", "Pests banished")]
        return []

    def tick(self, sim_dt_seconds: float) -> list[dict]:
        """Advance the requested time while resolving short drafts on long ticks."""
        if not isfinite(sim_dt_seconds) or sim_dt_seconds < 0:
            raise ValueError("Tick duration must be finite and non-negative.")
        end_time = self.sim_time + timedelta(seconds=sim_dt_seconds)
        happened = []
        while self.sim_time < end_time:
            remaining = (end_time - self.sim_time).total_seconds()
            step = min(remaining, MAX_STEP_SECONDS)
            happened += self._step(step)
        return happened

    def point(self) -> dict:
        return {
            "time": self.sim_time.isoformat(),
            "soil_moisture": round(self.soil, 2),
            "light": round(self.light, 1),
            "air_temperature": round(self.temperature, 2),
            "air_humidity": round(self.humidity, 2),
            **self._plant_metrics(),
        }

    def state(self) -> dict:
        return {
            **self._plant_metrics(),
            "alive": self.alive,
            "window_open": self.window_open,
            "weather": self.weather,
            "pests": self.pests,
        }

    # --- internals ------------------------------------------------------

    def _step(self, sim_dt_seconds: float) -> list[dict]:
        hours = sim_dt_seconds / 3600
        self.sim_time += timedelta(seconds=sim_dt_seconds)
        happened = self._random_events(sim_dt_seconds)
        self.soil = _clamp(self.soil - (8 + 0.5 * max(0.0, self.temperature - 21)) * hours)
        if self.toggles["auto_water"] and self.alive and self.soil < THIRSTY:
            self.soil = _clamp(self.soil + 40)
            happened.append(self._event("water", "automation", "Soil below 25%: auto-watered"))
        happened += self._environment(sim_dt_seconds)
        self.toxicity = _clamp(self.toxicity - 2.5 * hours)
        if self.alive:
            if self.pests:
                suitability = events.pest_suitability(self.pests, self.temperature, self.humidity)
                self._pest_pressure = min(
                    MAX_PEST_PRESSURE, self._pest_pressure + (0.02 + 0.1 * suitability) * hours
                )
            reaction = self._assess()
            pull = 1 - exp(-sim_dt_seconds / MOOD_TIME_CONSTANT_S)
            self.mood = _clamp(self.mood + (reaction["mood_target"] - self.mood) * pull)
            self.health = _clamp(self.health + reaction["health_per_hour"] * hours)
            if self.health <= 0:
                self.alive, self.mood = False, 0.0
                happened.append(self._event("death", "automation", "Geralt has died"))
        return happened

    def _plant_metrics(self) -> dict[str, float]:
        return {
            "mood": round(self.mood, 2),
            "health": max(0.01, round(self.health, 2)) if self.alive else 0.0,
            "toxicity": round(self.toxicity, 2),
        }

    def _event(self, kind: str, source: str, detail: str) -> dict:
        return {"time": self.sim_time.isoformat(), "kind": kind, "source": source, "detail": detail}

    def _hour(self) -> float:
        return self.sim_time.hour + self.sim_time.minute / 60 + self.sim_time.second / 3600

    def _environment(self, seconds: float) -> list[dict]:
        hours = seconds / 3600
        hour = self._hour()
        daylight = sin(pi * (hour - 6) / 14) if 6 < hour < 20 else 0.0
        sun = daylight * 12000 * SUNLIGHT_FACTOR[self.weather]
        lamp = GROW_LAMP_LUX if self.toggles["grow_lamp"] and int(hour) in LAMP_HOURS else 0.0
        noise = self.rng.gauss(0, 120) if sun + lamp > 0 else 0.0
        self.light = max(0.0, sun + lamp + noise)
        if self.window_open:
            self.stuffiness = max(0.0, self.stuffiness - 3.0 * hours)
        else:
            self.stuffiness = min(8.0, self.stuffiness + 0.8 * hours)
        temperature = 19.0 + 4.0 * daylight + self.stuffiness
        temperature += WEATHER_TEMPERATURE_OFFSET[self.weather]
        if self._draft is not None:
            temperature += self._draft.delta_c
        happened = self._auto_window(temperature)
        if self.window_open:
            temperature -= WINDOW_COOLING_C
        if seconds == 0:
            self.temperature = temperature
            self.humidity = self._humidity_target()
        else:
            temperature_response = 1 - exp(-seconds / TEMPERATURE_TIME_CONSTANT_S)
            self.temperature += (temperature - self.temperature) * temperature_response
            humidity_response = 1 - exp(-seconds / HUMIDITY_TIME_CONSTANT_S)
            self.humidity += (self._humidity_target() - self.humidity) * humidity_response
        return happened

    def _humidity_target(self) -> float:
        # Soil evaporation adds moisture. Ventilation brings the room closer to outdoor air.
        outside = OUTDOOR_HUMIDITY[self.weather]
        exchange = 0.7 if self.window_open else 0.25
        indoor = 54.0 + 0.18 * self.soil - 1.2 * (self.temperature - 19.0)
        return _clamp(indoor + (outside - indoor) * exchange)

    def _auto_window(self, closed_room_temperature: float) -> list[dict]:
        if not self.toggles["auto_window"]:
            return []
        hot = closed_room_temperature > 24
        if not self.window_open and (hot or self.stuffiness >= 3):
            self.window_open = True
            detail = "Too warm: Aard" if hot else "Stuffy room: Aard"
            return [self._event("window_open", "automation", detail)]
        if (
            self.window_open
            and closed_room_temperature - WINDOW_COOLING_C < 21
            and self.stuffiness <= 0.75
        ):
            self.window_open = False
            return [self._event("window_close", "automation", "Cool and aired out")]
        return []

    def _random_events(self, sim_dt_seconds: float) -> list[dict]:
        if self._draft is not None and self.sim_time >= self._draft.expires_at:
            self._draft = None
        timestamp = self.sim_time.isoformat()
        room_state = {
            **self.state(),
            "air_temperature": self.temperature,
            "air_humidity": self.humidity,
            "sim_time": timestamp,
            "weather_age_s": (self.sim_time - self._weather_since).total_seconds(),
            "draft_active": self._draft is not None,
        }
        try:
            rolled = events.roll_events(self._event_rng, room_state, sim_dt_seconds)
        except Exception as error:  # keep the live session running if the roller fails
            print(f"[model] roll_events failed: {error!r}", file=sys.stderr)
            return []
        happened = []
        for event in rolled:
            event = {**event, "time": timestamp, "source": "random"}
            effect = event.get("effect") or {}
            if "weather" in effect:
                self.weather = effect["weather"]
                self._weather_since = self.sim_time
            if "pests" in effect:
                self.pests = effect["pests"]
                self._pest_pressure = INITIAL_PEST_PRESSURE if self.pests else 0.0
            if effect.get("metric") == "air_temperature":
                duration = effect.get("duration_s", events.DRAFT_DURATION_SECONDS)
                until = self.sim_time + timedelta(seconds=duration)
                self._draft = _ColdDraft(float(effect.get("delta", 0.0)), until)
            happened.append(event)
        return happened

    def _assess(self) -> dict:
        conditions = {
            "soil_moisture": self.soil,
            "light": self.light,
            "air_temperature": self.temperature,
            "air_humidity": self.humidity,
            "toxicity": self.toxicity,
            "pests": self.pests,
            "pest_pressure": self._pest_pressure,
            "daytime": int(self._hour()) in LAMP_HOURS,
        }
        try:
            reaction = health.assess(conditions)
            if all(isfinite(reaction[k]) for k in ("mood_target", "health_per_hour")):
                return reaction
            print(f"[model] assess gave non-finite numbers: {reaction!r}", file=sys.stderr)
        except NotImplementedError:
            pass
        except Exception as error:  # issue 2's bug must not stop the live session
            print(f"[model] assess failed: {error!r}", file=sys.stderr)
        return fallback_assess(conditions)
