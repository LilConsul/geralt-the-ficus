"""The demo sandbox: care controls work on the demo without a collector.

The dashboard writes commands to `output/demo/commands.jsonl` in exactly the
format the collector reads (spec §5.2). `load_sandbox` applies them to a copy of
the demo snapshot so every click has a visible effect. This is a toy reaction
for the demo, not the issue 1 plant model.
"""

from copy import deepcopy
from pathlib import Path

from geralt.core.commands import read_new_commands
from geralt.core.contract import MAX_EVENTS, PROJECT_ROOT

DEMO_COMMANDS = PROJECT_ROOT / "output" / "demo" / "commands.jsonl"


def _clamp(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def _change(snapshot: dict, metric: str, delta: float) -> None:
    """Shift a 0..100 metric in the state (if it has it) and in the latest point."""
    point = snapshot["points"][-1] if snapshot["points"] else {}
    if metric in snapshot["state"]:
        snapshot["state"][metric] = _clamp(snapshot["state"][metric] + delta)
    if metric in point:
        point[metric] = _clamp(point[metric] + delta)


def _apply(snapshot: dict, command: dict) -> tuple[str, str] | None:
    """Apply one command in place; return (event kind, detail) or None for no effect."""
    state, action = snapshot["state"], command["action"]
    if action == "set_toggle":
        snapshot["toggles"][command["toggle"]] = command["enabled"]
        word = "on" if command["enabled"] else "off"
        return "toggle", f"{command['toggle']} turned {word}"
    if not state["alive"] and action != "revive":
        return None
    if action == "water_now":
        _change(snapshot, "soil_moisture", 35.0)
        _change(snapshot, "mood", 15.0)
        _change(snapshot, "health", 10.0)
        return "water", "Watered by hand"
    if action in ("open_window", "close_window"):
        opened = action == "open_window"
        state["window_open"] = opened
        return ("window_open" if opened else "window_close"), (
            "Window opened by hand" if opened else "Window closed by hand"
        )
    if action in ("turn_lamp_on", "turn_lamp_off"):
        enabled = action == "turn_lamp_on"
        snapshot["toggles"]["grow_lamp"] = enabled
        return "toggle", "Grow lamp turned " + ("on" if enabled else "off")
    if action == "fertilize":
        _change(snapshot, "toxicity", 20.0)
        _change(snapshot, "mood", 8.0)
        _change(snapshot, "health", 5.0)
        return "fertilize", "Swallow potion"
    if action == "banish_pests":
        if state["pests"] is None:
            return None
        state["pests"] = None
        _change(snapshot, "mood", 10.0)
        _change(snapshot, "health", 8.0)
        return "pests_banished", "Pests banished"
    if action == "revive" and not state["alive"]:
        state.update(alive=True, health=max(state["health"], 40.0), mood=max(state["mood"], 40.0))
        for metric in ("health", "mood"):
            if snapshot["points"]:
                snapshot["points"][-1][metric] = state[metric]
        return "revive", "Revived"
    return None


def apply_commands(snapshot: dict, commands: list[dict]) -> dict:
    """Return a copy of `snapshot` with `commands` applied in order, each logged as a user event."""
    if not commands:
        return snapshot
    result = deepcopy(snapshot)
    for command in commands:
        outcome = _apply(result, command)
        if outcome:
            kind, detail = outcome
            result["events"].append(
                {"time": result["sim_time"], "kind": kind, "source": "user", "detail": detail}
            )
        result["last_command_id"] = command["id"]
    result["events"] = result["events"][-MAX_EVENTS:]
    return result


def load_sandbox(snapshot: dict, path: Path = DEMO_COMMANDS) -> dict:
    """The demo snapshot with every valid command from `path` applied."""
    commands, _offset, _problems = read_new_commands(path, 0)
    return apply_commands(snapshot, commands)


def reset_sandbox(path: Path = DEMO_COMMANDS) -> None:
    """Forget every demo command."""
    Path(path).unlink(missing_ok=True)
