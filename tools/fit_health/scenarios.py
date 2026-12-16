"""Scripted care stories replayed on a REAL-TIME clock through PlantModel + health.assess().

From the repo root:

  uv run python tools/fit_health/scenarios.py report [names...]            # table + pass/fail, ~seconds
  uv run --with plotly python tools/fit_health/scenarios.py html [names...]  # charts page, opens it
  uv run python tools/fit_health/scenarios.py live <name> [--loop]          # real time, for the dashboard
  uv run python tools/fit_health/scenarios.py tune                          # slider page -> output/scenarios/tune.html

Calibration mode: RealisticModel replaces the app's
compressed soil drying and toxicity decay with real-world rates. Edit SCENARIOS / EXPECT below.
"""

import argparse
import tempfile
import time
from datetime import datetime, timedelta, timezone
from math import exp
from pathlib import Path

from geralt.analysis import health
from geralt.core.contract import SESSIONS_DIR
from geralt.sim import model as sim_model
from geralt.sim.collector import Collector, create_session
from geralt.sim.model import PlantModel

TIME_SCALE = 3600  # one tick = 1 sim hour; `live` shows 1 sim hour per real second
SEED = 7
START_HEALTH = 100.0

# Real-world rates (UNVERIFIED estimates): a pot dries in about 5 days, which is the
# app's soil rate / 24; fertiliser salts fade at model.py's rate slowed by the same factor.
SOIL_SLOWDOWN = 24.0

DAY = 24


class RealisticModel(PlantModel):
    """PlantModel with real-world soil drying and fertiliser salts (calibration only)."""

    def tick(self, sim_dt_seconds):
        # mirrors PlantModel.tick with the two rates swapped
        hours = sim_dt_seconds / 3600
        self.sim_time += timedelta(seconds=sim_dt_seconds)
        happened = self._random_events(sim_dt_seconds)
        self._environment(hours)
        happened += self._automation()
        drying = (8 + 0.5 * max(0.0, self.temperature - 21)) / SOIL_SLOWDOWN
        self.soil = sim_model._clamp(self.soil - drying * hours)
        self.toxicity = sim_model._clamp(self.toxicity - 2.5 / SOIL_SLOWDOWN * hours)
        if self.alive:
            reaction = self._assess()
            pull = 1 - exp(-sim_dt_seconds / sim_model.MOOD_TIME_CONSTANT_S)
            self.mood = sim_model._clamp(self.mood + (reaction["mood_target"] - self.mood) * pull)
            self.health = sim_model._clamp(self.health + reaction["health_per_hour"] * hours)
            if self.health <= 0:
                self.alive, self.mood = False, 0.0
                happened.append(self._event("death", "automation", "Geralt has died"))
        return happened


def toggle(name, on):
    return ("cmd", {"action": "set_toggle", "toggle": name, "enabled": on})


def cmd(action):
    return ("cmd", {"action": action})


def weather(kind):
    return ("weather", kind)


def draft(delta_c, hours):
    return ("anomaly", delta_c, hours)


def pests(kind):
    return ("pests", kind)


ALL_OFF = [toggle("auto_water", False), toggle("auto_window", False), toggle("grow_lamp", False)]
ALL_ON = [toggle("auto_water", True), toggle("auto_window", True), toggle("grow_lamp", True)]

# (story, length in days, {sim hours after the 06:00 start: steps}); "death+N" fires N h after death
SCENARIOS = {
    "baseline": ("All care on (auto-water, window, lamp), nothing happens", 14, {}),
    "neglect": ("Day 1 08:00 all care off, nobody comes back", 14, {2: ALL_OFF}),
    "workday": (
        "Auto-water off for one day, then watered by hand and turned back on",
        14,
        {2: [toggle("auto_water", False)], 2 + DAY: [cmd("water_now"), toggle("auto_water", True)]},
    ),
    "vacation": (
        "10 days away with every automation off; back: water twice, all on",
        14,
        {2: ALL_OFF, 2 + 10 * DAY: [cmd("water_now"), cmd("water_now"), *ALL_ON]},
    ),
    "overfeed": (
        "Fertilised four times on the first morning",
        14,
        {
            3: [cmd("fertilize")],
            3.5: [cmd("fertilize")],
            4: [cmd("fertilize")],
            4.5: [cmd("fertilize")],
        },
    ),
    "heatwave": (
        "Two-day heatwave from day 2, window automation off",
        14,
        {
            DAY + 2: [weather("heatwave"), toggle("auto_window", False)],
            3 * DAY + 2: [weather("sunny"), toggle("auto_window", True)],
        },
    ),
    "winter": (
        "Two weeks cloudy, grow lamp off",
        14,
        {0: [weather("cloudy"), toggle("grow_lamp", False)]},
    ),
    "draft": (
        "Day 2 14:00 window left open: -9 °C for 12 h, half day, half night",
        14,
        {DAY + 8: [draft(-9.0, 12)]},
    ),
    "pests": (
        "Spider mites from day 2 10:00 until banished on day 6",
        14,
        {DAY + 4: [pests("spider_mite")], 5 * DAY + 4: [cmd("banish_pests")]},
    ),
    "rescue": (
        "Neglected until he dies, revived 1 h later with care back on (game mechanic)",
        21,
        {2: ALL_OFF, "death+1": [cmd("revive"), *ALL_ON, cmd("water_now")]},
    ),
}

