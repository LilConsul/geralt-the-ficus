import json
import re
from datetime import datetime, timezone

import pytest
from streamlit.testing.v1 import AppTest

import geralt.app
from geralt.core import contract, sandbox
from geralt.persona.card import MIME, image_for_state

DASHBOARD = str(geralt.app.__path__[0]) + "/dashboard.py"


@pytest.fixture
def demo_commands(tmp_path, monkeypatch):
    """Demo clicks go to a temporary file, never to the real output/demo."""
    path = tmp_path / "demo" / "commands.jsonl"
    monkeypatch.setattr(sandbox, "DEMO_COMMANDS", path)
    return path


@pytest.fixture
def sessions_dir(tmp_path, monkeypatch):
    """No real output/sessions in tests: a running `uv run app` must not leak in."""
    path = tmp_path / "sessions"
    path.mkdir()
    monkeypatch.setattr(contract, "SESSIONS_DIR", path)
    return path


@pytest.fixture
def app(demo_commands, sessions_dir):
    return AppTest.from_file(DASHBOARD, default_timeout=30)


def _session(sessions_dir, name, snapshot):
    folder = sessions_dir / name
    folder.mkdir()
    (folder / "latest.json").write_text(json.dumps(snapshot), encoding="utf-8")
    return folder / "latest.json"


def test_running_session_is_the_default_source(app, sessions_dir, make_snapshot):
    now = datetime.now(timezone.utc).isoformat()
    running = _session(sessions_dir, "20261206T100000_aaaa", make_snapshot(published_at=now))
    _session(sessions_dir, "20261206T110000_bbbb", make_snapshot(status="completed"))
    app.run()
    assert app.selectbox(key="geralt_source").value == str(running)


def test_demo_is_the_default_without_a_running_session(app, sessions_dir, make_snapshot):
    _session(sessions_dir, "20261206T110000_bbbb", make_snapshot(status="completed"))
    app.run()
    assert app.selectbox(key="geralt_source").value == "Demo"


def test_sources_have_readable_labels(app, sessions_dir, make_snapshot):
    now = datetime.now(timezone.utc).isoformat()
    _session(
        sessions_dir,
        "20261206T100000_aaaa",
        make_snapshot(status="completed", started_at="2026-12-06T10:00:00+00:00"),
    )
    _session(
        sessions_dir,
        "20261206T110000_bbbb",
        make_snapshot(published_at=now, started_at="2026-12-06T11:00:00+00:00"),
    )
    app.run()
    old, new = (
        datetime(2026, 12, 6, hour, tzinfo=timezone.utc).astimezone().strftime("%d %b %H:%M:%S")
        for hour in (10, 11)
    )
    assert app.selectbox(key="geralt_source").options == [
        "Demo",
        f"Live · {new}",
        f"Stopped · {old}",
        "Custom path",
    ]


def test_sessions_started_together_stay_selectable(app, sessions_dir, make_snapshot):
    first = _session(sessions_dir, "20261206T100000_aaaa", make_snapshot(status="completed"))
    second = _session(sessions_dir, "20261206T100000_bbbb", make_snapshot(status="completed"))
    app.run()
    assert len(set(app.selectbox(key="geralt_source").options)) == 4
    for path in (first, second):
        app.selectbox(key="geralt_source").set_value(str(path)).run()
        assert app.selectbox(key="geralt_source").value == str(path)


def test_selection_survives_a_session_stopping(app, sessions_dir, make_snapshot):
    """The browser sends the old "Live" label back after the label became "Stopped"."""
    now = datetime.now(timezone.utc).isoformat()
    path = _session(sessions_dir, "20261206T100000_aaaa", make_snapshot(published_at=now))
    app.run()
    stopped = make_snapshot(status="interrupted", published_at=now)
    path.write_text(json.dumps(stopped), encoding="utf-8")
    for _ in range(2):
        app.run()
        source = app.selectbox(key="geralt_source")
        assert source.value == str(path)
        assert source.options[1].startswith("Stopped")


def _markdown(app) -> str:
    return "\n".join(element.value for element in app.markdown)


def _journal(app) -> str:
    return str(app.dataframe[-1].value)  # the journal is the last table on the page


def _info(app) -> str:
    return "\n".join(element.value for element in app.info)


def test_demo_renders_without_exception(app):
    app.run()
    assert not app.exception
    text = _markdown(app)
    assert "sad" in text or "dying" in text


def test_demo_controls_are_enabled(app):
    app.run()
    assert app.button(key="cmd_water_now").disabled is False
    assert app.toggle(key="cmd_auto_water").disabled is False


