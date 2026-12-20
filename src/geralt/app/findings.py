"""Readable findings for the Analysis section: wording only, no statistics and no Streamlit.

Every function takes a part of the dict returned by geralt.analysis.stats.analyze().
"""

from geralt.analysis.stats import EFFECT_WINDOW_MINUTES
from geralt.core.contract import COMFORT, parse_time
from geralt.sim.model import THIRSTY

METRIC_NAMES = {
    "soil_moisture": "Soil moisture",
    "light": "Light by day",
    "air_temperature": "Temperature",
    "air_humidity": "Humidity",
}
METRIC_UNITS = {
    "soil_moisture": "%",
    "light": " lux",
    "air_temperature": " °C",
    "air_humidity": "%",
}
EVENT_NAMES = {
    "water": "Watering",
    "fertilize": "Fertiliser (Swallow)",
    "window_open": "Window opened",
    "window_close": "Window closed",
    "toggle": "Automation switched",
    "weather_change": "Weather changed",
    "pests_appeared": "Pests appeared",
    "pests_banished": "Pests banished",
    "anomaly": "Strange disturbance",
    "death": "Death",
    "revive": "Revival",
}
EFFECTS_NOTE = (
    f"Average mood in the {EFFECT_WINDOW_MINUTES:.0f} simulated minutes before and after. "
    "Something else may have happened at the same time."
)


def _amount(number: float, unit: str) -> str:
    return f"{number:g} {unit}" + ("" if number == 1 else "s")


def duration(hours: float) -> str:
    """Simulated hours in words: minutes below one hour, else hours with one decimal."""
    minutes = round(hours * 60)
    if minutes < 60:
        return _amount(minutes, "simulated minute")
    return _amount(round(hours, 1), "simulated hour")


def real_time(hours: float, time_scale: float) -> str:
    """How long simulated hours take on the clock: seconds below two minutes, else minutes."""
    seconds = hours * 3600 / time_scale
    if seconds < 120:
        return _amount(round(seconds), "real second")
    return _amount(round(seconds / 60), "real minute")


def forecast_text(forecast: dict, time_scale: float | None = None) -> str:
    """One sentence about the soil. Pass time_scale only for a live session."""
    hours, slope = forecast["hours_to_thirsty"], forecast["slope_per_hour"]
    if hours == 0:
        return f"**Thirsty now:** the soil is at or below {THIRSTY:.0f}%."
    if hours is None:
        if slope is None:
            return "**Water forecast:** not enough readings yet."
        return "**Water forecast:** the soil is not drying out."
    real = f" (about {real_time(hours, time_scale)})" if time_scale else ""
    return f"**Thirsty in about {duration(hours)}**{real}, if the soil keeps drying at this rate."


def percent(share: float | None) -> str:
    """A share as whole percent; 100% and 0% are kept for exactly all and exactly none."""
    if share is None:
        return "No data"
    if 0 < share < 1:
        return f"{min(99, max(1, round(share * 100)))}%"
    return f"{share:.0%}"


def weakest_text(shares: dict) -> str:
    """Name the condition that spent the least time in its comfort range."""
    known = {metric: share for metric, share in shares.items() if share is not None}
    if not known:
        return "Not enough readings yet."
    metric = min(known, key=known.get)
    if known[metric] == 1:
        return "Every condition stayed comfortable the whole time."
    low, high = COMFORT[metric]
    unit = METRIC_UNITS[metric]
    ideal = f"at least {low:.0f}{unit}" if high is None else f"{low:.0f}–{high:.0f}{unit}"
    return f"Weakest: {METRIC_NAMES[metric].lower()} (comfortable range: {ideal})."


def effect_rows(effects: list[dict]) -> list[dict]:
    """Table rows, biggest mood change first and events without enough data last."""

    def change(effect: dict) -> float | None:
        if effect["mood_before"] is None or effect["mood_after"] is None:
            return None
        return effect["mood_after"] - effect["mood_before"]

    def order(effect: dict) -> tuple[bool, float]:
        delta = change(effect)
        return delta is None, -abs(delta or 0.0)

    rows = []
    for effect in sorted(effects, key=order):
        delta = change(effect)
        if delta is None:
            mood, recovery = "Not enough data yet", "–"
        else:
            mood = f"{effect['mood_before']:.0f} → {effect['mood_after']:.0f}"
            if effect["recovery_minutes"] is not None:
                recovery = duration(effect["recovery_minutes"] / 60)
            else:
                recovery = "Not yet" if delta < 0 else "–"
        rows.append(
            {
                "Event": EVENT_NAMES.get(effect["kind"], effect["kind"]),
                "Times": effect["count"],
                "Mood before → after": mood,
                "Recovered in": recovery,
            }
        )
    return rows


def anomaly_rows(anomalies: list[dict]) -> list[dict]:
    """Table rows for the unusual readings, newest first."""
    return [
        {
            "Simulated time": f"{parse_time(found['time']):%d %b %H:%M}",
            "Reading": METRIC_NAMES.get(found["metric"], found["metric"]),
            "Value": f"{found['value']:.1f}{METRIC_UNITS.get(found['metric'], '')}",
            "Compared with nearby readings": "Too high" if found["z"] > 0 else "Too low",
        }
        for found in reversed(anomalies)
    ]
