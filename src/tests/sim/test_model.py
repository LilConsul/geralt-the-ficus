from datetime import datetime, timedelta, timezone

import pytest

from geralt.analysis import health
from geralt.core.contract import DEFAULT_TIME_SCALE, UNITS, validate_geralt_snapshot
from geralt.sim import events
from geralt.sim.model import PlantModel, fallback_assess

MIDNIGHT = datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc)
TICK = 120.0


def _run(model: PlantModel, hours: float) -> list[dict]:
    happened = []
    for _ in range(int(hours * 3600 / TICK)):
        happened += model.tick(TICK)
    return happened


def _snapshot(model: PlantModel) -> dict:
    now = model.sim_time.isoformat()
    return {
        "schema_version": 2,
        "kind": "geralt",
        "status": "running",
        "source_mode": "simulation",
        "started_at": now,
        "published_at": now,
        "time_scale": 120,
        "sim_time": now,
        "units": dict(UNITS),
        "points": [model.point()],
        "state": model.state(),
        "toggles": dict(model.toggles),
        "events": [],
        "last_command_id": None,
    }


def _cmd(action: str, **fields) -> dict:
    return {"id": f"id-{action}", "issued_at": MIDNIGHT.isoformat(), "action": action, **fields}


def test_point_and_state_match_the_contract():
    model = PlantModel(seed=1, sim_start=MIDNIGHT)
    _run(model, 1)
    validate_geralt_snapshot(_snapshot(model))
    assert model.point()["time"] == model.sim_time.isoformat()


def test_day_is_brighter_than_night():
    model = PlantModel(seed=1, sim_start=MIDNIGHT)
    _run(model, 2)
    assert model.point()["light"] == 0
    _run(model, 11)  # 13:00
    assert model.point()["light"] > 5000


def test_soil_dries_faster_in_a_warmer_room():
    cool = PlantModel(seed=2, sim_start=MIDNIGHT)
    warm = PlantModel(seed=2, sim_start=MIDNIGHT + timedelta(hours=12))

    _run(cool, 1)
    _run(warm, 1)

    assert warm.point()["air_temperature"] > cool.point()["air_temperature"]
    assert warm.point()["soil_moisture"] < cool.point()["soil_moisture"] < 55


def test_weather_lasts_at_least_six_simulated_hours():
    model = PlantModel(seed=5, sim_start=MIDNIGHT)
    happened = _run(model, 72)
    changes = [event for event in happened if event["kind"] == "weather_change"]

    assert changes
    previous_time = MIDNIGHT
    previous_weather = "sunny"
    for event in changes:
        event_time = datetime.fromisoformat(event["time"])
        assert event_time - previous_time >= timedelta(hours=6)
        assert event["effect"]["weather"] != previous_weather
        previous_time = event_time
        previous_weather = event["effect"]["weather"]
    assert model.state()["weather"] == previous_weather


def test_auto_window_airs_out_a_stuffy_room_even_when_it_is_cool(monkeypatch):
    monkeypatch.setattr(events, "roll_events", lambda *_: [])
    vented = PlantModel(seed=1, sim_start=MIDNIGHT)
    closed = PlantModel(seed=1, sim_start=MIDNIGHT)
    closed.apply(_cmd("set_toggle", toggle="auto_window", enabled=False))

    for _ in range(120):  # four simulated hours, before sunrise
        happened = vented.tick(TICK)
        closed.tick(TICK)
        if any(event["kind"] == "window_open" for event in happened):
            break
    else:
        pytest.fail("The window stayed closed in a stuffy room")

    assert closed.state()["window_open"] is False
    assert closed.point()["air_temperature"] < 24
    assert vented.temperature == closed.temperature
    vented.tick(TICK)
    closed.tick(TICK)
    first_cooling = closed.point()["air_temperature"] - vented.point()["air_temperature"]
    assert 0 < first_cooling < 1
    _run(vented, 0.5)
    _run(closed, 0.5)
    assert closed.point()["air_temperature"] - vented.point()["air_temperature"] > first_cooling
    assert any(event["kind"] == "window_close" for event in _run(vented, 1.5))
    assert vented.state()["window_open"] is False