def test_demo_click_writes_command_and_changes_the_view(app, demo_commands):
    app.run()
    assert app.toggle(key="cmd_auto_water").value is False
    app.toggle(key="cmd_auto_water").set_value(True)
    app.run()
    assert not app.exception
    lines = [json.loads(line) for line in demo_commands.read_text("utf-8").splitlines()]
    assert [(c["action"], c["toggle"], c["enabled"]) for c in lines] == [
        ("set_toggle", "auto_water", True)
    ]
    assert app.toggle(key="cmd_auto_water").value is True
    assert "turned on" in _journal(app)
    app.button(key="cmd_water_now").click()
    app.run()
    assert "Watered by hand" in _journal(app)


def test_demo_reset_forgets_commands(app, demo_commands):
    app.run()
    app.button(key="cmd_water_now").click()
    app.run()
    assert demo_commands.exists()
    app.button(key="demo_reset").click()
    app.run()
    assert not demo_commands.exists()


def test_demo_reset_puts_toggles_back(app):
    app.run()
    app.toggle(key="cmd_grow_lamp").set_value(False)
    app.run()
    assert app.toggle(key="cmd_grow_lamp").value is False
    app.button(key="demo_reset").click()
    app.run()
    assert app.toggle(key="cmd_grow_lamp").value is True


def test_stale_session_controls_stay_disabled(app, tmp_path, make_snapshot):
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(make_snapshot()), encoding="utf-8")  # published long ago
    app.run()
    app.selectbox(key="geralt_source").set_value("Custom path")
    app.run()
    app.text_input(key="geralt_path").set_value(str(latest))
    app.run()
    assert app.button(key="cmd_water_now").disabled is True
    assert app.toggle(key="cmd_auto_water").disabled is True


def _publish_now(latest, snapshot) -> None:
    """Stamp the snapshot as fresh, as a running collector would."""
    snapshot["published_at"] = datetime.now(timezone.utc).isoformat()
    latest.write_text(json.dumps(snapshot), encoding="utf-8")


def test_live_session_water_writes_command(app, tmp_path, make_snapshot):
    snapshot = make_snapshot()
    latest = tmp_path / "latest.json"

    _publish_now(latest, snapshot)

    app.run()
    app.selectbox(key="geralt_source").set_value("Custom path")
    app.run()

    _publish_now(latest, snapshot)
    app.text_input(key="geralt_path").set_value(str(latest))
    app.run()

    assert app.button(key="cmd_water_now").disabled is False

    _publish_now(latest, snapshot)
    app.button(key="cmd_water_now").click()
    app.run()

    assert not app.exception

    lines = (tmp_path / "commands.jsonl").read_text(encoding="utf-8").splitlines()

    assert [json.loads(line)["action"] for line in lines] == ["water_now"]


def test_live_toggle_waits_for_the_collector_without_snapping_back(app, tmp_path, make_snapshot):
    snapshot = make_snapshot()
    latest = tmp_path / "latest.json"

    _publish_now(latest, snapshot)

    app.run()
    app.selectbox(key="geralt_source").set_value("Custom path")
    app.run()

    _publish_now(latest, snapshot)
    app.text_input(key="geralt_path").set_value(str(latest))
    app.run()

    _publish_now(latest, snapshot)
    app.toggle(key="cmd_auto_water").set_value(False)
    app.run()
    app.run()

    assert app.toggle(key="cmd_auto_water").value is False

    lines = (tmp_path / "commands.jsonl").read_text(encoding="utf-8").splitlines()

    assert [json.loads(line).get("enabled") for line in lines] == [False]


def test_analysis_is_readable_with_raw_data_tucked_away(app):
    app.run()
    assert not app.exception
    assert not [w.value for w in app.warning if "Analysis" in w.value]
    assert "Thirsty now" in _markdown(app)  # the demo day ends with dry soil
    assert [metric.label for metric in app.metric] == [
        "Soil moisture",
        "Temperature",
        "Humidity",
        "Light by day",
    ]
    assert "Watering" in list(app.dataframe[0].value["Event"])
    raw = next(e for e in app.expander if e.label == "Raw data")
    assert raw.proto.expanded is False and len(raw.json) == 1


def test_dashboard_renders_all_charts(app):
    app.run()

    assert not app.exception
    assert len(app.get("vega_lite_chart")) == 7

    assert not [warning.value for warning in app.warning if "Chart " in warning.value]


CONTROL_KEYS = [
    "cmd_water_now",
    "cmd_fertilize",
    "cmd_banish_pests",
    "cmd_revive",
    "demo_reset",
]