# Expected outcomes (Michał's realism targets, UNVERIFIED): health min range, death day range or None
EXPECT = {
    "baseline": {"min": (90, 100), "death": None},
    "neglect": {"min": (0, 0), "death": (6, 12)},
    "workday": {"min": (85, 100), "death": None},
    "vacation": {"min": (20, 50), "death": None},
    "overfeed": {"min": (60, 75), "death": None},
    "heatwave": {"min": (75, 100), "death": None},
    "winter": {"min": (60, 80), "death": None},
    "draft": {"min": (95, 98), "death": None},
    "pests": {"min": (70, 90), "death": None},
}


def _apply(model, step):
    if step[0] == "cmd":
        return model.apply(step[1])
    # random events (sim/events.py) are still a stub, so set the fields they would set
    if step[0] == "weather":
        model.weather = step[1]
        return [
            {
                **model._event("weather_change", "random", f"Scenario: {step[1]}"),
                "effect": {"weather": step[1]},
            }
        ]
    if step[0] == "pests":
        model.pests = step[1]
        return [
            {
                **model._event("pests_appeared", "random", f"Scenario: {step[1]}"),
                "effect": {"pests": step[1]},
            }
        ]
    _, delta, hours = step
    # +1 s: model.py applies the anomaly while sim_time < end, so an end on a tick would drop the last hour
    model.anomaly = ("air_temperature", delta, model.sim_time + timedelta(hours=hours, seconds=1))
    return [model._event("anomaly", "random", f"Scenario: draft {delta:+.0f} °C for {hours} h")]


def run(name, sessions_dir, real_time):
    """Play one story; return its session folder and summary numbers."""
    _, days, steps = SCENARIOS[name]
    start = datetime.now(timezone.utc).replace(hour=6, minute=0, second=0, microsecond=0)
    model = RealisticModel(seed=SEED, sim_start=start)
    model.health = START_HEALTH
    collector = Collector(create_session(sessions_dir), model, TIME_SCALE, seed=SEED)
    pending = dict(steps)
    died_at = None
    pest_trace = []  # points don't carry pests, but the tuning page needs them per hour
    try:
        while (model.sim_time - start).total_seconds() < days * DAY * 3600:
            elapsed = (model.sim_time - start).total_seconds() / 3600
            if died_at is None and not model.alive:
                died_at = elapsed
            for key in list(pending):
                due = (
                    key
                    if not isinstance(key, str)
                    else (None if died_at is None else died_at + float(key[6:]))
                )
                if due is not None and elapsed >= due:
                    for step in pending.pop(key):
                        collector.events.extend(_apply(model, step))
            collector.step()
            pest_trace.append(model.pests)
            if real_time:
                time.sleep(1)
        if died_at is None and not model.alive:
            died_at = (model.sim_time - start).total_seconds() / 3600
        collector.finish("completed")
    except KeyboardInterrupt:
        collector.finish("interrupted")
        raise
    healths = [p["health"] for p in collector.points]
    return collector.session, {
        "document": collector.last_good,
        "health": healths,
        "died_at": died_at,
        "pests": pest_trace,
    }


def verdict(name, r):
    """Return (ok, text) comparing a run with EXPECT; ok is None when there is no target."""
    want = EXPECT.get(name)
    if want is None:
        return None, "no target"
    low, high = want["min"]
    problems = []
    if not low <= min(r["health"]) <= high:
        problems.append(f"min health {min(r['health']):.0f}, want {low}-{high}")
    died = None if r["died_at"] is None else r["died_at"] / DAY
    if want["death"] is None and died is not None:
        problems.append(f"died on day {died:.1f}, want alive")
    if want["death"] is not None:
        a, b = want["death"]
        if died is None or not a <= died <= b:
            problems.append(
                f"death {'never' if died is None else f'day {died:.1f}'}, want day {a}-{b}"
            )
    return not problems, "; ".join(problems) or "as expected"


