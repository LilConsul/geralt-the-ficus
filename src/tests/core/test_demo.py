import json
import random
from datetime import timedelta

import pytest

from geralt.analysis.health import assess
from geralt.analysis.stats import analyze
from geralt.charts.figures import CHARTS
from geralt.core.contract import parse_time, read_geralt_snapshot
from geralt.core.make_demo import DEMO_PATH, build_demo
from geralt.sim.events import roll_events


def test_demo_file_is_valid():
    assert read_geralt_snapshot(DEMO_PATH)["source_mode"] == "demo"


def test_demo_is_reproducible():
    assert build_demo(7) == build_demo(7)
    committed = json.loads(DEMO_PATH.read_text(encoding="utf-8"))
    assert json.loads(json.dumps(build_demo(7))) == committed


def _point_at(demo, hour):
    start = parse_time(demo["points"][0]["time"])
    target = start + timedelta(hours=hour)
    return next(p for p in demo["points"] if parse_time(p["time"]) == target)


def test_demo_tells_the_story():
    demo = build_demo(7)
    points, events = demo["points"], demo["events"]
    assert len(points) == 720
    times = [parse_time(p["time"]) for p in points]
    assert all(b - a == timedelta(minutes=2) for a, b in zip(times, times[1:]))
    assert times[-1] - times[0] == timedelta(hours=23, minutes=58)

    def has(kind, **match):
        return [
            e for e in events if e["kind"] == kind and all(e.get(k) == v for k, v in match.items())
        ]

    assert has("water", source="automation")
    assert any(e.get("effect", {}).get("weather") == "cloudy" for e in has("weather_change"))
    assert any("auto_water" in e["detail"] for e in has("toggle", source="user"))
    assert has("pests_appeared")
    assert len(has("fertilize")) >= 3
    assert has("anomaly")

    assert max(p["toxicity"] for p in points) > 60
    assert points[-1]["health"] <= 60
    assert points[-1]["mood"] < 35
    assert _point_at(demo, 2)["light"] < 100
    assert _point_at(demo, 13)["light"] > 5000


def test_stubs_raise_not_implemented():
    with pytest.raises(NotImplementedError):
        roll_events(random.Random(1), {}, 120)
    with pytest.raises(NotImplementedError):
        analyze({})
    with pytest.raises(NotImplementedError):
        assess({})
    assert CHARTS == []