def test_auto_window_responds_to_the_room_temperature_during_a_heatwave(monkeypatch):
    monkeypatch.setattr(events, "roll_events", lambda *_: [])
    model = PlantModel(sim_start=MIDNIGHT + timedelta(hours=12))
    model.weather = "heatwave"
    assert model.temperature < 24

    assert model.tick(TICK) == []
    assert not model.window_open

    for _ in range(10):
        events_this_tick = model.tick(TICK)
        if events_this_tick:
            break
    assert [event["kind"] for event in events_this_tick] == ["window_open"]
    assert model.temperature > 24

    model.weather = "cloudy"
    for _ in range(60):
        if any(event["kind"] == "window_close" for event in model.tick(TICK)):
            break
    else:
        pytest.fail("The window stayed open in a cool room")
    assert model.temperature < 21


def test_cold_draft_temporarily_cools_the_room():
    model = PlantModel(seed=2, sim_start=MIDNIGHT)
    model.apply(_cmd("set_toggle", toggle="auto_window", enabled=False))
    for _ in range(60):
        temperature_before = model.point()["air_temperature"]
        if any(event["kind"] == "anomaly" for event in model.tick(TICK)):
            break
    else:
        pytest.fail("No cold draft occurred")

    assert model.point()["air_temperature"] >= temperature_before
    model.tick(TICK)
    first_temperature = model.point()["air_temperature"]
    assert temperature_before - 1 < first_temperature < temperature_before
    _run(model, 4 * TICK / 3600)
    coldest = model.point()["air_temperature"]
    assert coldest < first_temperature
    model.tick(TICK)
    assert coldest < model.point()["air_temperature"] < temperature_before


def test_humidity_responds_to_watering_weather_and_ventilation(monkeypatch):
    monkeypatch.setattr(events, "roll_events", lambda *_: [])
    weather_differences = []
    for window_open in (False, True):
        baseline = PlantModel(sim_start=MIDNIGHT)
        watered = PlantModel(sim_start=MIDNIGHT)
        cloudy = PlantModel(sim_start=MIDNIGHT)
        for model in (baseline, watered, cloudy):
            model.window_open = window_open
            model.toggles["auto_window"] = False
            model.toggles["auto_water"] = False

        watered.apply(_cmd("water_now"))
        cloudy.weather = "cloudy"
        for model in (baseline, watered, cloudy):
            model.tick(TICK)

        assert watered.humidity > baseline.humidity
        weather_differences.append(cloudy.humidity - baseline.humidity)

    closed, vented = weather_differences
    assert vented > closed > 0


def test_long_tick_simulates_the_whole_draft_at_normal_resolution():
    long_tick = PlantModel(seed=2, sim_start=MIDNIGHT)
    normal_ticks = PlantModel(seed=2, sim_start=MIDNIGHT)

    expected_events = _run(normal_ticks, 1)
    assert any(event["kind"] == "anomaly" for event in expected_events)
    assert long_tick.tick(3600) == expected_events
    assert long_tick.point() == normal_ticks.point()


def test_living_geralt_has_positive_health_in_the_snapshot(monkeypatch):
    monkeypatch.setattr(
        health, "assess", lambda c: {"mood_target": 50.0, "health_per_hour": -89.999, "notices": []}
    )
    model = PlantModel(seed=2, sim_start=MIDNIGHT)

    _run(model, 1)
    assert model.state()["alive"] is True
    assert model.state()["health"] == model.point()["health"] > 0

    assert any(event["kind"] == "death" for event in model.tick(TICK))
    assert model.state()["alive"] is False
    assert model.state()["health"] == model.point()["health"] == 0


