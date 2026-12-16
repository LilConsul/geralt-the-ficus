"""The chosen fit (tools/fit_health/fit_chosen.json) on everyday, milder situations, on the app's clock.

  uv run --with plotly python tools/fit_health/try_fit.py   # writes output/scenarios/try_fit.html, opens it

Edit STORIES to add or change a situation: {hour after the 06:00 start: [steps]}, steps from
tools/fit_health/scenarios.py. All care is on unless a story turns something off.
"""

import json
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import fit  # noqa: E402 -- tools/fit_health/ is not a package; the path insert above makes it importable
from scenarios import _apply, cmd, draft, pests, toggle, weather  # noqa: E402 -- same

from geralt.analysis import health  # noqa: E402
from geralt.sim.model import PlantModel  # noqa: E402

HOURS = 48
START_HEALTH = 70.0
START = datetime(2026, 1, 5, 6, tzinfo=timezone.utc)
CHOSEN = json.loads((Path(__file__).parent / "fit_chosen.json").read_text())["constants"]

STORIES = {
    "normal": ("Nothing happens", {}),
    "missed top-up": (
        "Auto-water off hours 10-14",
        {10: [toggle("auto_water", False)], 14: [toggle("auto_water", True)]},
    ),
    "forgot overnight": (
        "Auto-water off 20:00-08:00 (hours 14-26)",
        {14: [toggle("auto_water", False)], 26: [toggle("auto_water", True)]},
    ),
    "window open 1 h": ("Hour 8 (14:00): window open, -5 °C for 1 h", {8: [draft(-5.0, 1)]}),
    "warm spell": ("Hour 4: +3 °C for 8 h", {4: [draft(3.0, 8)]}),
    "cloudy day": ("First day cloudy, lamp on", {0: [weather("cloudy")], 24: [weather("sunny")]}),
    "lamp off a day": (
        "Grow lamp off for the first day, sunny",
        {0: [toggle("grow_lamp", False)], 24: [toggle("grow_lamp", True)]},
    ),
    "fertilised once": ("Hour 3: fertilised once", {3: [cmd("fertilize")]}),
    "fertilised twice": (
        "Hour 3 and 3.5: fertilised twice",
        {3: [cmd("fertilize")], 3.5: [cmd("fertilize")]},
    ),
    "mites 6 h": (
        "Spider mites hours 28-34, then banished",
        {28: [pests("spider_mite")], 34: [cmd("banish_pests")]},
    ),
}


def trace(story):
    """Per-tick conditions PlantModel hands to assess(), with health frozen (as in fit.py)."""
    captured = []
    real = health.assess
    health.assess = lambda c: (
        captured.append(dict(c)),
        {"mood_target": 50.0, "health_per_hour": 0.0, "notices": []},
    )[1]
    try:
        model = PlantModel(seed=fit.SEED, sim_start=START)
        pending = dict(story)
        for k in range(HOURS * fit.PER_HOUR):
            for due in sorted(t for t in pending if k / fit.PER_HOUR >= t):
                for step in pending.pop(due):
                    _apply(model, step)
            model.tick(fit.TICK_S)
    finally:
        health.assess = real
    return captured


def arrays(conds):
    keys = {
        "soil": "soil_moisture",
        "temp": "air_temperature",
        "hum": "air_humidity",
        "light": "light",
        "tox": "toxicity",
    }
    X = {k: np.array([[c[v] for c in conds]], dtype=float) for k, v in keys.items()}
    X["vpd"] = np.array(
        [[health.vapour_pressure_deficit(c["air_temperature"], c["air_humidity"]) for c in conds]]
    )
    X["pests"] = np.array([[1.0 if c["pests"] else 0.0 for c in conds]])
    X["day"] = np.array([[1.0 if c["daytime"] else 0.0 for c in conds]])
    return X


def replay(rate):
    out, h = [START_HEALTH], START_HEALTH
    for r in rate:
        h = 0.0 if h <= 0 else min(100.0, max(0.0, h + r))
        out.append(h)
    return out


def patched(constants):
    """Put the chosen constants into the health module in place (for the check against assess())."""
    c = constants
    lim = dict(health.LIMITS)
    for metric, low, high in (
        ("soil_moisture", "soil_L", "soil_U"),
        ("air_temperature", "temp_L", "temp_U"),
        ("air_humidity", "hum_L", "hum_U"),
        ("vpd", "vpd_L", "vpd_U"),
    ):
        kind, _, target, _, _, text = lim[metric]
        lim[metric] = (kind, c[low], target, c[high], c["w_" + metric], text)
    kind, _, target, high, _, text = lim["light"]
    lim["light"] = (kind, c["light_L"], target, high, c["w_light"], text)
    kind, low, target, _, _, text = lim["toxicity"]
    lim["toxicity"] = (kind, low, target, c["tox_U"], c["w_toxicity"], text)
    health.LIMITS = lim
    health.EXPONENT_LOW, health.EXPONENT_HIGH = c["s"], c["t"]
    health.PEST_SCORE, health.PEST_WEIGHT = c["pest_score"], c["w_pests"]
    health.PAIRS = {
        name: (a, b, c["w_" + name], text) for name, (a, b, _, text) in health.PAIRS.items()
    }
    health.NEUTRAL, health.K_DOWN, health.K_UP = c["neutral"], c["k_down"], c["k_up"]
    health.WEIGHTS = {
        **{m: v[4] for m, v in lim.items()},
        "pests": health.PEST_WEIGHT,
        **{n: p[2] for n, p in health.PAIRS.items()},
    }
    health.WEIGHT_SUM = sum(health.WEIGHTS.values())


