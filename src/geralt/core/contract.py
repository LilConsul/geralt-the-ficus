"""The v2 snapshot contract between the collector and the dashboard (spec §5.1).

The collector writes `latest.json`; the dashboard reads and validates it here.
Every other part of the project imports its shared constants from this module.
"""

import json
from datetime import datetime
from math import isfinite
from pathlib import Path

SCHEMA_VERSION = 2
KIND = "geralt"
MAX_POINTS = 720
MAX_EVENTS = 200
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024
DEFAULT_TIME_SCALE = 120
FRESH_SECONDS = 10

METRICS = (
    "soil_moisture",
    "light",
    "air_temperature",
    "air_humidity",
    "mood",
    "health",
    "toxicity",
)
UNITS = {
    "soil_moisture": "%",
    "light": "lux",
    "air_temperature": "C",
    "air_humidity": "%",
    "mood": "pt",
    "health": "pt",
    "toxicity": "pt",
}
PERCENT_METRICS = ("mood", "health", "toxicity")
COMFORT = {
    "soil_moisture": (40.0, 70.0),
    "air_temperature": (18.0, 27.0),
    "air_humidity": (40.0, 80.0),
    "light": (5000.0, None),
}
TOGGLES = ("auto_water", "auto_window", "grow_lamp")
ACTIONS = ("set_toggle", "water_now", "open_window", "close_window", "turn_lamp_on", "turn_lamp_off", "fertilize", "banish_pests", "revive")
EVENT_KINDS = (
    "water",
    "fertilize",
    "window_open",
    "window_close",
    "toggle",
    "weather_change",
    "pests_appeared",
    "pests_banished",
    "anomaly",
    "death",
    "revive",
)
EVENT_SOURCES = ("user", "automation", "random")
STATUSES = ("running", "completed", "interrupted", "failed")
SOURCE_MODES = ("simulation", "demo")
WEATHER = ("sunny", "cloudy", "heatwave")
PESTS = ("spider_mite", "aphids")

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SESSIONS_DIR = PROJECT_ROOT / "output" / "sessions"


def parse_time(text: str) -> datetime:
    """Parse an ISO 8601 timestamp that must carry a timezone."""
    if not isinstance(text, str):
        raise ValueError("Timestamps must be ISO 8601 text.")
    instant = datetime.fromisoformat(text)
    if instant.utcoffset() is None:
        raise ValueError(f"Timestamp without a timezone: {text!r}")
    return instant


def _finite(value) -> bool:
    """True for a real int/float (not bool) that is finite."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _check_sorted(items: list, name: str, limit: int) -> None:
    if not isinstance(items, list):
        raise ValueError(f"{name} must be a list.")
    if len(items) > limit:
        raise ValueError(f"{name} holds {len(items)} entries; the limit is {limit}.")
    times = [parse_time(item["time"]) for item in items]
    if times != sorted(times):
        raise ValueError(f"{name} must be ordered by time.")


def _check_metric(name: str, value) -> None:
    if not _finite(value):
        raise ValueError(f"{name} must be a finite number.")
    if name in PERCENT_METRICS and not 0 <= value <= 100:
        raise ValueError(f"{name} must be within 0..100.")


def validate_geralt_snapshot(document: dict) -> dict:
    """Return the document if it satisfies the v2 contract; raise ValueError otherwise.

    Extra keys are allowed so the collector can add metadata without breaking readers.
    """
    try:
        if document["schema_version"] != SCHEMA_VERSION or document["kind"] != KIND:
            raise ValueError("Not a Geralt v2 snapshot.")
        if document["status"] not in STATUSES:
            raise ValueError("Unknown run status.")
        if document["source_mode"] not in SOURCE_MODES:
            raise ValueError("Unknown source mode.")
        for name in ("started_at", "published_at", "sim_time"):
            parse_time(document[name])
        if not _finite(document["time_scale"]) or document["time_scale"] <= 0:
            raise ValueError("time_scale must be a positive number.")

        points = document["points"]
        _check_sorted(points, "points", MAX_POINTS)
        for point in points:
            for metric in METRICS:
                _check_metric(metric, point[metric])

        state = document["state"]
        for metric in PERCENT_METRICS:
            _check_metric(metric, state[metric])
        if not isinstance(state["alive"], bool) or not isinstance(state["window_open"], bool):
            raise ValueError("state.alive and state.window_open must be booleans.")
        if state["weather"] not in WEATHER:
            raise ValueError("Unknown weather.")
        if state["pests"] is not None and state["pests"] not in PESTS:
            raise ValueError("Unknown pests.")

        toggles = document["toggles"]
        if set(toggles) != set(TOGGLES) or not all(isinstance(v, bool) for v in toggles.values()):
            raise ValueError(f"toggles must be exactly {TOGGLES} with boolean values.")

        events = document["events"]
        _check_sorted(events, "events", MAX_EVENTS)
        for event in events:
            if event["kind"] not in EVENT_KINDS or event["source"] not in EVENT_SOURCES:
                raise ValueError(f"Unknown event kind or source: {event['kind']!r}.")

        last = document["last_command_id"]
        if last is not None and not isinstance(last, str):
            raise ValueError("last_command_id must be text or null.")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"Malformed Geralt snapshot: {error!r}") from error
    return document


def read_geralt_snapshot(path: Path) -> dict:
    """Read and validate one snapshot file; reject anything larger than 8 MiB."""
    with Path(path).open("rb") as stream:
        content = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(content) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot too large: select latest.json, not raw.jsonl.")
    try:
        document = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Snapshot is not valid JSON: {error}") from error
    return validate_geralt_snapshot(document)


def find_geralt_snapshots(sessions_dir: Path) -> list[Path]:
    """List session latest.json files of kind "geralt", newest session folder first."""
    found = []
    for path in sorted(Path(sessions_dir).glob("*/latest.json"), reverse=True):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("kind") == KIND:
                found.append(path)
        except OSError, ValueError, AttributeError:
            continue
    return found