def test_controls_use_material_icons_not_emoji(app):
    app.run()
    for key in CONTROL_KEYS:
        button = app.button(key=key)
        assert button.proto.icon.startswith(":material/"), key
        assert button.label.isascii() or any("ᚠ" <= ch <= "᛿" for ch in button.label), key


def test_automation_uses_native_toggles_showing_the_snapshot(app):
    app.run()
    assert app.toggle(key="cmd_grow_lamp").value is True  # ON in the demo
    assert app.toggle(key="cmd_auto_water").value is False  # OFF in the demo
    assert not [b for b in app.button if b.key in ("cmd_auto_water", "cmd_grow_lamp")]


def _debug(app, health: int):
    """Turn the sidebar override on and set Geralt's health."""
    app.run()
    app.toggle(key="debug_override").set_value(True)
    app.run()  # the slider is enabled only after the toggle rerun
    app.slider(key="debug_health").set_value(health)
    app.run()
    assert not app.exception


def test_one_debug_place_in_the_sidebar(app):
    app.run()
    keys = {slider.key for slider in app.slider}
    assert keys == {"debug_health"}
    assert app.slider(key="debug_health").disabled is True
    assert [s.key for s in app.sidebar.slider] == ["debug_health"]


@pytest.mark.parametrize(
    ("health", "state"), [(100, "happy"), (70, "fine"), (10, "dying"), (0, "dead")]
)
def test_debug_health_switches_picture(app, health, state):
    _debug(app, health)
    text = _markdown(app)
    mime = MIME[image_for_state(state).suffix.lstrip(".")]  # whatever photo or placeholder is there
    assert f"Geralt, {state}" in text and f"data:{mime}" in text


@pytest.mark.parametrize(("health", "near_death"), [(100, False), (10, True)])
def test_medallion_follows_geralt(app, health, near_death):
    _debug(app, health)
    caption = re.search(r'class="gm-caption">([^<]*)<', _markdown(app)).group(1)
    assert ("near death" in caption) is near_death
    if near_death:
        assert 'class="gm-box" data-level="trembling"' in _markdown(app)


def _bars(app) -> list[str]:
    return [bar.proto.text for bar in app.get("progress")]


def test_card_has_one_health_bar(app):
    app.run()
    assert "Mood" not in [metric.label for metric in app.metric]
    assert len(_bars(app)) == 1 and _bars(app)[0].startswith("Health ")


@pytest.mark.parametrize(("toxicity", "warned"), [(40.0, False), (55.0, True)])
def test_toxicity_shows_only_when_harmful(app, tmp_path, make_snapshot, toxicity, warned):
    snapshot = make_snapshot()
    snapshot["state"]["toxicity"] = toxicity
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(snapshot), encoding="utf-8")
    app.run()
    app.selectbox(key="geralt_source").set_value("Custom path").run()
    app.text_input(key="geralt_path").set_value(str(latest)).run()
    warnings = [warning.value for warning in app.warning]
    assert ("Too much fertiliser: toxicity 55" in warnings) is warned
    assert any("fertiliser" in text for text in warnings) is warned


def test_demo_care_changes_the_card_without_debug(app):
    app.run()
    before = float(_bars(app)[0].split()[1])
    app.button(key="cmd_water_now").click()
    app.run()
    assert float(_bars(app)[0].split()[1]) > before


def test_a_stale_running_session_is_not_the_default(app, sessions_dir, make_snapshot):
    """A collector that was killed leaves "running" behind; its clock gives it away."""
    _session(
        sessions_dir,
        "20261206T100000_aaaa",
        make_snapshot(published_at="2026-12-06T10:00:00+00:00"),
    )
    app.run()
    assert app.selectbox(key="geralt_source").value == "Demo"


def test_demo_recommendation_writes_water_command(app, demo_commands):
    app.run()

    button = app.button(key="recommend_water_now")
    assert button.disabled is False

    button.click()
    app.run()

    assert not app.exception

    commands = [json.loads(line) for line in demo_commands.read_text(encoding="utf-8").splitlines()]

    assert [command["action"] for command in commands] == ["water_now"]
    assert "Watered by hand" in _journal(app)


def test_stale_session_recommendation_is_disabled(app, tmp_path, make_snapshot):
    snapshot = make_snapshot()
    snapshot["points"][-1]["soil_moisture"] = 11.0

    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(snapshot), encoding="utf-8")

    app.run()
    app.selectbox(key="geralt_source").set_value("Custom path")
    app.run()

    app.text_input(key="geralt_path").set_value(str(latest))
    app.run()

    assert not app.exception
    assert app.button(key="recommend_water_now").disabled is True
