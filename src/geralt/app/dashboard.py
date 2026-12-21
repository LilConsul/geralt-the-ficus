"""Geralt's dashboard (spec §8). Started by `uv run app`.

The page never runs the simulation: it reads `latest.json` snapshots and only
appends commands to `commands.jsonl` next to the selected snapshot. On the demo,
commands go to the sandbox file instead and the sandbox shows their effect.
"""

import json
import random
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

from geralt.analysis.health import assess
from geralt.analysis.stats import analyze
from geralt.app import findings
from geralt.charts import figures
from geralt.core import sandbox
from geralt.core.commands import append_command, controls_enabled
from geralt.core.contract import (
    COMFORT,
    FRESH_SECONDS,
    SESSIONS_DIR,
    find_geralt_snapshots,
    parse_time,
    read_geralt_snapshot,
)
from geralt.core.make_demo import DEMO_PATH
from geralt.persona import runes
from geralt.persona.card import ASSETS_DIR, card_html, image_for_state
from geralt.persona.medallion import medallion_html, medallion_reading
from geralt.persona.mood import (
    detect_situations,
    load_lines,
    mood_state,
    pick_line,
    visual_style,
)
from geralt.sim.model import LAMP_HOURS

LINE_SECONDS = 8
TOXICITY_OK = 40  # above this, toxicity lowers mood and health (analysis/health.py)
# Labels carry the Sign's rune where a Sign fits; icons are Material Symbols built into Streamlit.
TOGGLE_LABELS = {
    "auto_water": "Auto-water",
    "auto_window": "ᚨ Aard · Window",
    "grow_lamp": "ᛁ Igni · Lamp",
}
HALF_WIDTH = {"open_window", "close_window", "turn_lamp_on", "turn_lamp_off"}
ACTION_BUTTONS = [
    ("water_now", "Water now", ":material/water_drop:"),
    ("open_window", "Open window", ":material/window:"),
    ("close_window", "Close window", ":material/close:"),
    ("turn_lamp_on", "Lamp on", ":material/light_mode:"),
    ("turn_lamp_off", "Lamp off", ":material/light_off:"),
    ("fertilize", "Swallow", ":material/science:"),
    ("banish_pests", "ᛃ Yrden · Pests", ":material/pest_control:"),
    ("revive", "ᚲ Quen · Revive", ":material/shield:"),
]


STALE_RUNNING_SECONDS = 3 * FRESH_SECONDS


def _describe_sessions(sessions: list[Path]) -> tuple[dict[str, str], int]:
    """Return a readable label per session path, and the index of the source to open first.

    That is the newest live session (what `uv run app` just started), else the demo (0).
    A session still says "running" after its collector was killed, so a live one must
    also have published recently. Start times are shown in this computer's timezone.
    """
    now = datetime.now(timezone.utc)
    labels: dict[str, str] = {}
    default = 0
    for number, latest in enumerate(sessions, start=1):
        try:
            document = json.loads(latest.read_text(encoding="utf-8"))
            age = (now - parse_time(document["published_at"])).total_seconds()
            started = parse_time(document["started_at"]).astimezone()
        except OSError, ValueError, KeyError, TypeError:
            labels[str(latest)] = latest.parent.name
            continue
        live = document.get("status") == "running" and age <= STALE_RUNNING_SECONDS
        label = f"{'Live' if live else 'Stopped'} · {started:%d %b %H:%M:%S}"
        if label in labels.values():  # Streamlit tells options apart by their label
            label += f" · {latest.parent.name}"
        labels[str(latest)] = label
        if live and default == 0:
            default = number
    return labels, default