@pytest.mark.parametrize(("start_hour", "seed"), [(0, 2), (6, 4), (12, 6), (18, 3)])
def test_fallback_care_off_kills_geralt_in_three_to_five_real_minutes(
    start_hour, seed, monkeypatch
):
    def unimplemented(conditions):
        raise NotImplementedError

    monkeypatch.setattr(health, "assess", unimplemented)
    start = MIDNIGHT + timedelta(hours=start_hour)
    model = PlantModel(seed=seed, sim_start=start)
    for toggle in list(model.toggles):
        model.apply(_cmd("set_toggle", toggle=toggle, enabled=False))
    happened = _run(model, 12)
    [death] = [event for event in happened if event["kind"] == "death"]

    time_to_death = datetime.fromisoformat(death["time"]) - start
    assert timedelta(hours=6) <= time_to_death <= timedelta(hours=10)
    assert model.state()["alive"] is False


@pytest.mark.parametrize("seed", range(40))
def test_care_on_keeps_him_alive(seed):
    model = PlantModel(seed=seed, sim_start=MIDNIGHT)
    happened = _run(model, 48)
    assert model.state()["alive"] is True
    assert any(e["kind"] == "water" and e["source"] == "automation" for e in happened)


def test_regular_care_sustains_geralt_for_a_week_with_untreated_pests():
    model = PlantModel(seed=2, sim_start=MIDNIGHT)
    happened = _run(model, 7 * 24)

    assert any(event["kind"] == "pests_appeared" for event in happened)
    assert model.state()["pests"] is not None
    assert model.state()["alive"] is True
    assert model.state()["health"] > 50


@pytest.mark.parametrize(("start_hour", "seed"), [(0, 2), (6, 4), (12, 6), (18, 3), (19, 7)])
def test_real_health_care_off_kills_geralt_in_three_to_five_real_minutes(start_hour, seed):
    start = MIDNIGHT + timedelta(hours=start_hour)
    model = PlantModel(seed=seed, sim_start=start)
    for toggle in model.toggles:
        model.apply(_cmd("set_toggle", toggle=toggle, enabled=False))

    [death] = [event for event in _run(model, 12) if event["kind"] == "death"]
    elapsed_sim_seconds = (datetime.fromisoformat(death["time"]) - start).total_seconds()
    assert 180 <= elapsed_sim_seconds / DEFAULT_TIME_SCALE <= 300


def test_auto_water_refills_dry_soil_on_the_tick_it_needs_water():
    watered = PlantModel(seed=2, sim_start=MIDNIGHT)
    unwatered = PlantModel(seed=2, sim_start=MIDNIGHT)
    unwatered.apply(_cmd("set_toggle", toggle="auto_water", enabled=False))

    for _ in range(180):
        happened = watered.tick(TICK)
        assert not any(event["kind"] == "water" for event in unwatered.tick(TICK))
        if unwatered.point()["soil_moisture"] < 25:
            break
    else:
        pytest.fail("The soil did not dry out")

    assert any(event["kind"] == "water" and event["source"] == "automation" for event in happened)
    assert watered.point()["soil_moisture"] > 60


def test_commands_change_the_plant():
    model = PlantModel(seed=3, sim_start=MIDNIGHT)
    soil = model.point()["soil_moisture"]
    [event] = model.apply(_cmd("water_now"))
    assert (event["kind"], event["source"]) == ("water", "user")
    assert model.point()["soil_moisture"] > soil
    model.apply(_cmd("set_toggle", toggle="grow_lamp", enabled=False))
    assert model.toggles["grow_lamp"] is False
    toxicity = model.state()["toxicity"]
    model.apply(_cmd("fertilize"))
    assert model.state()["toxicity"] > toxicity
    assert model.apply(_cmd("banish_pests")) == []  # no pests yet
    fertilized_toxicity = model.state()["toxicity"]
    _run(model, 1)
    assert model.state()["toxicity"] < fertilized_toxicity