def check(conds, curve):
    h, worst = START_HEALTH, 0.0
    for k, c in enumerate(conds):
        if h > 0:
            h = min(100.0, max(0.0, h + health.assess(c)["health_per_hour"] * fit.TICK_S / 3600))
        if (k + 1) % fit.PER_HOUR == 0:
            worst = max(worst, abs(h - curve[(k + 1) // fit.PER_HOUR]))
    return worst


def figure(name, story, conds, curve, events):
    from plotly.subplots import make_subplots

    hours = list(range(HOURS + 1))
    ticks = [k / fit.PER_HOUR for k in range(len(conds))]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_scatter(x=hours, y=curve, name="health", line={"color": "#d9480f", "width": 3})
    fig.add_scatter(
        x=ticks,
        y=[c["soil_moisture"] for c in conds],
        name="soil %",
        line={"color": "#4dabf7", "width": 1},
        opacity=0.7,
    )
    fig.add_scatter(
        x=ticks,
        y=[c["air_temperature"] for c in conds],
        name="temp °C",
        line={"color": "#e8590c", "width": 1, "dash": "dot"},
        secondary_y=True,
    )
    for n in range(-1, HOURS // 24 + 1):
        x0, x1 = 24 * n + 14, 24 * n + 25
        if x1 > 0 and x0 < HOURS:
            fig.add_vrect(
                x0=max(x0, 0), x1=min(x1, HOURS), fillcolor="#3b4a6b", opacity=0.08, line_width=0
            )
    for hour in events:
        fig.add_vline(x=hour, line={"color": "#4c6ef5", "width": 1, "dash": "dot"})
    fig.update_layout(
        title=f"<b>{name}</b> — {story}",
        height=320,
        margin={"t": 50, "b": 40, "l": 50, "r": 50},
        legend={"orientation": "h", "y": -0.25},
        plot_bgcolor="#fafbfc",
        xaxis={"title": "simulated hours since start (06:00)", "dtick": 6, "range": [0, HOURS]},
    )
    fig.update_yaxes(range=[0, 101], title="health / soil %", secondary_y=False)
    fig.update_yaxes(range=[0, 40], title="°C", secondary_y=True, showgrid=False)
    return fig


def main():
    import plotly.io as pio

    p = {k: np.array([v]) for k, v in CHOSEN.items()}
    patched(CHOSEN)
    parts, worst = [], 0.0
    for i, (name, (story, steps)) in enumerate(STORIES.items()):
        conds = trace(steps)
        rate, _ = fit.rates(p, arrays(conds))
        curve = replay(rate[0, 0])
        worst = max(worst, check(conds, curve))
        html = pio.to_html(
            figure(name, story, conds, curve, sorted(steps)),
            include_plotlyjs="cdn" if i == 0 else False,
            full_html=False,
        )
        parts.append(
            f"<section>{html}<p>Start {START_HEALTH:.0f}, lowest {min(curve):.0f}, end {curve[-1]:.0f} "
            f"(net {curve[-1] - START_HEALTH:+.0f} over {HOURS} h).</p></section>"
        )
    print(f"replay vs health.assess with the chosen constants: max |Δhealth| = {worst:.2e}")
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Chosen fit, everyday situations</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 16px;color:#222}}
section{{border:1px solid #e3e6ea;border-radius:8px;padding:6px 10px;margin:12px 0}}p{{font-size:14px;margin:4px 0}}</style></head><body>
<h1>Chosen fit on everyday situations</h1>
<p>Candidate #1 (tools/fit_health/fit_chosen.json), app clock, {HOURS} simulated hours = 2 app charts, start health {START_HEALTH:.0f} at 06:00.
All care on unless the story says otherwise. Shaded = night. Dotted lines = story steps.</p>
{"".join(parts)}</body></html>"""
    target = Path("output/scenarios/try_fit.html")
    target.write_text(page, encoding="utf-8")
    print(f"wrote {target.resolve()}")
    webbrowser.open(target.resolve().as_uri())


if __name__ == "__main__":
    main()