def _summary(name, r):
    h = r["health"]
    died = f"day {r['died_at'] / DAY:.1f}" if r["died_at"] is not None else "-"
    return f"health min {min(h):.0f} / end {h[-1]:.0f} · died {died}"


def report(names):
    print(f"{'scenario':10} {'health min/end':>15} {'died':>9}   verdict")
    print("-" * 78)
    with tempfile.TemporaryDirectory() as folder:
        for name in names:
            _, r = run(name, Path(folder), real_time=False)
            h = r["health"]
            died = f"d{r['died_at'] / DAY:.1f}" if r["died_at"] is not None else "-"
            ok, text = verdict(name, r)
            mark = {True: "PASS", False: "FAIL", None: "----"}[ok]
            print(f"{name:10} {min(h):7.0f}/{h[-1]:5.0f} {died:>9}   {mark} {text}")
    print("\n" + "\n".join(f"  {n:10} {SCENARIOS[n][0]}" for n in names))


def _desirability_figure(document):
    import plotly.graph_objects as go

    from geralt.core.contract import parse_time
    from geralt.sim.model import LAMP_HOURS

    points = document["points"]
    times = [parse_time(p["time"]) for p in points]
    fig = go.Figure()
    for metric in health.SENSORS:
        values = []
        for p, at in zip(points, times):
            night = metric == "light" and at.hour not in LAMP_HOURS
            values.append(1.0 if night else health.desirability(metric, float(p[metric])))
        fig.add_scatter(x=times, y=values, name=health.NAMES[metric], line={"width": 1.2})
    fig.update_layout(
        title="Desirability per sensor, d (1 = on target, 0 = unacceptable)",
        yaxis={"range": [-0.02, 1.02]},
        height=260,
        margin={"t": 40, "b": 30, "l": 40, "r": 10},
        legend={"orientation": "h", "y": -0.25},
    )
    return fig


def _sensor_figure(document):
    from plotly.subplots import make_subplots

    from geralt.core.contract import parse_time

    points = document["points"]
    times = [parse_time(p["time"]) for p in points]
    rows = [
        ("soil_moisture", "Soil %"),
        ("air_temperature", "Temp °C"),
        ("air_humidity", "Humidity %"),
        ("light", "Light lux"),
        ("toxicity", "Toxicity"),
    ]
    fig = make_subplots(rows=1, cols=len(rows), subplot_titles=[r[1] for r in rows])
    for col, (key, _) in enumerate(rows, start=1):
        fig.add_scatter(
            x=times,
            y=[p[key] for p in points],
            row=1,
            col=col,
            showlegend=False,
            line={"width": 1, "color": "#6b7fa8"},
        )
    fig.update_layout(height=220, margin={"t": 40, "b": 30, "l": 40, "r": 10})
    fig.update_xaxes(tickformat="%d %b", nticks=4)
    return fig


def html(names):
    """Run the scenarios headless and write one page with their charts."""
    import webbrowser

    from geralt.charts.figures import fig_mood_preview

    out = Path("output/scenarios")
    out.mkdir(parents=True, exist_ok=True)
    sections = []
    with tempfile.TemporaryDirectory() as folder:
        for name in names:
            _, r = run(name, Path(folder), real_time=False)
            document = r["document"]
            ok, text = verdict(name, r)
            badge = {
                True: ("PASS", "#2f7a46"),
                False: ("FAIL", "#b8432f"),
                None: ("NO TARGET", "#7d8c80"),
            }[ok]
            charts = "".join(
                f.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False})
                for f in (
                    fig_mood_preview(document),
                    _desirability_figure(document),
                    _sensor_figure(document),
                )
            )
            sections.append(
                f'<section id="{name}"><h2>{name} <span class="badge" style="background:{badge[1]}">{badge[0]}</span></h2>'
                f'<p class="story">{SCENARIOS[name][0]}</p><p class="stats">{_summary(name, r)} · {text}</p>{charts}</section>'
            )
    nav = " · ".join(f'<a href="#{n}">{n}</a>' for n in names)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    page = f"""<!doctype html><meta charset="utf-8"><title>Geralt scenarios</title>
<script src="https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"></script>
<style>body{{font:14px system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 16px;color:#1d2a1f;background:#f8faf5}}
nav{{position:sticky;top:0;background:#f8faf5;padding:8px 0;border-bottom:1px solid #d3dbcf;z-index:9}}
section{{margin:32px 0;padding-top:8px;border-top:2px solid #d3dbcf}}h2{{margin:8px 0 2px}}
.badge{{font-size:11px;color:#fff;padding:2px 8px;border-radius:99px;vertical-align:middle}}
.story{{margin:0;color:#5d6b5f}}.stats{{font-family:ui-monospace,monospace;font-size:12px}}</style>
<h1>Geralt scenarios (real-time calibration)</h1>
<p>Generated {stamp} with the current <code>health.assess()</code>, realistic soil drying and salts, seed {SEED}, start health {START_HEALTH:.0f}.</p>
<nav>{nav}</nav>{"".join(sections)}"""
    target = out / "report.html"
    target.write_text(page, encoding="utf-8")
    print(f"wrote {target.resolve()}")
    webbrowser.open(target.resolve().as_uri())