st.set_page_config(page_title="Geralt the Ficus", page_icon="🌿", layout="wide")
st.title("ᚹ Geralt of Rivia, the Ficus")
st.markdown(
    runes.font_css() + runes.banner_html("A witcher in a pot. Keep him alive."),
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Snapshot")
    sessions = find_geralt_snapshots(SESSIONS_DIR)
    session_labels, default_source = _describe_sessions(sessions)
    choice = st.selectbox(
        "Source",
        ["Demo", *session_labels, "Custom path"],
        index=default_source,
        format_func=lambda option: session_labels.get(option, option),
        key="geralt_source",
    )
    if choice == "Demo":
        path = DEMO_PATH
    elif choice == "Custom path":
        text = st.text_input("Path to latest.json", key="geralt_path")
        path = Path(text).expanduser() if text.strip() else None
    else:
        path = Path(choice)
    st.button("Rescan sessions", icon=":material/refresh:")
    paused = st.checkbox("Pause updates", key="geralt_paused")
    refresh = st.selectbox("Refresh every (s)", [1, 2, 5], key="geralt_refresh")

    st.header("Debug")
    override = st.toggle(
        "Override Geralt",
        key="debug_override",
        help="Display only: sets mood and health together to see every picture. "
        "Writes no commands.",
    )
    debug_health = st.slider("Health", 0, 100, 80, key="debug_health", disabled=not override)

# A different source must never show the previous source's data.
if st.session_state.get("active_path") != str(path):
    st.session_state.active_path = str(path)
    st.session_state.last_good = None
    st.session_state.read_problem = None
    st.session_state.issued_id = None
    for name in [
        n for n in st.session_state if n.startswith(("synced_cmd_", "cmd_auto", "cmd_grow"))
    ]:
        del st.session_state[name]  # switches re-read the new source's toggles


def _with_debug(snapshot: dict) -> dict:
    """Apply the debug slider to a copy used only for Geralt's card (mood follows health)."""
    if not override:
        return snapshot
    shown = deepcopy(snapshot)
    shown["state"].update(mood=float(debug_health), health=float(debug_health))
    shown["state"]["alive"] = debug_health > 0
    return shown


def _current_line(state: str, situations: list[str]) -> str:
    """Rotate lines every LINE_SECONDS, or at once when the situation changes."""
    key = (state, tuple(situations))
    now = time.monotonic()
    memory = st.session_state
    if (
        memory.get("line") is None
        or memory.get("line_key") != key
        or now - memory.get("line_at", 0.0) >= LINE_SECONDS
    ):
        lines = load_lines(ASSETS_DIR / "lines.json")
        memory.line = pick_line(lines, state, situations, memory.get("line"), random.Random())
        memory.line_key, memory.line_at = key, now
    return memory.line


def _card(snapshot: dict) -> None:
    shown = _with_debug(snapshot)
    state_info = shown["state"]
    state = mood_state(state_info["mood"], state_info["alive"])
    situations = detect_situations(shown)
    st.markdown(medallion_html(*medallion_reading(state, situations)), unsafe_allow_html=True)
    line = _current_line(state, situations)
    style = visual_style(state_info["health"], state_info["alive"])
    st.markdown(card_html(image_for_state(state), style, state, line), unsafe_allow_html=True)
    st.progress(int(round(state_info["health"])), text=f"Health {state_info['health']:.0f}")
    if state_info["toxicity"] > TOXICITY_OK:
        st.warning(f"Too much fertiliser: toxicity {state_info['toxicity']:.0f}")
    if situations:
        st.caption("Situation: " + ", ".join(situations))


def _toggle_changed(toggle: str, commands: Path, enabled: bool) -> None:
    """A switch was flipped: write the matching set_toggle command."""
    if enabled:
        wanted = st.session_state[f"cmd_{toggle}"]
        command = append_command(commands, "set_toggle", toggle=toggle, enabled=wanted)
        st.session_state.issued_id = command["id"]


def _command_target(snapshot: dict) -> tuple[Path, bool, str]:
    """Return the command file, enabled state and disabled reason."""
    if snapshot.get("source_mode") == "demo":
        return sandbox.DEMO_COMMANDS, True, ""

    enabled, reason = controls_enabled(snapshot, datetime.now(timezone.utc))

    return Path(path).parent / "commands.jsonl", enabled, reason


def _send(snapshot: dict, action: str, **fields) -> None:
    """Send a command from a control or recommendation button."""
    commands, enabled, _ = _command_target(snapshot)

    if not enabled:
        return

    command = append_command(commands, action, **fields)
    st.session_state.issued_id = command["id"]
    st.session_state.drawn_issued_id = command["id"]

    st.rerun()


def _controls(snapshot: dict) -> None:
    st.subheader("ᚹ Care controls")

    demo = snapshot.get("source_mode") == "demo"
    commands, enabled, reason = _command_target(snapshot)

    if demo:
        st.caption("Demo sandbox: clicks are written to output/demo/commands.jsonl.")

    if not enabled:
        st.caption(reason)

    st.caption("Automation: auto-water · Aard opens the window · Igni lights the lamp")

    for toggle, label in TOGGLE_LABELS.items():
        key = f"cmd_{toggle}"
        on = snapshot["toggles"][toggle]

        if key not in st.session_state or st.session_state.get(f"synced_{key}") != on:
            st.session_state[key] = on
            st.session_state[f"synced_{key}"] = on

        st.toggle(
            label,
            key=key,
            disabled=not enabled,
            help=reason or None,
            on_change=_toggle_changed,
            args=(toggle, commands, enabled),
        )

    st.caption("Actions: Swallow fertilises · Yrden banishes pests · Quen revives")

    pair = []
    for action, label, icon in ACTION_BUTTONS:
        pair = (pair or st.columns(2)) if action in HALF_WIDTH else []
        slot = pair.pop(0) if pair else st
        clicked = slot.button(
            label,
            key=f"cmd_{action}",
            icon=icon,
            disabled=not enabled,
            help=reason or None,
            width="stretch",
        )

        if clicked and enabled:
            _send(snapshot, action)

    if demo and st.button(
        "ᛟ Reset the demo",
        key="demo_reset",
        icon=":material/restart_alt:",
        type="tertiary",
        width="stretch",
    ):
        sandbox.reset_sandbox(sandbox.DEMO_COMMANDS)
        st.session_state.issued_id = None
        st.session_state.drawn_issued_id = None
        st.rerun()

    issued = st.session_state.get("issued_id")

    if issued and snapshot.get("last_command_id") != issued:
        st.caption("⏳ Waiting for the collector to apply your last command…")


def _fix_for(notice: dict, toggles: dict) -> tuple[str, str, str, dict] | None:
    """Return an available action that can help with the notice."""
    metric, value = notice["metric"], notice["value"]
    low, high = COMFORT["soil_moisture"]

    if metric == "pests":
        return (
            "ᛃ Yrden · Banish pests",
            ":material/pest_control:",
            "banish_pests",
            {},
        )

    if metric in ("hot_dry", "salty_dry") or (
        metric == "soil_moisture" and value is not None and value < low
    ):
        return "Water now", ":material/water_drop:", "water_now", {}

    wet = metric == "cold_wet" or (metric == "soil_moisture" and value is not None and value > high)

    if wet and toggles["auto_water"]:
        fields = {"toggle": "auto_water", "enabled": False}
        return (
            "Stop auto-water",
            ":material/format_color_reset:",
            "set_toggle",
            fields,
        )

    if metric == "air_temperature" and not toggles["auto_window"]:
        fields = {"toggle": "auto_window", "enabled": True}
        return (
            "ᚨ Aard · Auto-window on",
            ":material/air:",
            "set_toggle",
            fields,
        )

    if metric == "light" and not toggles["grow_lamp"]:
        fields = {"toggle": "grow_lamp", "enabled": True}
        return (
            "ᛁ Igni · Lamp on",
            ":material/lightbulb:",
            "set_toggle",
            fields,
        )

    return None


def _current_conditions(snapshot: dict) -> None:
    """Display environmental readings and actionable care recommendations."""
    st.subheader("ᛉ Current Conditions")

    point = snapshot["points"][-1]
    daytime = parse_time(point["time"]).hour in LAMP_HOURS

    metrics = [
        ("Soil moisture", "soil_moisture", "%"),
        ("Temperature", "air_temperature", "°C"),
        ("Humidity", "air_humidity", "%"),
        ("Light", "light", " lux"),
    ]

    columns = st.columns(4)

    for column, (label, metric, unit) in zip(columns, metrics):
        value = point[metric]
        low, high = COMFORT[metric]

        if metric == "light" and not daytime:
            status = "Night period"
        elif value < low:
            status = "Below comfort range"
        elif high is not None and value > high:
            status = "Above comfort range"
        else:
            status = "Comfortable"

        with column:
            with st.container(border=True):
                st.caption(label)
                st.markdown(f"### {value:,.1f}{unit}")

                if status == "Comfortable":
                    st.markdown(":green[Comfortable]")
                elif status == "Night period":
                    st.markdown(":blue[Night period]")
                else:
                    st.markdown(f":orange[{status}]")

    conditions = {
        **point,
        "pests": snapshot["state"]["pests"],
        "daytime": daytime,
    }

    try:
        assessment = assess(conditions)
        notices = assessment.get("notices", [])
        _, enabled, reason = _command_target(snapshot)

        with st.container(border=True):
            st.markdown("**Care recommendations**")

            if not notices:
                st.success("All conditions are satisfactory.")

            shown_buttons = set()

            for notice in notices:
                message = notice["text"]
                message = message[:1].upper() + message[1:]

                show_notice = st.error if notice["severity"] == "bad" else st.warning

                fix = _fix_for(notice, snapshot["toggles"])

                if fix is None:
                    show_notice(message)
                    continue

                label, icon, action, fields = fix

                key = f"recommend_{action}"

                if "toggle" in fields:
                    key += f"_{fields['toggle']}"

                if key in shown_buttons:
                    show_notice(message)
                    continue

                shown_buttons.add(key)

                left, right = st.columns([3, 1], vertical_alignment="center")

                with left:
                    show_notice(message)

                with right:
                    if st.button(
                        label,
                        key=key,
                        icon=icon,
                        disabled=not enabled,
                        help=reason or None,
                        width="stretch",
                    ):
                        _send(snapshot, action, **fields)

    except Exception as error:
        st.warning(f"Care assessment unavailable: {error}")


def _findings(snapshot: dict, result: dict) -> None:
    """Show the analysis in words; the wording lives in geralt/app/findings.py."""
    live = snapshot["source_mode"] == "simulation" and snapshot["status"] == "running"
    time_scale = snapshot["time_scale"] if live else None
    st.markdown(findings.forecast_text(result["soil_forecast"], time_scale))

    st.markdown("**Time in the comfort range**")
    shares = result["comfort_share"]
    for column, (metric, share) in zip(st.columns(len(shares)), shares.items()):
        column.metric(findings.METRIC_NAMES[metric], findings.percent(share))
    st.caption(findings.weakest_text(shares))

    st.markdown("**What changed his mood**")
    effects = findings.effect_rows(result["event_effects"])
    if effects:
        st.dataframe(effects, hide_index=True, width="stretch")
        st.caption(findings.EFFECTS_NOTE)
    else:
        st.caption("No events yet.")

    unusual = findings.anomaly_rows(result["anomalies"])
    if unusual:
        st.markdown(f"**Unusual air readings: {len(unusual)}**")
        st.dataframe(unusual, hide_index=True, width="stretch")

    with st.expander("Raw data"):
        st.json(result, expanded=False)


def _analysis(snapshot: dict) -> dict | None:
    st.subheader("ᛞ Analysis")
    try:
        result = analyze(snapshot)
    except NotImplementedError:
        st.info("Analysis: coming in issue 2")
        return None
    except Exception as error:  # a teammate's bug must not take the page down
        st.warning(f"Analysis failed: {error}")
        return None
    try:
        _findings(snapshot, result)
    except Exception as error:  # the charts can still use the result
        st.warning(f"Analysis could not be shown: {error}")
    return result


def _charts(snapshot: dict, analysis: dict | None) -> None:
    st.subheader("ᚱ Visual Analytics")

    if not figures.CHARTS:
        st.info("No charts available yet.")
        return

    def render_chart(name: str) -> None:
        try:
            figure = getattr(figures, name)(snapshot, analysis)

            st.altair_chart(
                figure,
                key=f"chart_{name}",
                theme=None,
                width="stretch",
            )

        except Exception as error:
            st.warning(f"Chart {name} failed: {error}")

    # Main health timeline occupies the full page width.
    with st.container(border=True):
        render_chart(figures.CHARTS[0])

    # Remaining charts are displayed in pairs.
    remaining = figures.CHARTS[1:]

    for index in range(0, len(remaining), 2):
        names = remaining[index : index + 2]
        columns = st.columns(len(names), gap="medium")

        for column, name in zip(columns, names):
            with column:
                with st.container(border=True):
                    render_chart(name)


def _journal(snapshot: dict) -> None:
    st.subheader("ᛟ Witcher's journal")
    rows = [
        {
            "time": e["time"],
            "event": e["kind"],
            "source": e["source"],
            "detail": e.get("detail", ""),
        }
        for e in reversed(snapshot["events"])
    ]
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("No events yet.")


HISTORY_SECONDS = 5


def _shown_snapshot() -> dict | None:
    """Return the last good snapshot with the demo sandbox applied."""
    snapshot = st.session_state.last_good

    if snapshot is not None and snapshot.get("source_mode") == "demo":
        snapshot = sandbox.load_sandbox(snapshot, sandbox.DEMO_COMMANDS)

    if snapshot is None or not snapshot["points"]:
        return None

    return snapshot


@st.fragment(run_every=None if paused else refresh)
def view() -> None:
    issued = st.session_state.get("issued_id")

    if issued != st.session_state.get("drawn_issued_id"):
        st.session_state.drawn_issued_id = issued
        st.rerun()

    if path is None:
        st.info("Paste the path of a session's latest.json, or pick the demo.")
        return

    if not paused or st.session_state.last_good is None:
        try:
            st.session_state.last_good = read_geralt_snapshot(path)
            st.session_state.read_problem = None
        except (OSError, ValueError) as error:
            st.session_state.read_problem = str(error)

    if st.session_state.read_problem:
        st.warning(
            "Snapshot unavailable; showing the last good one. " + st.session_state.read_problem
        )

    snapshot = _shown_snapshot()

    if snapshot is None:
        if st.session_state.last_good is None:
            st.info("No snapshot yet. Start the collector or pick the demo.")
        else:
            st.info("The collector has not produced any measurements yet.")
        return

    left, right = st.columns([3, 2], gap="large")

    with left:
        _card(snapshot)

    with right:
        _controls(snapshot)

    _current_conditions(snapshot)


@st.fragment(run_every=None if paused else max(refresh, HISTORY_SECONDS))
def history() -> None:
    snapshot = _shown_snapshot() if path is not None else None

    if snapshot is None:
        return

    analysis = _analysis(snapshot)
    _charts(snapshot, analysis)
    _journal(snapshot)


view()
history()