@pytest.mark.parametrize("assess", [health.assess, fallback_assess])
def test_repeated_watering_hurts_geralt(assess, monkeypatch):
    monkeypatch.setattr(events, "roll_events", lambda *_: [])
    monkeypatch.setattr(health, "assess", assess)
    watered = PlantModel(sim_start=MIDNIGHT)
    soaked = PlantModel(sim_start=MIDNIGHT)
    watered.soil = soaked.soil = 25.0
    watered.apply(_cmd("water_now"))
    for _ in range(3):
        soaked.apply(_cmd("water_now"))

    watered.tick(1800)
    soaked.tick(1800)
    assert soaked.health < 90 < watered.health


def test_pests_persist_until_banished():
    model = PlantModel(seed=2, sim_start=MIDNIGHT)
    happened = _run(model, 12)
    [infestation] = [event for event in happened if event["kind"] == "pests_appeared"]
    assert model.state()["pests"] == infestation["effect"]["pests"]

    [banished] = model.apply(_cmd("banish_pests"))
    assert (banished["kind"], banished["source"]) == ("pests_banished", "user")
    assert model.state()["pests"] is None


def test_reviving_restores_health_without_resetting_the_room():
    model = PlantModel(seed=3, sim_start=MIDNIGHT)
    for toggle in list(model.toggles):
        model.apply(_cmd("set_toggle", toggle=toggle, enabled=False))
    _run(model, 12)
    assert model.apply(_cmd("water_now")) == []
    before = model.point()
    [toggle] = model.apply(_cmd("set_toggle", toggle="grow_lamp", enabled=True))
    assert (toggle["kind"], model.toggles["grow_lamp"]) == ("toggle", True)
    [event] = model.apply(_cmd("revive"))
    assert (event["kind"], event["source"]) == ("revive", "user")
    assert model.state()["alive"] is True
    assert model.state()["health"] == model.state()["mood"] == 40
    assert model.point()["soil_moisture"] == before["soil_moisture"]
    assert model.apply(_cmd("revive")) == []  # already alive


def test_mood_reacts_within_twenty_real_seconds(monkeypatch):
    monkeypatch.setattr(
        health, "assess", lambda c: {"mood_target": 0.0, "health_per_hour": 0.0, "notices": []}
    )
    model = PlantModel(seed=4, sim_start=MIDNIGHT)
    before = model.state()["mood"]
    _run(model, 10 * TICK / 3600)  # 10 real seconds at time_scale 120
    assert before - model.state()["mood"] >= 15


def test_grow_lamp_changes_light_and_mood_before_dusk():
    start = MIDNIGHT + timedelta(hours=18)
    lit = PlantModel(seed=5, sim_start=start)
    unlit = PlantModel(seed=5, sim_start=start)
    unlit.apply(_cmd("set_toggle", toggle="grow_lamp", enabled=False))

    _run(lit, 20 * TICK / 3600)
    _run(unlit, 20 * TICK / 3600)

    assert lit.point()["light"] > unlit.point()["light"]
    assert lit.state()["mood"] > unlit.state()["mood"] + 10


def test_same_seed_same_run():
    first, second = PlantModel(seed=5, sim_start=MIDNIGHT), PlantModel(seed=5, sim_start=MIDNIGHT)
    first_events = _run(first, 48)
    assert {"weather_change", "pests_appeared", "anomaly"} <= {e["kind"] for e in first_events}
    assert first_events == _run(second, 48)
    assert first.point() == second.point()
    assert first.state() == second.state()