def _tune_data():
    """Sensor traces from the real model plus health.py's current constants, for tune.html."""
    import json

    names = [n for n in SCENARIOS if n != "rescue"]  # revive changes the traces, so no replay in JS
    scenarios = []
    with tempfile.TemporaryDirectory() as folder:
        for name in names:
            _, r = run(name, Path(folder), real_time=False)
            doc = r["document"]
            keys = ("time", *health.SENSORS)
            scenarios.append(
                {
                    "name": name,
                    "story": SCENARIOS[name][0],
                    "expect": EXPECT.get(name),
                    "points": [
                        {**{k: p[k] for k in keys}, "pests": pest}
                        for p, pest in zip(doc["points"], r["pests"], strict=True)
                    ],
                    "events": [
                        {
                            "time": e["time"],
                            "kind": e["kind"],
                            "detail": e["detail"].removeprefix("Scenario: "),
                        }
                        for e in doc["events"]
                        if e["kind"] not in ("window_open", "window_close")
                    ],
                    "pythonHealth": r["health"],
                }
            )
    factors = {
        # health.py has no L for "min" or U for "max"; the page still offers them, so seed values
        k: {
            "kind": kind,
            "L": 0.0 if low is None else low,
            "T": target,
            "U": (30000.0 if k == "light" else 100.0) if high is None else high,
            "w": w,
        }
        for k, (kind, low, target, high, w, _) in health.LIMITS.items()
    }
    defaults = {
        "factors": factors,
        "s": health.EXPONENT_LOW,
        "t": health.EXPONENT_HIGH,
        "neutral": health.NEUTRAL,
        "kDown": health.K_DOWN,
        "kUp": health.K_UP,
        "floor": health.D_FLOOR,
        "pestScore": health.PEST_SCORE,
        "pestWeight": health.PEST_WEIGHT,
        "pairs": {
            name: {"a": list(a), "b": list(b), "w": w, "text": text}
            for name, (a, b, w, text) in health.PAIRS.items()
        },
    }
    ideals = {k: v[5] for k, v in health.LIMITS.items()}
    return json.dumps(
        {
            "scenarios": scenarios,
            "defaults": defaults,
            "ideals": ideals,
            "startHealth": START_HEALTH,
        }
    )


def tune():
    import webbrowser

    here = Path(__file__).parent
    page = (here / "tune_template.html").read_text(encoding="utf-8")
    page = page.replace("__MODEL_JS__", (here / "tune_model.js").read_text(encoding="utf-8"))
    page = page.replace("__STAMP__", datetime.now().strftime("%Y-%m-%d %H:%M"))
    page = page.replace("__DATA__", _tune_data())
    out = Path("output/scenarios")
    out.mkdir(parents=True, exist_ok=True)
    target = out / "tune.html"
    target.write_text(page, encoding="utf-8")
    print(f"wrote {target.resolve()}")
    webbrowser.open(target.resolve().as_uri())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode, text in (("report", "table with pass/fail"), ("html", "one HTML page with charts")):
        p = sub.add_parser(mode, help=text)
        p.add_argument("names", nargs="*", choices=[[], *SCENARIOS], default=[])
    sub.add_parser("tune", help="interactive constants page")
    live = sub.add_parser("live", help="real-time replay for the dashboard")
    live.add_argument("name", choices=SCENARIOS)
    live.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    if args.mode == "report":
        report(args.names or list(SCENARIOS))
    elif args.mode == "tune":
        tune()
    elif args.mode == "html":
        html(args.names or list(SCENARIOS))
    else:
        while True:
            print(f"[scenario] {args.name}: {SCENARIOS[args.name][0]}", flush=True)
            session, _ = run(args.name, SESSIONS_DIR, real_time=True)
            print(f"[scenario] done: {session}", flush=True)
            if not args.loop:
                break