def test_ten_thousand_ticks_survive_contract_validation_with_death_and_revive():
    model = PlantModel(seed=7, sim_start=MIDNIGHT)
    for toggle in model.toggles:
        model.apply(_cmd("set_toggle", toggle=toggle, enabled=False))

    revives = 0
    for _ in range(10_000):
        happened = []
        if not model.state()["alive"]:
            happened += model.apply(_cmd("revive"))
            revives += 1
        happened += model.tick(TICK)
        snapshot = {**_snapshot(model), "events": happened}
        validate_geralt_snapshot(snapshot)
        assert 0 <= model.point()["soil_moisture"] <= 100
        assert 0 <= model.point()["air_humidity"] <= 100
        assert model.point()["light"] >= 0

    assert revives > 1


def test_uses_teammate_functions_when_present(monkeypatch):
    monkeypatch.setattr(
        health, "assess", lambda c: {"mood_target": 100.0, "health_per_hour": 5.0, "notices": []}
    )

    def pests_once(rng, state, sim_dt_seconds):
        if state["pests"]:
            return []
        return [
            {
                "kind": "pests_appeared",
                "source": "random",
                "detail": "Aphids",
                "effect": {"pests": "aphids"},
            }
        ]

    monkeypatch.setattr(events, "roll_events", pests_once)
    model = PlantModel(seed=6, sim_start=MIDNIGHT)
    happened = _run(model, 1)
    assert model.state()["pests"] == "aphids"
    assert happened[0]["time"] == (MIDNIGHT + timedelta(seconds=TICK)).isoformat()
    assert model.state()["mood"] > 90


@pytest.mark.parametrize(
    ("conditions", "worse"),
    [
        ({"soil_moisture": 10.0}, "soil_moisture"),
        ({"air_temperature": 30.0}, "air_temperature"),
        ({"pests": "aphids"}, "pests"),
    ],
)
def test_fallback_assess_explains_problems(conditions, worse):
    comfy = {
        "soil_moisture": 55.0,
        "light": 8000.0,
        "air_temperature": 21.0,
        "air_humidity": 50.0,
        "toxicity": 0.0,
        "pests": None,
        "daytime": True,
    }
    good = fallback_assess(comfy)
    bad = fallback_assess({**comfy, **conditions})
    assert good["mood_target"] > bad["mood_target"]
    assert good["health_per_hour"] > 0 > bad["health_per_hour"] or bad["mood_target"] < 80
    assert worse in [n["metric"] for n in bad["notices"] if n["severity"] != "ok"]


def test_a_crashing_assess_falls_back_instead_of_stopping(monkeypatch):
    from geralt.analysis import health

    def broken(conditions):
        raise KeyError("light")

    monkeypatch.setattr(health, "assess", broken)
    model = PlantModel(seed=1)
    model.tick(120)
    assert 0 <= model.health <= 100


def test_a_nan_assess_result_is_not_trusted(monkeypatch):
    from geralt.analysis import health

    monkeypatch.setattr(
        health,
        "assess",
        lambda c: {"mood_target": float("nan"), "health_per_hour": float("nan"), "notices": []},
    )
    model = PlantModel(seed=1)
    before = model.health
    model.tick(120)
    assert model.health != 100.0 or before == 100.0
    assert model.mood == model.mood  # not NaN


def test_a_crashing_roll_events_means_no_events(monkeypatch):
    from geralt.sim import events

    def broken(rng, state, dt):
        raise ValueError("oops")

    monkeypatch.setattr(events, "roll_events", broken)
    assert all(e["source"] != "random" for e in PlantModel(seed=1).tick(120))


def test_random_events_cannot_fake_their_time_or_source(monkeypatch):
    from geralt.sim import events

    monkeypatch.setattr(
        events,
        "roll_events",
        lambda rng, state, dt: [
            {
                "kind": "weather",
                "detail": "rain",
                "time": "1999-01-01T00:00:00+00:00",
                "source": "user",
            }
        ],
    )
    model = PlantModel(seed=1)
    [event] = [e for e in model.tick(120) if e["kind"] == "weather"]
    assert event["source"] == "random"
    assert event["time"] == model.sim_time.isoformat()


def test_cold_draft_without_a_duration_uses_the_default(monkeypatch):
    first_roll = [
        {
            "kind": "anomaly",
            "detail": "A cold draft dropped the room temperature",
            "effect": {"metric": "air_temperature", "delta": -4.0},
        }
    ]
    rolls = iter((first_roll,))
    monkeypatch.setattr(events, "roll_events", lambda rng, state, dt: next(rolls, []))
    model = PlantModel(seed=2, sim_start=MIDNIGHT)
    before = model.point()["air_temperature"]

    [draft] = model.tick(TICK)
    assert draft["kind"] == "anomaly"
    assert model.point()["air_temperature"] >= before
    model.tick(TICK)
    first_temperature = model.point()["air_temperature"]
    assert before - 1 < first_temperature < before
    _run(model, 4 * TICK / 3600)
    coldest = model.point()["air_temperature"]
    assert coldest < first_temperature
    model.tick(TICK)
    assert coldest < model.point()["air_temperature"] < before


@pytest.mark.parametrize(
    ("metric", "delta"),
    [
        ("light", 400.0),
        ("soil_moisture", -10.0),
        ("mood", -10.0),
        ("health", -10.0),
        ("toxicity", 10.0),
    ],
)
def test_anomaly_temporarily_offsets_its_reading(metric, delta, monkeypatch):
    baseline = PlantModel(seed=2, sim_start=MIDNIGHT)
    model = PlantModel(seed=2, sim_start=MIDNIGHT)
    monkeypatch.setattr(events, "roll_events", lambda *_: [])
    baseline.tick(TICK)

    rolls = iter(
        [[{"kind": "anomaly", "detail": metric, "effect": {"metric": metric, "delta": delta}}]]
    )
    monkeypatch.setattr(events, "roll_events", lambda *_: next(rolls, []))
    model.tick(TICK)
    assert model.point()[metric] == pytest.approx(baseline.point()[metric] + delta)
    validate_geralt_snapshot(_snapshot(model))

    for plant in (baseline, model):
        plant.tick(events.DRAFT_DURATION_SECONDS)
    assert model.point()[metric] == baseline.point()[metric]


def test_overlapping_anomalies_apply_and_expire_independently(monkeypatch):
    initial_events = [
        {
            "kind": "anomaly",
            "detail": metric,
            "effect": {"metric": metric, "delta": -20.0, "duration_s": duration},
        }
        for metric, duration in (("air_humidity", 450), ("soil_moisture", 90))
    ]
    monkeypatch.setattr(events, "roll_events", lambda *_: [])
    baseline = PlantModel(sim_start=MIDNIGHT)
    baseline.tick(TICK + 450)
    rolls = iter((initial_events,))
    monkeypatch.setattr(events, "roll_events", lambda *_: next(rolls, []))
    model = PlantModel(sim_start=MIDNIGHT)
    model.tick(TICK)
    assert model.point()["soil_moisture"] < 35

    model.tick(90)
    assert model.point()["soil_moisture"] > 50
    assert model.point()["air_humidity"] < baseline.point()["air_humidity"]
    model.tick(360)
    dry = model.point()["air_humidity"]
    assert dry < baseline.point()["air_humidity"]
    model.tick(TICK)
    assert model.point()["air_humidity"] > dry


def test_light_anomalies_feed_the_health_rules(monkeypatch):
    def dark_at_noon(rng, state, dt):
        return [
            {
                "kind": "anomaly",
                "detail": "Temporary blackout",
                "effect": {"metric": "light", "delta": -50_000, "duration_s": 600},
            }
        ]

    monkeypatch.setattr(events, "roll_events", dark_at_noon)
    model = PlantModel(sim_start=MIDNIGHT + timedelta(hours=12))
    model.tick(TICK)
    assert model.point()["light"] == 0
    before = model.health
    model.tick(TICK)
    assert model.health < before
